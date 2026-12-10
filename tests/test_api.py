"""FastAPI HTTP integration tests for webhook, simulated channel, and admin endpoints."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from lead_router.ai_client import AIClient
from lead_router.models import AIAnalysisResult
from tests.conftest import ScriptedAIClient


def test_health_faq_and_demo_ui(make_client: Callable[[AIClient], TestClient]) -> None:
    client = make_client(ScriptedAIClient([]))

    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["faq_entries"] >= 5

    faq = client.get("/api/faq")
    assert faq.status_code == 200
    assert faq.json()["business_name"] == "CityRide Guided Tours & E-Bike Delivery"

    ui = client.get("/")
    assert ui.status_code == 200
    assert "CityRide" in ui.text


def test_webhook_and_simulated_channel_endpoints(
    make_client: Callable[[AIClient], TestClient],
) -> None:
    ai = ScriptedAIClient(
        [
            AIAnalysisResult(
                intent="routine_faq",
                confidence=0.97,
                can_answer_from_faq=True,
                cited_faq_ids=["faq_hours"],
                reply_text="We are open Saturdays 8:00 AM to 6:00 PM.",
            ),
            AIAnalysisResult(
                intent="unresolved_question",
                confidence=0.91,
                can_answer_from_faq=False,
                handoff_summary="Lead asked if delivery covers postcode 94107.",
                handoff_reason="Specific postcode eligibility is not in FAQ.",
                suggested_next_action="Verify delivery coverage for postcode 94107.",
            ),
        ]
    )
    client = make_client(ai)

    r1 = client.post(
        "/webhook/messages",
        json={
            "event_id": "evt-http-1",
            "conversation_id": "conv-http-1",
            "lead_name": "Sam",
            "message": "Are you open Saturdays?",
        },
    )
    assert r1.status_code == 200
    assert r1.json()["outcome"] == "auto_replied"

    r2 = client.post(
        "/webhook/messages",
        json={
            "event_id": "evt-http-2",
            "conversation_id": "conv-http-1",
            "lead_name": "Sam",
            "message": "Does your service cover my postcode 94107?",
        },
    )
    assert r2.status_code == 200
    assert r2.json()["outcome"] == "handed_off_to_sales"

    convs = client.get("/api/conversations").json()
    assert len(convs) == 1
    assert convs[0]["owner"] == "sales_owned"

    detail = client.get("/api/conversations/conv-http-1").json()
    assert len(detail["messages"]) == 4
    assert len(detail["outgoing_replies"]) == 2
    assert len(detail["sales_handoffs"]) == 1

    assert client.get("/api/conversations/does-not-exist").status_code == 404
    assert len(client.get("/api/channel/replies").json()) == 2
    assert len(client.get("/api/channel/handoffs").json()) == 1


def test_simulate_ai_failure_header_and_admin_toggle(
    make_client: Callable[[AIClient], TestClient],
) -> None:
    client = make_client(ScriptedAIClient([]))

    # Per-request header simulation
    r_hdr = client.post(
        "/webhook/messages",
        headers={"X-Simulate-AI-Failure": "true"},
        json={
            "event_id": "evt-hdr-fail",
            "conversation_id": "conv-hdr-fail",
            "lead_name": "Jordan",
            "message": "What are your prices?",
        },
    )
    assert r_hdr.status_code == 200
    assert r_hdr.json()["handoff"]["reason"] == "ai_failure"

    # Global admin toggle simulation
    toggle = client.post("/api/admin/simulate-failure", json={"enabled": True})
    assert toggle.status_code == 200
    assert toggle.json()["simulate_ai_failure"] is True

    r_global = client.post(
        "/webhook/messages",
        json={
            "event_id": "evt-global-fail",
            "conversation_id": "conv-global-fail",
            "lead_name": "Casey",
            "message": "Where do tours start?",
        },
    )
    assert r_global.status_code == 200
    assert r_global.json()["handoff"]["reason"] == "ai_failure"

    # Reset clears state and disables simulated failure
    reset = client.post("/api/admin/reset")
    assert reset.status_code == 200
    assert client.get("/api/conversations").json() == []
    assert client.get("/health").json()["simulate_ai_failure"] is False
