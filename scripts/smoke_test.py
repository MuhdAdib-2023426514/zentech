"""Post-deployment smoke test verifying a live running lead-router instance."""

from __future__ import annotations

import argparse
import sys
import time
import uuid

import httpx


def wait_for_health(
    client: httpx.Client,
    timeout_seconds: float = 30.0,
    expected_version: str | None = None,
) -> dict:
    """Poll /health until the service is ready or timeout expires."""
    deadline = time.monotonic() + timeout_seconds
    last_err: str = "no response"
    while time.monotonic() < deadline:
        try:
            res = client.get("/health")
            if res.status_code == 200:
                payload = res.json()
                if payload.get("status") == "ok":
                    if expected_version and payload.get("version") != expected_version:
                        raise AssertionError(
                            f"Expected version {expected_version!r}, got {payload.get('version')!r}"
                        )
                    return payload
            last_err = f"HTTP {res.status_code}: {res.text[:120]}"
        except AssertionError:
            raise
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
        time.sleep(1.0)
    raise RuntimeError(f"Service did not become healthy within {timeout_seconds}s ({last_err})")


def run_smoke_test(
    base_url: str,
    *,
    expected_version: str | None = None,
    wait_seconds: float = 30.0,
) -> None:
    """Execute end-to-end verification against a deployed service instance."""
    run_id = uuid.uuid4().hex[:8]
    print(f"[smoke] Target: {base_url} (run_id={run_id})")

    with httpx.Client(base_url=base_url, timeout=30.0) as client:
        # 1. Health & UI availability
        health = wait_for_health(
            client,
            timeout_seconds=wait_seconds,
            expected_version=expected_version,
        )
        assert health["faq_entries"] >= 5, f"Unexpected faq_entries: {health}"
        print(
            f"[smoke] PASS /health (version={health['version']}, "
            f"model={health['model']}, faq_entries={health['faq_entries']})"
        )

        ui_res = client.get("/")
        assert ui_res.status_code == 200 and "CityRide" in ui_res.text
        print("[smoke] PASS / (Live Demo UI served)")

        # 2. Routine FAQ auto-reply (live Gemini)
        conv_flow = f"smoke-conv-{run_id}"
        evt_faq = f"smoke-evt-faq-{run_id}"
        r1 = client.post(
            "/webhook/messages",
            json={
                "event_id": evt_faq,
                "conversation_id": conv_flow,
                "lead_name": "Smoke Test Lead",
                "message": "Are you open on Saturdays?",
            },
        )
        r1.raise_for_status()
        d1 = r1.json()
        assert d1["outcome"] == "auto_replied", f"Expected auto_replied, got {d1}"
        assert d1["conversation_owner"] == "automated"
        assert "faq_hours" in d1["reply"]["cited_faq_ids"]
        print(f"[smoke] PASS routine FAQ auto-reply (cited={d1['reply']['cited_faq_ids']})")

        # 3. Multi-turn escalation to sales
        evt_book = f"smoke-evt-book-{run_id}"
        r2 = client.post(
            "/webhook/messages",
            json={
                "event_id": evt_book,
                "conversation_id": conv_flow,
                "lead_name": "Smoke Test Lead",
                "message": "Great, can you book me for this Saturday?",
            },
        )
        r2.raise_for_status()
        d2 = r2.json()
        assert d2["outcome"] == "handed_off_to_sales", f"Expected handoff, got {d2}"
        assert d2["conversation_owner"] == "sales_owned"
        assert d2["handoff"] is not None
        assert len(d2["handoff"]["conversation_history"]) >= 3
        assert d2["handoff"]["summary"].strip()
        assert d2["handoff"]["reason"].strip()
        assert d2["handoff"]["suggested_next_action"].strip()
        print(f"[smoke] PASS multi-turn escalation (reason={d2['handoff']['reason'][:60]})")

        # 4. Ownership pause on post-handoff follow-up
        evt_paused = f"smoke-evt-paused-{run_id}"
        r3 = client.post(
            "/webhook/messages",
            json={
                "event_id": evt_paused,
                "conversation_id": conv_flow,
                "lead_name": "Smoke Test Lead",
                "message": "2pm would be ideal.",
            },
        )
        r3.raise_for_status()
        d3 = r3.json()
        assert d3["outcome"] == "paused_sales_owned", f"Expected paused_sales_owned, got {d3}"
        assert d3["reply"] is None and d3["handoff"] is None
        print("[smoke] PASS ownership lock (auto-replies paused once sales_owned)")

        # 5. Idempotency / duplicate event replay
        replies_before = len(
            client.get("/api/channel/replies", params={"conversation_id": conv_flow}).json()
        )
        handoffs_before = len(
            client.get("/api/channel/handoffs", params={"conversation_id": conv_flow}).json()
        )
        r_dup = client.post(
            "/webhook/messages",
            json={
                "event_id": evt_faq,
                "conversation_id": conv_flow,
                "lead_name": "Smoke Test Lead",
                "message": "Are you open on Saturdays?",
            },
        )
        r_dup.raise_for_status()
        assert r_dup.json()["duplicate"] is True
        replies_after = len(
            client.get("/api/channel/replies", params={"conversation_id": conv_flow}).json()
        )
        handoffs_after = len(
            client.get("/api/channel/handoffs", params={"conversation_id": conv_flow}).json()
        )
        assert replies_after == replies_before
        assert handoffs_after == handoffs_before
        print("[smoke] PASS duplicate event replay (zero duplicate replies or handoffs)")

        # 6. Simulated AI service failure -> fail-safe handoff
        conv_fail = f"smoke-fail-{run_id}"
        r_fail = client.post(
            "/webhook/messages",
            headers={"X-Simulate-AI-Failure": "true"},
            json={
                "event_id": f"smoke-evt-fail-{run_id}",
                "conversation_id": conv_fail,
                "lead_name": "Failure Test Lead",
                "message": "How much is a guided tour?",
            },
        )
        r_fail.raise_for_status()
        d_fail = r_fail.json()
        assert d_fail["outcome"] == "handed_off_to_sales"
        assert d_fail["handoff"]["reason"] == "ai_failure"
        print("[smoke] PASS AI failure fallback (reason=ai_failure)")

    print("[smoke] ALL POST-DEPLOYMENT SMOKE CHECKS PASSED!")


def main() -> int:
    parser = argparse.ArgumentParser(description="Post-deployment smoke test for lead-router.")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Base URL of the deployed service.",
    )
    parser.add_argument(
        "--expected-version",
        default=None,
        help="Optional expected APP_VERSION string returned by /health.",
    )
    parser.add_argument(
        "--wait-seconds",
        type=float,
        default=30.0,
        help="Seconds to wait for /health to become ready.",
    )
    args = parser.parse_args()

    try:
        run_smoke_test(
            args.base_url.rstrip("/"),
            expected_version=args.expected_version,
            wait_seconds=args.wait_seconds,
        )
        return 0
    except Exception as exc:
        print(f"[smoke] FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
