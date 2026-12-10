"""Deterministic guardrails and AI orchestration engine for lead routing."""

from __future__ import annotations

import re
import threading

from lead_router.ai_client import AIClient, AIServiceError
from lead_router.db import Database
from lead_router.faq import FAQStore
from lead_router.models import (
    AIAnalysisResult,
    IncomingMessageEvent,
    MessageRecord,
    WebhookProcessResponse,
)

HANDOFF_ACK_TEXT = (
    "Thanks for reaching out! I've passed your message along to our sales team, "
    "and a team member will follow up with you shortly."
)

AI_FAILURE_ACK_TEXT = (
    "Thanks for your message! I'm connecting you directly with our sales team "
    "so a team member can help you shortly."
)

_HUMAN_REQUEST_RE = re.compile(
    r"\b("
    r"(speak|talk|chat|connect|transfer)\s+(to|with)\s+(a\s+|an\s+|your\s+)?"
    r"(human|person|agent|rep|representative|someone|sales(\s+rep|\s+team)?|manager)"
    r"|real\s+person"
    r"|human\s+(please|agent|rep)"
    r"|call\s+me(\s+back)?"
    r")\b",
    re.IGNORECASE,
)


def _requests_human_deterministically(message: str) -> bool:
    return bool(_HUMAN_REQUEST_RE.search(message))


def _default_next_action(intent: str) -> str:
    defaults = {
        "booking_request": "Check availability and reply to the lead to confirm booking details.",
        "custom_quote": "Prepare a custom group quote and follow up with pricing options.",
        "human_requested": "Reach out to the lead directly as requested.",
        "unresolved_question": "Verify the requested details internally and reply to the lead.",
        "low_confidence_or_ungrounded": (
            "Review the lead's question manually and reply with verified business information."
        ),
        "ai_failure": (
            "Review the conversation history manually and respond to the lead promptly "
            "(automated assistant was unavailable)."
        ),
    }
    return defaults.get(intent, "Review the conversation history and follow up with the lead.")


def _default_summary(lead_name: str, message: str, prefix: str = "") -> str:
    snippet = message.strip().replace("\n", " ")
    if len(snippet) > 180:
        snippet = f"{snippet[:177]}..."
    if prefix:
        return f'{prefix} {lead_name} asked: "{snippet}"'
    return f'{lead_name} sent a message requiring sales follow-up: "{snippet}"'


