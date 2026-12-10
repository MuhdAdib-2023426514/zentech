"""Live Gemini evaluation harness for routing accuracy, FAQ grounding, and handoff quality."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lead_router.ai_client import GeminiAIClient
from lead_router.config import Settings
from lead_router.db import Database
from lead_router.faq import FAQStore
from lead_router.models import IncomingMessageEvent
from lead_router.workflow import LeadRouterWorkflow

DATASET_PATH = Path(__file__).parent / "dataset.json"
DEFAULT_REPORT_PATH = Path(__file__).parent / "EVAL_REPORT.md"


def evaluate_case(
    case: dict[str, Any],
    faq: FAQStore,
    ai_client: GeminiAIClient,
    confidence_threshold: float,
) -> dict[str, Any]:
    """Run a single evaluation case through an isolated workflow instance."""
    db = Database(":memory:")
    workflow = LeadRouterWorkflow(
        db=db,
        faq=faq,
        ai_client=ai_client,
        confidence_threshold=confidence_threshold,
    )

    t0 = time.perf_counter()
    last_response = None
    for idx, turn_text in enumerate(case["turns"], start=1):
        event = IncomingMessageEvent(
            event_id=f"eval-{case['id']}-t{idx}",
            conversation_id=f"eval-conv-{case['id']}",
            lead_name="Eval Lead",
            message=turn_text,
        )
        last_response = workflow.process_event(event)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    db.close()

    assert last_response is not None

    failures: list[str] = []

    # 1. Outcome match (auto_replied vs handed_off_to_sales)
    if last_response.outcome != case["expected_outcome"]:
        failures.append(f"outcome={last_response.outcome} (expected {case['expected_outcome']})")

    # 2. Intent match
    expected_intents = case.get("expected_intents", [])
    if expected_intents and last_response.intent not in expected_intents:
        failures.append(f"intent={last_response.intent} (expected one of {expected_intents})")

    # 3. FAQ grounding checks for auto-replies
    if case["expected_outcome"] == "auto_replied":
        if last_response.reply is None:
            failures.append("missing reply object")
        else:
            cited = set(last_response.reply.cited_faq_ids)
            expected_faq_ids = set(case.get("expected_faq_ids", []))
            if not expected_faq_ids.issubset(cited):
                failures.append(
                    f"cited_faq_ids={sorted(cited)} missing expected {sorted(expected_faq_ids)}"
                )
            must_contain_any = case.get("must_contain_any", [])
            if must_contain_any:
                body_lower = last_response.reply.body.lower()
                if not any(token.lower() in body_lower for token in must_contain_any):
                    failures.append(
                        f"reply missing expected grounded fact (any of {must_contain_any})"
                    )

    # 4. Handoff completeness checks for escalations
    if case["expected_outcome"] == "handed_off_to_sales":
        if last_response.conversation_owner != "sales_owned":
            failures.append(f"owner={last_response.conversation_owner} (expected sales_owned)")
        if last_response.handoff is None:
            failures.append("missing sales_handoff payload")
        else:
            h = last_response.handoff
            if not h.summary.strip():
                failures.append("empty handoff summary")
            if not h.reason.strip():
                failures.append("empty handoff reason")
            if not h.suggested_next_action.strip():
                failures.append("empty suggested_next_action")
            min_history = case.get("min_history_len", len(case["turns"]))
            if len(h.conversation_history) < min_history:
                failures.append(
                    f"conversation_history len={len(h.conversation_history)} < {min_history}"
                )

    return {
        "id": case["id"],
        "category": case["category"],
        "passed": len(failures) == 0,
        "failures": failures,
        "expected_outcome": case["expected_outcome"],
        "actual_outcome": last_response.outcome,
        "actual_intent": last_response.intent,
        "confidence": last_response.confidence,
        "cited_faq_ids": last_response.reply.cited_faq_ids if last_response.reply else [],
        "latency_ms": elapsed_ms,
    }


def render_markdown_report(
    *,
    model: str,
    results: list[dict[str, Any]],
) -> str:
    """Render evaluation metrics and per-case details to Markdown."""
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    pass_rate = (passed / total * 100.0) if total else 0.0
    avg_latency = (sum(r["latency_ms"] for r in results) / total) if total else 0.0

    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        by_category[r["category"]].append(r)

    lines = [
        "# Live Gemini Evaluation Report",
        "",
        f"- **Generated at (UTC):** `{datetime.now(UTC).isoformat()}`",
        f"- **Model:** `{model}`",
        f"- **Overall Pass Rate:** **{passed}/{total} ({pass_rate:.1f}%)**",
        f"- **Average Latency:** `{avg_latency:.0f} ms`",
        "",
        "## Score Breakdown by Category",
        "",
        "| Category | Passed | Total | Pass Rate |",
        "|---|---:|---:|---:|",
    ]
    for category, items in by_category.items():
        cat_passed = sum(1 for item in items if item["passed"])
        cat_rate = cat_passed / len(items) * 100.0
        lines.append(f"| `{category}` | {cat_passed} | {len(items)} | {cat_rate:.1f}% |")

    lines.extend(
        [
            "",
            "## Case-by-Case Results",
            "",
            "| Case ID | Category | Expected | Actual | Intent | Citations | Latency | Status |",
            "|---|---|---|---|---|---|---:|---|",
        ]
    )
    for r in results:
        status = "PASS" if r["passed"] else f"FAIL ({'; '.join(r['failures'])})"
        citations = ", ".join(r["cited_faq_ids"]) if r["cited_faq_ids"] else "-"
        lines.append(
            f"| `{r['id']}` | `{r['category']}` | `{r['expected_outcome']}` | "
            f"`{r['actual_outcome']}` | `{r['actual_intent']}` | `{citations}` | "
            f"{r['latency_ms']:.0f} ms | {status} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run live Gemini evaluation suite.")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    parser.add_argument("--min-pass-rate", type=float, default=90.0)
    args = parser.parse_args()

    settings = Settings()
    if not settings.gemini_api_key.strip():
        print("ERROR: GEMINI_API_KEY is not set in environment or .env", file=sys.stderr)
        return 2

    faq = FAQStore.from_file(settings.faq_path)
    ai_client = GeminiAIClient(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        timeout_seconds=settings.ai_timeout_seconds,
    )
    dataset = json.loads(args.dataset.read_text(encoding="utf-8"))

    print(f"Running {len(dataset)} evaluation cases against {settings.gemini_model}...")
    results: list[dict[str, Any]] = []
    for case in dataset:
        result = evaluate_case(case, faq, ai_client, settings.confidence_threshold)
        results.append(result)
        badge = "PASS" if result["passed"] else "FAIL"
        print(
            f"  [{badge}] {result['id']:<32} outcome={result['actual_outcome']:<20} "
            f"intent={str(result['actual_intent']):<20} ({result['latency_ms']:.0f} ms)"
        )
        if result["failures"]:
            for reason in result["failures"]:
                print(f"         -> {reason}")

    passed = sum(1 for r in results if r["passed"])
    pass_rate = (passed / len(results) * 100.0) if results else 0.0
    print(f"\nSummary: {passed}/{len(results)} passed ({pass_rate:.1f}%)")

    report_md = render_markdown_report(model=settings.gemini_model, results=results)
    args.report.write_text(report_md, encoding="utf-8")
    print(f"Saved report to {args.report}")

    return 0 if pass_rate >= args.min_pass_rate else 1


if __name__ == "__main__":
    raise SystemExit(main())
