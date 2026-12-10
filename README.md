# CityRide — Ad Lead Replies & Sales Handoffs

Automated paid-ad lead triage workflow built for the **AI Engineer Case Study: Ad Lead Replies and Sales Handoffs**.

**Sample Business:** **CityRide Guided Tours & E-Bike Delivery**
- Automatically answers routine lead questions **strictly grounded** in the approved FAQ ([`data/faq.json`](data/faq.json)).
- Escalates leads to sales with structured context (`conversation_history`, `summary`, `reason`, `suggested_next_action`) whenever a lead wants to book, requests a custom quote, asks for a person, asks something outside the approved FAQ, or when the AI service fails.
- Enforces **deterministic conversation ownership** (once sales owns a conversation, automated replies are paused) and **event idempotency** (replaying an `event_id` never triggers a duplicate reply or duplicate handoff).

---

## Deliverables Map

| Assessment Deliverable | Location |
|---|---|
| **1. Solution Design** (reply/handoff rules, ownership state machine, AI vs. deterministic boundaries) | [`docs/DESIGN.md`](docs/DESIGN.md) |
| **2. Approved FAQ** (single source of truth for auto-replies) | [`data/faq.json`](data/faq.json) |
| **3. Working Automation & Live Demo UI** | [`src/lead_router/`](src/lead_router/) |
| **4. Sample Scenario Outputs** (routine reply, escalation, duplicate replay, AI failure) | [`docs/SAMPLE_OUTPUTS.md`](docs/SAMPLE_OUTPUTS.md) & [`scripts/run_scenarios.py`](scripts/run_scenarios.py) |
| **5. Automated Tests & Live Gemini Evaluation** | [`tests/`](tests/), [`evals/run_evals.py`](evals/run_evals.py), [`evals/EVAL_REPORT.md`](evals/EVAL_REPORT.md) |
| **6. CI/CD, Smoke Test & Rollback** | [`.github/workflows/ci.yml`](.github/workflows/ci.yml), [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml), [`.github/workflows/rollback.yml`](.github/workflows/rollback.yml), [`Dockerfile`](Dockerfile), [`scripts/smoke_test.py`](scripts/smoke_test.py) |
| **7. AI-Assisted Development & Verification Notes** | [Section below](#how-ai-tools-were-used-and-verified) & [`AGENTS.md`](AGENTS.md) |

---

## Quickstart & Live Demo (Second Interview)

### Prerequisites
- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/)
- A Google Gemini API key

### 1. Configure Environment Safely
```bash
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=<your_key> (never commit .env)
```

### 2. Install Dependencies & Start the App
```bash
uv sync --dev
uv run uvicorn lead_router.main:app --reload --port 8000
```

Open **http://127.0.0.1:8000** for the **Live Demo Dashboard** (or `http://127.0.0.1:8000/docs` for interactive Swagger API docs).

### 3. Live Interview Demo Walkthrough (2 Minutes)
1. Click **1. Routine FAQ (Auto-Reply)** → sends `"Are you open on Saturdays?"` on `conv-demo-1` → receives grounded auto-reply citing `faq_hours`, conversation stays `AUTOMATED`.
2. Click **2. Follow-Up Booking (Escalate to Sales)** → sends `"Great, can you book me for this Saturday?"` on `conv-demo-1` → escalates to `SALES OWNED`, creates a structured Sales Handoff containing the full 3-message history, summary, reason, and suggested next action.
3. Click **3. Follow-Up After Handoff (Paused)** → sends `"Around 2pm would work great."` → logged to transcript for sales visibility with **zero automated reply** (`paused_sales_owned`).
4. Click **Replay Last Event** → resends the exact same `event_id` → returns `duplicate: true` with zero duplicate replies or handoffs.
5. Click **6. AI Service Failure** (or toggle **Simulate AI Failure**) → routes safely to sales with `reason: "ai_failure"`.

---

## Summary of Sample Scenario Outputs

Generated against live **`gemini-3.5-flash-lite`** via `uv run python scripts/run_scenarios.py` (full JSON payloads in [`docs/SAMPLE_OUTPUTS.md`](docs/SAMPLE_OUTPUTS.md)):

| Scenario | Outcome | Owner | Verified Behavior |
|---|---|---|---|
| **1. Routine FAQ** (`"Are you open on Saturdays?"`) | `auto_replied` | `automated` | Grounded answer citing `["faq_hours"]` |
| **2. Multi-Turn Escalation** (Saturday hours → `"Great, can you book me for this Saturday?"` → `"Around 2pm works best"`) | `handed_off_to_sales` → `paused_sales_owned` | `sales_owned` | Handoff includes full 3-message exchange, summary, reason & next action; turn 3 paused |
| **3. Duplicate Event Replay** (replaying FAQ & handoff `event_id`s) | `duplicate: true` | unchanged | Outgoing replies `3→3`, sales handoffs `1→1` (no duplicates) |
| **4. AI Service Failure** (`X-Simulate-AI-Failure: true`) | `handed_off_to_sales` | `sales_owned` | Fail-safe handoff with `reason: "ai_failure"` + polite lead acknowledgment |
| **5. Custom Quote** (`"Can you give me a discount for a group of 20?"`) | `handed_off_to_sales` | `sales_owned` | Escalated as `custom_quote` |
| **6. Unresolved Question** (`"Does your service cover my postcode 94107?"`) | `handed_off_to_sales` | `sales_owned` | Escalated as `unresolved_question` (never fabricates postcode coverage) |

---