class LeadRouterWorkflow:
    """Orchestrates deterministic safety rules and AI analysis for incoming ad leads."""

    def __init__(
        self,
        db: Database,
        faq: FAQStore,
        ai_client: AIClient,
        confidence_threshold: float = 0.75,
        simulate_ai_failure: bool = False,
    ) -> None:
        self.db = db
        self.faq = faq
        self.ai_client = ai_client
        self.confidence_threshold = confidence_threshold
        self.simulate_ai_failure = simulate_ai_failure
        self._locks_guard = threading.Lock()
        self._conversation_locks: dict[str, threading.RLock] = {}

    def _get_conversation_lock(self, conversation_id: str) -> threading.RLock:
        with self._locks_guard:
            lock = self._conversation_locks.get(conversation_id)
            if lock is None:
                lock = threading.RLock()
                self._conversation_locks[conversation_id] = lock
            return lock

    def process_event(
        self,
        event: IncomingMessageEvent,
        *,
        force_ai_failure: bool | None = None,
    ) -> WebhookProcessResponse:
        """Process a single incoming webhook event with idempotency and ownership enforcement."""
        lock = self._get_conversation_lock(event.conversation_id)
        with lock:
            # 1. Deterministic idempotency gate: never replay side effects for a seen event_id.
            existing = self.db.get_processed_event(event.event_id)
            if existing is not None:
                return existing.model_copy(update={"duplicate": True})

            # 2. Ensure conversation exists and persist the incoming lead message.
            conversation = self.db.upsert_conversation(
                conversation_id=event.conversation_id,
                lead_name=event.lead_name,
                channel=event.channel,
            )
            created_at = event.timestamp.isoformat() if event.timestamp else None
            self.db.add_message(
                conversation_id=event.conversation_id,
                sender="lead",
                body=event.message,
                event_id=event.event_id,
                created_at=created_at,
            )

            # 3. Deterministic ownership lock: pause all bot replies once sales owns the thread.
            if conversation.owner == "sales_owned":
                response = WebhookProcessResponse(
                    event_id=event.event_id,
                    conversation_id=event.conversation_id,
                    duplicate=False,
                    outcome="paused_sales_owned",
                    conversation_owner="sales_owned",
                    notes=(
                        "Automated replies are paused because sales owns this conversation. "
                        "Lead message has been logged to conversation history."
                    ),
                )
                self.db.save_processed_event(
                    event_id=event.event_id,
                    conversation_id=event.conversation_id,
                    outcome="paused_sales_owned",
                    response=response,
                )
                return response

            history = self.db.get_messages(event.conversation_id)
            should_fail = (
                force_ai_failure if force_ai_failure is not None else self.simulate_ai_failure
            )

            # 4. Invoke AI with fail-safe escalation on any provider or schema error.
            try:
                if should_fail:
                    raise AIServiceError("Simulated AI service failure enabled")
                analysis = self.ai_client.analyze_message(
                    faq=self.faq,
                    history=history,
                    latest_message=event.message,
                )
            except Exception as exc:
                return self._escalate_to_sales(
                    event=event,
                    history=history,
                    reason="ai_failure",
                    summary=_default_summary(
                        event.lead_name,
                        event.message,
                        prefix="Automated assistant unavailable.",
                    ),
                    suggested_next_action=_default_next_action("ai_failure"),
                    ack_text=AI_FAILURE_ACK_TEXT,
                    intent="ai_failure",
                    confidence=None,
                    notes=f"Fail-safe escalation triggered due to AI error ({type(exc).__name__}).",
                )

            # 5. Deterministic guardrails over the AI analysis.
            if _requests_human_deterministically(event.message):
                reason = self._format_reason("human_requested", analysis.handoff_reason)
                summary = analysis.handoff_summary.strip() or _default_summary(
                    event.lead_name, event.message, prefix="Lead asked to speak with a person."
                )
                next_action = analysis.suggested_next_action.strip() or _default_next_action(
                    "human_requested"
                )
                return self._escalate_to_sales(
                    event=event,
                    history=history,
                    reason=reason,
                    summary=summary,
                    suggested_next_action=next_action,
                    ack_text=HANDOFF_ACK_TEXT,
                    intent="human_requested",
                    confidence=analysis.confidence,
                    notes="Deterministic human-request guardrail enforced sales handoff.",
                )

            guardrail_failure = self._validate_auto_reply(analysis)
            if guardrail_failure is None:
                return self._send_auto_reply(event=event, analysis=analysis)

            # Escalate either due to non-FAQ intent or failed grounding/confidence check.
            if analysis.intent == "routine_faq":
                reason = f"low_confidence_or_ungrounded: {guardrail_failure}"
                summary = analysis.handoff_summary.strip() or _default_summary(
                    event.lead_name,
                    event.message,
                    prefix="Could not verify a grounded FAQ answer.",
                )
                next_action = analysis.suggested_next_action.strip() or _default_next_action(
                    "low_confidence_or_ungrounded"
                )
                notes = f"Escalated by deterministic guardrail: {guardrail_failure}"
            else:
                reason = self._format_reason(analysis.intent, analysis.handoff_reason)
                summary = analysis.handoff_summary.strip() or _default_summary(
                    event.lead_name, event.message
                )
                next_action = analysis.suggested_next_action.strip() or _default_next_action(
                    analysis.intent
                )
                notes = f"Escalated to sales for intent '{analysis.intent}'."

            return self._escalate_to_sales(
                event=event,
                history=history,
                reason=reason,
                summary=summary,
                suggested_next_action=next_action,
                ack_text=HANDOFF_ACK_TEXT,
                intent=analysis.intent,
                confidence=analysis.confidence,
                notes=notes,
            )

    def _validate_auto_reply(self, analysis: AIAnalysisResult) -> str | None:
        """Return None if safe to auto-reply, else a deterministic rejection reason."""
        if analysis.intent != "routine_faq":
            return f"intent is {analysis.intent}"
        if not analysis.can_answer_from_faq:
            return "model indicated message cannot be fully answered from FAQ"
        if analysis.confidence < self.confidence_threshold:
            return (
                f"confidence {analysis.confidence:.2f} below threshold "
                f"{self.confidence_threshold:.2f}"
            )
        if not analysis.reply_text.strip():
            return "empty reply text"
        if not analysis.cited_faq_ids:
            return "missing FAQ citations"
        invalid_ids = [
            faq_id for faq_id in analysis.cited_faq_ids if faq_id not in self.faq.valid_ids
        ]
        if invalid_ids:
            return f"invalid FAQ citations: {', '.join(invalid_ids)}"
        return None

    @staticmethod
    def _format_reason(intent: str, model_reason: str) -> str:
        cleaned = model_reason.strip()
        if not cleaned:
            return intent
        if cleaned.lower().startswith(intent.lower()):
            return cleaned
        return f"{intent}: {cleaned}"

    def _send_auto_reply(
        self,
        event: IncomingMessageEvent,
        analysis: AIAnalysisResult,
    ) -> WebhookProcessResponse:
        reply_text = analysis.reply_text.strip()
        # Preserve citation order while removing duplicates.
        deduped_citations = list(dict.fromkeys(analysis.cited_faq_ids))

        reply = self.db.add_outgoing_reply(
            conversation_id=event.conversation_id,
            event_id=event.event_id,
            reply_type="faq_auto_reply",
            body=reply_text,
            cited_faq_ids=deduped_citations,
        )
        self.db.add_message(
            conversation_id=event.conversation_id,
            sender="bot",
            body=reply_text,
            event_id=event.event_id,
        )

        response = WebhookProcessResponse(
            event_id=event.event_id,
            conversation_id=event.conversation_id,
            duplicate=False,
            outcome="auto_replied",
            conversation_owner="automated",
            intent=analysis.intent,
            confidence=analysis.confidence,
            reply=reply,
            handoff=None,
            notes=f"Auto-replied grounded in FAQ entries: {', '.join(deduped_citations)}.",
        )
        self.db.save_processed_event(
            event_id=event.event_id,
            conversation_id=event.conversation_id,
            outcome="auto_replied",
            response=response,
        )
        return response

    def _escalate_to_sales(
        self,
        *,
        event: IncomingMessageEvent,
        history: list[MessageRecord],
        reason: str,
        summary: str,
        suggested_next_action: str,
        ack_text: str,
        intent: str,
        confidence: float | None,
        notes: str,
    ) -> WebhookProcessResponse:
        handoff = None
        if not self.db.has_open_handoff(event.conversation_id):
            handoff = self.db.add_sales_handoff(
                conversation_id=event.conversation_id,
                event_id=event.event_id,
                reason=reason,
                summary=summary,
                suggested_next_action=suggested_next_action,
                conversation_history=history,
            )

        self.db.set_conversation_owner(event.conversation_id, "sales_owned")

        reply = self.db.add_outgoing_reply(
            conversation_id=event.conversation_id,
            event_id=event.event_id,
            reply_type="handoff_acknowledgment",
            body=ack_text,
            cited_faq_ids=[],
        )
        self.db.add_message(
            conversation_id=event.conversation_id,
            sender="bot",
            body=ack_text,
            event_id=event.event_id,
        )

        response = WebhookProcessResponse(
            event_id=event.event_id,
            conversation_id=event.conversation_id,
            duplicate=False,
            outcome="handed_off_to_sales",
            conversation_owner="sales_owned",
            intent=intent,
            confidence=confidence,
            reply=reply,
            handoff=handoff,
            notes=notes,
        )
        self.db.save_processed_event(
            event_id=event.event_id,
            conversation_id=event.conversation_id,
            outcome="handed_off_to_sales",
            response=response,
        )
        return response
