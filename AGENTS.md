# AGENTS.md

Guidelines for AI coding agents and contributors working on this repository.

## Project Overview

This repository implements the **Ad Lead Replies and Sales Handoffs** case study for a sample small business: **CityRide Guided Tours & E-Bike Delivery**.

Core goal:
- Automatically reply to routine paid-ad lead messages **only** when the answer is explicitly covered by the approved FAQ (`data/faq.json`).
- Escalate to a human sales rep with structured context (`conversation_history`, `summary`, `reason`, `suggested_next_action`) whenever a lead wants to book, requests a custom quote, asks for a person, asks something outside the approved FAQ, or when the AI service fails.
- Enforce deterministic conversation ownership (once sales owns a conversation, automated replies are paused) and event idempotency (replaying an `event_id` never produces a duplicate reply or duplicate handoff).

---

## Tech Stack

- **Runtime & Packaging:** Python 3.12+, `uv`
- **Web API & Simulated Messaging Channel:** FastAPI, Pydantic v2, SQLite
- **LLM Provider:** Google Gemini (`google-genai` SDK, default model `gemini-3.5-flash-lite`) with Structured Outputs
- **Testing & Linting:** `pytest`, `httpx`, `ruff`
- **CI/CD & Deployment:** Docker + GitHub Actions (PR checks, gated `main` deploy, post-deploy smoke test, versioned rollback)

---

## Target Repository Structure

```text
.
├── AGENTS.md                 # Agent instructions and engineering guardrails
├── README.md                 # Setup, usage, sample outputs, AI-dev verification notes
├── docs/
│   └── DESIGN.md             # Architecture, state machine, AI vs deterministic rules, rollback plan
├── data/
│   └── faq.json              # Approved business FAQ (single source of truth for auto-replies)
├── src/lead_router/
│   ├── main.py               # FastAPI app, webhook routes, simulated channel API & demo UI
│   ├── config.py             # Environment settings (Pydantic Settings)
│   ├── models.py             # Domain, API, and LLM structured-output Pydantic schemas
│   ├── db.py                 # SQLite persistence (conversations, messages, events, replies, handoffs)
│   ├── ai_client.py          # Gemini client interface + real Gemini implementation + failure/mock hooks
│   ├── workflow.py           # Deterministic guardrails + AI orchestration engine
│   └── static/               # Lightweight HTML/JS live-demo dashboard
├── tests/                    # Fast deterministic unit & integration tests (mocked LLM)
├── evals/                    # Real-LLM evaluation dataset & scoring harness
├── scripts/
│   ├── run_scenarios.py      # Generates sample results for the 4 required assessment scenarios
│   └── smoke_test.py         # Post-deployment smoke test script
├── Dockerfile
├── .env.example
└── .github/workflows/
    ├── ci.yml                # PR checks (ruff + pytest)
    └── deploy.yml            # Gated main-branch build, test-env deploy, smoke test & rollback support
```

---

## Architectural Guardrails (Non-Negotiable)

### 1. Deterministic Rules vs. AI Responsibilities
Never delegate state integrity or safety invariants to the LLM.

**Deterministic (code-enforced):**
- **Idempotency:** Check `event_id` against persisted processed events before taking any action. Duplicate events must return the prior outcome without sending another outgoing reply or creating another handoff.
- **Ownership Lock:** Maintain explicit conversation status (`automated` | `sales_owned`). If `sales_owned`, append the incoming lead message to history for sales visibility and **do not** invoke the AI or send an automated reply.
- **Schema & Grounding Validation:** Validate all LLM responses against strict Pydantic schemas and verify cited FAQ IDs actually exist in `data/faq.json`.
- **Fail-Safe Escalation:** Any LLM timeout, API error, malformed response, low-confidence result, or missing FAQ citation must automatically escalate the conversation to `sales_owned` with reason `ai_failure` or `low_confidence_or_ungrounded`.

**AI (`gemini-3.5-flash-lite`):**
- Classify intent (`routine_faq`, `booking_request`, `custom_quote`, `human_requested`, `unresolved_question`).
- Answer `routine_faq` questions strictly from `data/faq.json`, citing matching FAQ entry IDs.
- Summarize multi-turn conversation history and draft `summary`, `reason`, and `suggested_next_action` for sales handoffs.

### 2. Strict FAQ Grounding
- Auto-replies must **never** fabricate opening hours, prices, postcode coverage, discounts, or booking confirmations.
- If a question is partially answerable and partially a booking/quote/unanswered request (e.g., *"Are you open Saturday and can you book me for 2pm?"*), prefer **handoff to sales** over a misleading auto-reply.

### 3. Simulated Channel Fidelity
- Every outgoing message to a lead must be persisted in `outgoing_replies`.
- Every sales escalation must be persisted in `sales_handoffs` with:
  - `conversation_history`
  - `summary`
  - `reason`
  - `suggested_next_action`
- A single conversation should only create **one** active sales handoff unless explicitly reopened.

---

## Security & Secret Handling

- **Never** commit `.env`, API keys, or credentials to git.
- **Never** print, log, or embed `GEMINI_API_KEY` in console output, test fixtures, or documentation.
- Keep `.env.example` up to date with placeholder values only.
- Unit and integration tests in `tests/` must use fake/mocked AI clients so PR CI runs safely without requiring live secrets.

---

## Development & Verification Commands

Once the project is scaffolded, use `uv` for all commands:

```bash
# Install dependencies
uv sync --dev

# Lint and format check
uv run ruff check .
uv run ruff format --check .

# Run unit & integration tests (mocked LLM, fast)
uv run pytest -v

# Start local server (API + Live Demo UI)
uv run uvicorn lead_router.main:app --reload --port 8000

# Generate sample scenario outputs (4 required scenarios)
uv run python scripts/run_scenarios.py

# Run real Gemini evaluation suite (requires GEMINI_API_KEY in .env)
uv run python evals/run_evals.py

# Run post-deployment smoke test against a running instance
uv run python scripts/smoke_test.py --base-url http://127.0.0.1:8000
```

---

## Verification Checklist Before Completing Any Task

1. `uv run ruff check .` and `uv run ruff format --check .` pass with zero errors.
2. `uv run pytest -v` passes completely.
3. All 4 core scenarios remain verified:
   - Routine FAQ reply (grounded in `data/faq.json`)
   - Multi-turn conversation escalating to sales (with history, summary, reason, next action) and pausing further bot replies
   - Duplicate `event_id` replay (no duplicate reply, no duplicate handoff)
   - AI service failure (graceful fallback handoff to sales)
4. Prompt or FAQ changes are validated with `evals/run_evals.py`.
5. Documentation (`README.md`, `docs/DESIGN.md`) reflects the actual implementation.
