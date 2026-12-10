"""Deterministic unit tests for lead routing, guardrails, ownership, and idempotency."""

from __future__ import annotations

from lead_router.ai_client import FailingAIClient
from lead_router.db import Database
from lead_router.faq import FAQStore
from lead_router.models import AIAnalysisResult, IncomingMessageEvent
from lead_router.workflow import LeadRouterWorkflow
from tests.conftest import ScriptedAIClient


def _event(
    event_id: str,
    conversation_id: str,
    message: str,
    lead_name: str = "Alex",
) -> IncomingMessageEvent:
    return IncomingMessageEvent(
        event_id=event_id,
        conversation_id=conversation_id,
        lead_name=lead_name,
        message=message,
    )


def test_routine_faq_auto_reply_grounded(memory_db: Database, faq_store: FAQStore) -> None:
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.96,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_hours"],
                reply_text="Yes, we are open Saturdays from 8:00 AM to 6:00 PM.",
            )
        ]
    )
    workflow = LeadRouterWorkflow(db=memory_db, faq=faq_store, ai_client=ai)

    res = workflow.process_event(_event("evt-1", "conv-1", "Are you open on Saturdays?"))

    assert res.duplicate is False
    assert res.outcome == "auto_replied"
    assert res.conversation_owner == "automated"
    assert res.reply is not None
    assert res.reply.reply_type == "faq_auto_reply"
    assert res.reply.cited_faq_ids == ["faq_hours"]
    assert res.handoff is None
    assert len(memory_db.get_outgoing_replies("conv-1")) == 1
    assert len(memory_db.get_sales_handoffs("conv-1")) == 0


def test_multi_turn_escalation_and_ownership_pause(
    memory_db: Database, faq_store: FAQStore
) -> None:
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.98,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_hours"],
                reply_text="Yes, we are open Saturday 8:00 AM to 6:00 PM.",
            ),
            AIAnalysisResult(
                intent="booking_request",
                confidence=0.95,
                can_answer_from_faq=False,
                handoff_summary="Lead confirmed Saturday hours and now wants to book Saturday.",
                handoff_reason="Lead is ready to book.",
                suggested_next_action="Check Saturday availability and confirm the booking.",
            ),
        ]
    )
    workflow = LeadRouterWorkflow(db=memory_db, faq=faq_store, ai_client=ai)

    turn1 = workflow.process_event(_event("evt-1", "conv-1", "Are you open on Saturdays?"))
    assert turn1.outcome == "auto_replied"

    turn2 = workflow.process_event(
        _event("evt-2", "conv-1", "Great, can you book me for this Saturday?")
    )
    assert turn2.outcome == "handed_off_to_sales"
    assert turn2.conversation_owner == "sales_owned"
    assert turn2.handoff is not None
    assert "booking_request" in turn2.handoff.reason
    assert len(turn2.handoff.conversation_history) == 3
    assert turn2.handoff.conversation_history[0].body == "Are you open on Saturdays?"
    assert turn2.handoff.conversation_history[2].body == "Great, can you book me for this Saturday?"
    assert turn2.reply is not None
    assert turn2.reply.reply_type == "handoff_acknowledgment"

    # Turn 3 arrives while sales owns the conversation -> AI must NOT be called and bot pauses.
    turn3 = workflow.process_event(_event("evt-3", "conv-1", "2pm works best for me."))
    assert turn3.outcome == "paused_sales_owned"
    assert turn3.conversation_owner == "sales_owned"
    assert turn3.reply is None
    assert turn3.handoff is None
    assert len(ai.calls) == 2
    assert len(memory_db.get_sales_handoffs("conv-1")) == 1
    assert len(memory_db.get_outgoing_replies("conv-1")) == 2
    assert memory_db.get_messages("conv-1")[-1].body == "2pm works best for me."


def test_duplicate_event_id_idempotency(memory_db: Database, faq_store: FAQStore) -> None:
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.95,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_pricing"],
                reply_text="Guided City Tours are $45 per person.",
            ),
            AIAnalysisResult(
                intent="custom_quote",
                confidence=0.94,
                can_answer_from_faq=False,
                handoff_summary="Lead asked for a group discount for 20 people.",
                handoff_reason="Custom quote requested.",
                suggested_next_action="Send group pricing for 20 riders.",
            ),
        ]
    )
    workflow = LeadRouterWorkflow(db=memory_db, faq=faq_store, ai_client=ai)

    # First FAQ event + duplicate replay
    first = workflow.process_event(_event("evt-faq", "conv-a", "How much is a tour?"))
    dup_faq = workflow.process_event(_event("evt-faq", "conv-a", "How much is a tour?"))

    assert first.duplicate is False
    assert dup_faq.duplicate is True
    assert dup_faq.outcome == first.outcome
    assert dup_faq.reply == first.reply
    assert len(memory_db.get_outgoing_replies("conv-a")) == 1

    # First handoff event + duplicate replay
    handoff = workflow.process_event(
        _event("evt-quote", "conv-b", "Can you give me a discount for a group of 20?")
    )
    dup_handoff = workflow.process_event(
        _event("evt-quote", "conv-b", "Can you give me a discount for a group of 20?")
    )

    assert handoff.duplicate is False
    assert dup_handoff.duplicate is True
    assert dup_handoff.handoff == handoff.handoff
    assert len(memory_db.get_sales_handoffs("conv-b")) == 1
    assert len(memory_db.get_outgoing_replies("conv-b")) == 1
    assert len(ai.calls) == 2


