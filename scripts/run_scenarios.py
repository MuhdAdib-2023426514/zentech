"""Run the required assessment scenarios and save sample outputs to docs/SAMPLE_OUTPUTS.md."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from lead_router.ai_client import AIClient
from lead_router.config import Settings
from lead_router.db import Database
from lead_router.faq import FAQStore
from lead_router.main import create_app
from lead_router.models import AIAnalysisResult, MessageRecord


class DeterministicMockAIClient:
    """Offline fallback mock used only when --mock is explicitly requested."""

    def analyze_message(
        self,
        faq: FAQStore,
        history: list[MessageRecord],
        latest_message: str,
    ) -> AIAnalysisResult:
        lower = latest_message.lower()
        if "book" in lower:
            return AIAnalysisResult(
                intent="booking_request",
                confidence=0.98,
                can_answer_from_faq=False,
                handoff_summary="Lead asked about Saturday hours and now wants to book.",
                handoff_reason="Lead is ready to book a Saturday slot.",
                suggested_next_action="Check Saturday availability and confirm the booking.",
            )
        if "discount" in lower or "group of 20" in lower:
            return AIAnalysisResult(
                intent="custom_quote",
                confidence=0.97,
                can_answer_from_faq=False,
                handoff_summary="Lead requested a group discount for 20 riders.",
                handoff_reason="Group discounts require a custom sales quote.",
                suggested_next_action="Prepare a tiered quote for 20 riders and reply to the lead.",
            )
        if "postcode" in lower:
            return AIAnalysisResult(
                intent="unresolved_question",
                confidence=0.95,
                can_answer_from_faq=False,
                handoff_summary="Lead asked whether delivery covers postcode 94107.",
                handoff_reason="Specific postcode eligibility is not covered in the FAQ.",
                suggested_next_action="Check delivery coverage for 94107 and reply to the lead.",
            )
        return AIAnalysisResult(
            intent="routine_faq",
            confidence=0.99,
            can_answer_from_faq=True,
            cited_faq_ids=["faq_hours"],
            reply_text="Yes, we are open Monday through Saturday from 8:00 AM to 6:00 PM.",
        )


def _post(
    client: TestClient,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    res = client.post("/webhook/messages", json=payload, headers=headers or {})
    res.raise_for_status()
    return res.json()


def run_all_scenarios(use_mock: bool = False) -> dict[str, Any]:
    """Execute all 4 required assessment scenarios plus additional brief examples."""
    settings = Settings()
    ai_client: AIClient | None = DeterministicMockAIClient() if use_mock else None
    mode = "mock" if use_mock else f"live ({settings.gemini_model})"

    app = create_app(settings=settings, ai_client=ai_client, db=Database(":memory:"))
    client = TestClient(app)

    # Scenario 1: Routine FAQ auto-reply (single-turn)
    s1_reply = _post(
        client,
        {
            "event_id": "evt-s1-hours",
            "conversation_id": "conv-routine-1",
            "lead_name": "Maya Lin",
            "message": "Are you open on Saturdays?",
        },
    )

    # Scenario 2: Multi-turn conversation that escalates + pauses follow-ups
    s2_turn1 = _post(
        client,
        {
            "event_id": "evt-s2-t1",
            "conversation_id": "conv-escalate-1",
            "lead_name": "Alex Rivera",
            "message": "Are you open on Saturdays?",
        },
    )
    s2_turn2 = _post(
        client,
        {
            "event_id": "evt-s2-t2",
            "conversation_id": "conv-escalate-1",
            "lead_name": "Alex Rivera",
            "message": "Great, can you book me for this Saturday?",
        },
    )
    s2_turn3_paused = _post(
        client,
        {
            "event_id": "evt-s2-t3",
            "conversation_id": "conv-escalate-1",
            "lead_name": "Alex Rivera",
            "message": "Around 2pm works best for me.",
        },
    )

    # Scenario 3: Duplicate event replay (both auto-reply event & escalation event)
    replies_before = len(client.get("/api/channel/replies").json())
    handoffs_before = len(client.get("/api/channel/handoffs").json())

    s3_dup_faq = _post(
        client,
        {
            "event_id": "evt-s1-hours",
            "conversation_id": "conv-routine-1",
            "lead_name": "Maya Lin",
            "message": "Are you open on Saturdays?",
        },
    )
    s3_dup_handoff = _post(
        client,
        {
            "event_id": "evt-s2-t2",
            "conversation_id": "conv-escalate-1",
            "lead_name": "Alex Rivera",
            "message": "Great, can you book me for this Saturday?",
        },
    )

    replies_after = len(client.get("/api/channel/replies").json())
    handoffs_after = len(client.get("/api/channel/handoffs").json())

    # Scenario 4: AI Service Failure (fail-safe routing to sales)
    s4_ai_failure = _post(
        client,
        {
            "event_id": "evt-s4-fail",
            "conversation_id": "conv-failure-1",
            "lead_name": "Jordan Lee",
            "message": "How much is a full-day e-bike rental?",
        },
        headers={"X-Simulate-AI-Failure": "true"},
    )

    # Additional Brief Examples: Custom Quote & Unresolved Postcode
    s5_group_discount = _post(
        client,
        {
            "event_id": "evt-s5-group",
            "conversation_id": "conv-quote-1",
            "lead_name": "Sam Patel",
            "message": "Can you give me a discount for a group of 20?",
        },
    )
    s6_postcode = _post(
        client,
        {
            "event_id": "evt-s6-postcode",
            "conversation_id": "conv-postcode-1",
            "lead_name": "Taylor Chen",
            "message": "Does your service cover my postcode 94107?",
        },
    )

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "mode": mode,
        "scenario_1_routine_reply": s1_reply,
        "scenario_2_escalating_conversation": {
            "turn_1_faq": s2_turn1,
            "turn_2_booking_handoff": s2_turn2,
            "turn_3_paused_after_sales_owned": s2_turn3_paused,
        },
        "scenario_3_duplicate_event_replay": {
            "channel_counts_before": {
                "outgoing_replies": replies_before,
                "sales_handoffs": handoffs_before,
            },
            "replayed_faq_event": s3_dup_faq,
            "replayed_handoff_event": s3_dup_handoff,
            "channel_counts_after": {
                "outgoing_replies": replies_after,
                "sales_handoffs": handoffs_after,
            },
        },
        "scenario_4_ai_failure_fallback": s4_ai_failure,
        "additional_brief_examples": {
            "group_discount_custom_quote": s5_group_discount,
            "postcode_unresolved_question": s6_postcode,
        },
    }


def render_markdown(results: dict[str, Any]) -> str:
    """Render scenario results into a clean Markdown artifact for review."""
    s1 = results["scenario_1_routine_reply"]
    s2 = results["scenario_2_escalating_conversation"]
    s3 = results["scenario_3_duplicate_event_replay"]
    s4 = results["scenario_4_ai_failure_fallback"]
    s5 = results["additional_brief_examples"]["group_discount_custom_quote"]
    s6 = results["additional_brief_examples"]["postcode_unresolved_question"]

    def _json_block(data: Any) -> str:
        return "```json\n" + json.dumps(data, indent=2) + "\n```"

    lines = [
        "# Sample Scenario Outputs",
        "",
        f"- **Generated at (UTC):** `{results['generated_at']}`",
        f"- **Execution mode:** `{results['mode']}`",
        "",
        "## Summary Matrix",
        "",
        "| Scenario | Outcome | Owner | Key Proof |",
        "|---|---|---|---|",
        (
            f"| 1. Routine FAQ (`Are you open on Saturdays?`) | `{s1['outcome']}` | "
            f"`{s1['conversation_owner']}` | Cited `{s1['reply']['cited_faq_ids']}` |"
        ),
        (
            f"| 2. Multi-Turn Escalation (FAQ → Book Saturday → Follow-up) | "
            f"`{s2['turn_2_booking_handoff']['outcome']}` → "
            f"`{s2['turn_3_paused_after_sales_owned']['outcome']}` | "
            f"`{s2['turn_3_paused_after_sales_owned']['conversation_owner']}` | "
            f"History has {len(s2['turn_2_booking_handoff']['handoff']['conversation_history'])} "
            f"turns; turn 3 paused |"
        ),
        (
            f"| 3. Duplicate Event Replay (`evt-s1-hours` & `evt-s2-t2`) | "
            f"`duplicate=True` | unchanged | Replies "
            f"{s3['channel_counts_before']['outgoing_replies']}"
            f"→{s3['channel_counts_after']['outgoing_replies']}, "
            f"Handoffs {s3['channel_counts_before']['sales_handoffs']}"
            f"→{s3['channel_counts_after']['sales_handoffs']} |"
        ),
        (
            f"| 4. AI Service Failure (`X-Simulate-AI-Failure: true`) | `{s4['outcome']}` | "
            f"`{s4['conversation_owner']}` | Reason `{s4['handoff']['reason']}` |"
        ),
        (
            f"| 5. Custom Quote (`discount for a group of 20`) | `{s5['outcome']}` | "
            f"`{s5['conversation_owner']}` | Intent `{s5['intent']}` |"
        ),
        (
            f"| 6. Unresolved Postcode (`cover my postcode 94107?`) | `{s6['outcome']}` | "
            f"`{s6['conversation_owner']}` | Intent `{s6['intent']}` |"
        ),
        "",
        "---",
        "",
        "## Scenario 1 — Routine FAQ Auto-Reply",
        _json_block(s1),
        "",
        "## Scenario 2 — Multi-Turn Conversation That Escalates (and Pauses Bot Replies)",
        "### Turn 1: Routine Question",
        _json_block(s2["turn_1_faq"]),
        "### Turn 2: Follow-Up Booking Request (Escalated with Earlier Exchange)",
        _json_block(s2["turn_2_booking_handoff"]),
        "### Turn 3: Follow-Up After Sales Owns Conversation (Auto-Reply Paused)",
        _json_block(s2["turn_3_paused_after_sales_owned"]),
        "",
        "## Scenario 3 — Duplicate Event Replay (Idempotency)",
        _json_block(s3),
        "",
        "## Scenario 4 — AI Service Failure (Fail-Safe Routing to Sales)",
        _json_block(s4),
        "",
        "## Additional Brief Examples (Custom Quote & Unresolved Postcode)",
        "### Group of 20 Discount Request",
        _json_block(s5),
        "### Postcode Coverage Check",
        _json_block(s6),
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run assessment scenarios and export samples.")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use deterministic mock AI instead of live Gemini.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/SAMPLE_OUTPUTS.md"),
        help="Path to write Markdown report.",
    )
    args = parser.parse_args()

    results = run_all_scenarios(use_mock=args.mock)
    markdown = render_markdown(results)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(markdown, encoding="utf-8")
    print(f"Wrote sample scenario outputs ({results['mode']}) to {args.output}")


if __name__ == "__main__":
    main()