## Testing & AI Evaluation

### Deterministic Unit & Integration Tests (Fast, Mocked LLM)
Runs on every Pull Request without requiring live API secrets:
```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest -v
```
Covers: routine FAQ grounding, multi-turn escalation, `sales_owned` pause lock, reopen flow, duplicate `event_id` idempotency, AI outage fallback, low-confidence rejection, invalid FAQ citation rejection, deterministic human-request override, and FastAPI endpoints (**11/11 passing**).

### Live Gemini Evaluation Suite
Evaluates real `gemini-3.5-flash-lite` over 16 labeled single-turn, multi-turn, out-of-FAQ, and mixed-intent adversarial test cases:
```bash
uv run python evals/run_evals.py
```
Latest results ([`evals/EVAL_REPORT.md`](evals/EVAL_REPORT.md)): **16/16 passed (100.0%)** across `routine_faq`, `booking_request`, `multi_turn_escalation`, `custom_quote`, `human_requested`, `unresolved_question`, and `mixed_intent_safety`.

---

## CI/CD, Secret Handling, Smoke Test & Rollback

### GitHub Actions Pipelines
1. **Pull Request Checks ([`.github/workflows/ci.yml`](.github/workflows/ci.yml))**
   - Verifies `.env` is never committed to git.
   - Runs `ruff check`, `ruff format --check`, `pytest -v` (mocked AI), and scenario runner verification (`--mock`).
   - Requires zero live secrets so untrusted PRs run safely.
2. **Gated Deployment & Smoke Test on `main` ([`.github/workflows/deploy.yml`](.github/workflows/deploy.yml))**
   - **Gate:** Runs `quality-gate` first; deployment (`deploy-test-env`) runs **only** if every check passes.
   - **Safe Secrets:** Reads `GEMINI_API_KEY` from GitHub Actions Secrets (`Settings → Secrets and variables → Actions`), validates presence without printing it, and passes it into the container via environment variable (`-e GEMINI_API_KEY`). `.dockerignore` blocks `.env` from ever entering Docker images.
   - **Versioned Build & Deploy:** Builds `lead-router:<short-sha>` with `APP_VERSION=<short-sha>` and runs it in the pipeline-managed `test` environment.
   - **Post-Deployment Smoke Test:** Executes [`scripts/smoke_test.py`](scripts/smoke_test.py) verifying `/health` (matching deployed `APP_VERSION`), `/`, live Gemini routine FAQ reply, multi-turn booking handoff, `sales_owned` pause, duplicate event replay, and simulated AI failure fallback.
   - **Release Audit Artifact:** Uploads `release-manifest-<short-sha>.json` for traceability.
3. **Rollback Path ([`.github/workflows/rollback.yml`](.github/workflows/rollback.yml))**
   - **Option A — Immediate Pipeline Rollback (Workflow Dispatch):** Trigger **Rollback Test Environment** in GitHub Actions with `target_ref` (last known-good commit SHA or git tag) and `reason`. The workflow checks out `target_ref`, verifies unit tests, builds & deploys `lead-router:rollback-<sha>`, and re-runs `scripts/smoke_test.py` against the rolled-back version.
   - **Option B — Git History Rollback:** Run `git revert <bad-commit> && git push origin main`, which automatically deploys the reverted code through the standard gated `deploy.yml` pipeline and post-deployment smoke test.

### Setting Up GitHub Secrets (Before Pushing to GitHub)
Add `GEMINI_API_KEY` under **Repository Settings → Secrets and variables → Actions → New repository secret** (or via GitHub CLI):
```bash
gh secret set GEMINI_API_KEY < <(grep '^GEMINI_API_KEY=' .env | cut -d= -f2-)
```

### Running the Smoke Test Locally
```bash
# Terminal 1
uv run uvicorn lead_router.main:app --port 8000

# Terminal 2
uv run python scripts/smoke_test.py --base-url http://127.0.0.1:8000
```

---

## How AI Tools Were Used and Verified

AI coding assistance was used throughout design and implementation under strict engineering guardrails:

1. **Guardrails First (`AGENTS.md`):** Before writing application code, I authored [`AGENTS.md`](AGENTS.md) specifying non-negotiable invariants (deterministic idempotency, deterministic ownership locks, strict FAQ citation validation, fail-safe escalation, secret hygiene, and verification commands).
2. **Scoped Code Generation:** AI tools helped scaffold the FastAPI app, SQLite schema, Pydantic models, HTML/JS demo dashboard, test fixtures, and GitHub Actions workflows.
3. **Independent Verification & Caught Issues:**
   - **Static & Unit Gates:** Verified every change with `ruff check`, `ruff format --check`, and 11 deterministic mocked tests (`pytest`) that test edge cases like low confidence, hallucinated FAQ IDs, human-request overrides, duplicate webhooks, and provider outages.
   - **Live Model Verification:** Rather than trusting training-era model names, I ran live calls against the Gemini API during development—which caught that `gemini-2.5-flash` returned `404 NOT_FOUND` for new accounts and surfaced `gemini-3.5-flash-lite`, which was then validated across all 16 live evaluation cases (**100% pass rate**).
   - **Toolchain Pinning Check:** Checked the installed `uv` version (`0.9.10`) so `Dockerfile` pins a matching `uv:0.9` image for lockfile compatibility.
   - **End-to-End HTTP Verification:** Ran [`scripts/smoke_test.py`](scripts/smoke_test.py) against a live running `uvicorn` server to validate real HTTP serialization, SQLite persistence, and live Gemini responses.