def test_ai_service_failure_routes_to_sales(memory_db: Database, faq_store: FAQStore) -> None:
    workflow = LeadRouterWorkflow(
        db=memory_db,
        faq=faq_store,
        ai_client=FailingAIClient("Upstream 503"),
    )

    res = workflow.process_event(_event("evt-fail", "conv-fail", "Are you open on Sundays?"))

    assert res.outcome == "handed_off_to_sales"
    assert res.conversation_owner == "sales_owned"
    assert res.handoff is not None
    assert res.handoff.reason == "ai_failure"
    assert res.handoff.suggested_next_action
    assert len(res.handoff.conversation_history) == 1
    assert res.reply is not None
    assert res.reply.reply_type == "handoff_acknowledgment"


def test_guardrail_rejects_low_confidence(memory_db: Database, faq_store: FAQStore) -> None:
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.45,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_hours"],
                reply_text="Maybe open on Saturday.",
            )
        ]
    )
    workflow = LeadRouterWorkflow(
        db=memory_db, faq=faq_store, ai_client=ai, confidence_threshold=0.75
    )

    res = workflow.process_event(_event("evt-low", "conv-low", "Are you open on Christmas Eve?"))

    assert res.outcome == "handed_off_to_sales"
    assert res.conversation_owner == "sales_owned"
    assert res.handoff is not None
    assert res.handoff.reason.startswith("low_confidence_or_ungrounded")


def test_guardrail_rejects_invalid_or_missing_faq_citation(
    memory_db: Database, faq_store: FAQStore
) -> None:
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.95,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_nonexistent_id"],
                reply_text="Yes, we cover postcode 94107!",
            )
        ]
    )
    workflow = LeadRouterWorkflow(db=memory_db, faq=faq_store, ai_client=ai)

    res = workflow.process_event(
        _event("evt-bad-cite", "conv-bad-cite", "Do you cover postcode 94107?")
    )

    assert res.outcome == "handed_off_to_sales"
    assert res.conversation_owner == "sales_owned"
    assert res.handoff is not None
    assert "invalid FAQ citations" in res.handoff.reason


def test_deterministic_human_request_override(memory_db: Database, faq_store: FAQStore) -> None:
    # Even if a model misclassifies as routine_faq, deterministic regex forces sales handoff.
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.92,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_hours"],
                reply_text="We are open 8am to 6pm.",
            )
        ]
    )
    workflow = LeadRouterWorkflow(db=memory_db, faq=faq_store, ai_client=ai)

    res = workflow.process_event(
        _event("evt-human", "conv-human", "Can I speak to a real person please?")
    )

    assert res.outcome == "handed_off_to_sales"
    assert res.conversation_owner == "sales_owned"
    assert res.handoff is not None
    assert "human_requested" in res.handoff.reason


def test_reopen_conversation_restores_automated_mode(
    memory_db: Database, faq_store: FAQStore
) -> None:
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="booking_request",
                confidence=0.95,
                can_answer_from_faq=False,
                handoff_summary="Lead wants to book.",
                handoff_reason="Booking request.",
                suggested_next_action="Confirm slot.",
            ),
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.97,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_location"],
                reply_text="Tours depart from Harbor Plaza Hub at 120 Waterfront Ave.",
            ),
        ]
    )
    workflow = LeadRouterWorkflow(db=memory_db, faq=faq_store, ai_client=ai)

    first = workflow.process_event(_event("evt-r1", "conv-reopen", "Book me Saturday"))
    assert first.conversation_owner == "sales_owned"

    reopened = memory_db.reopen_conversation("conv-reopen")
    assert reopened is not None
    assert reopened.owner == "automated"
    assert memory_db.get_sales_handoffs("conv-reopen")[0].status == "resolved"

    second = workflow.process_event(_event("evt-r2", "conv-reopen", "Where do tours start?"))
    assert second.outcome == "auto_replied"
    assert second.conversation_owner == "automated"
