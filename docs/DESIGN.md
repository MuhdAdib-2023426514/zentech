# Solution Design — Ad Lead Replies & Sales Handoffs

## 1. Overview & Business Context

**Sample Business:** **CityRide Guided Tours & E-Bike Delivery**
**Problem:** Paid-ad campaigns generate high volumes of repetitive lead inquiries (opening hours, pricing, departure location, inclusions) alongside high-value commercial inquiries (bookings, group discounts, postcode delivery checks). The sales team cannot answer every message promptly without burning time on routine FAQs.

**Goal:** Build a reliable, auditable workflow that:
1. Automatically replies to routine FAQ questions **strictly grounded** in the approved FAQ (`data/faq.json`).
2. Escalates to a human sales rep with structured context (`conversation_history`, `summary`, `reason`, `suggested_next_action`) whenever human action, commercial negotiation, or unverified knowledge is required.
3. Enforces deterministic **conversation ownership**, **event idempotency**, and **fail-safe escalation** if the AI service fails.

---

## 2. End-to-End Architecture

```mermaid
flowchart TD
    A["Incoming Lead Webhook<br/>POST /webhook/messages"] --> B{"1. Duplicate event_id?<br/>(Deterministic DB Check)"}
    B -- Yes --> B1["Return prior outcome<br/>duplicate = true<br/>No new reply or handoff"]
    B -- No --> C["Persist conversation &<br/>append lead message"]
    C --> D{"2. Conversation owner ==<br/>sales_owned?<br/>(Deterministic Lock)"}
    D -- Yes --> D1["Pause auto-reply<br/>Log message for sales visibility<br/>Record event as paused_sales_owned"]
    D -- No --> E["3. Invoke Gemini 3.5 Flash Lite<br/>(Structured JSON Output + FAQ + History)"]
    E -- "Timeout / API Error /<br/>Malformed Output" --> F["Fail-Safe Handoff<br/>reason = ai_failure"]
    E -- "Valid Schema" --> G{"4. Deterministic Guardrails<br/>- Explicit human request?<br/>- Intent == routine_faq?<br/>- can_answer_from_faq == true?<br/>- confidence >= 0.75?<br/>- All cited_faq_ids exist in faq.json?"}
    G -- "Pass" --> H["Record outgoing reply<br/>(faq_auto_reply)<br/>Append bot message<br/>Keep owner = automated"]
    G -- "Fail / Non-FAQ Intent" --> I["Create Sales Handoff<br/>(history, summary, reason, next_action)<br/>Send brief acknowledgment<br/>Set owner = sales_owned"]
    F --> I2["Create Sales Handoff<br/>(deterministic fallback context)<br/>Send brief acknowledgment<br/>Set owner = sales_owned"]
```

---

## 3. Reply vs. Handoff Decision Rules

Every incoming message on an `automated` conversation is classified into one of five intents:

| Intent | Example Message | Action | Reason / Policy |
|---|---|---|---|
| `routine_faq` | *"Are you open on Saturdays?"* | **Auto-reply** (if all guardrails pass) | Strictly grounded in `data/faq.json` with valid `cited_faq_ids`. |
| `booking_request` | *"Great, can you book me for this Saturday?"* | **Hand off to sales** | Bot cannot check live slots or confirm bookings. |
| `custom_quote` | *"Can you give me a discount for a group of 20?"* | **Hand off to sales** | Commercial negotiation / custom pricing requires sales. |
| `human_requested` | *"Can I speak to someone on your team?"* | **Hand off to sales** | Explicit user preference for a human rep (also enforced deterministically). |
| `unresolved_question` | *"Does your service cover my postcode SW1A?"* | **Hand off to sales** | Approved FAQ lacks postcode-level lookup; never guess coverage. |

### Mixed-Intent Policy
When a message combines a routine FAQ question with a booking, quote, or unanswered question (e.g., *"Are you open Saturday and can you book me for 2pm?"*), the system **prefers handing off to sales** rather than sending a partial auto-reply that risks dropping the booking intent.

### Uncertainty & Grounding Gates
Even when the LLM classifies a message as `routine_faq`, code-enforced validation **rejects** the auto-reply and escalates with `low_confidence_or_ungrounded` if:
- `can_answer_from_faq` is `false`,
- `confidence < CONFIDENCE_THRESHOLD` (default `0.75`),
- `cited_faq_ids` is empty or contains any ID not present in `data/faq.json`, or
- `reply_text` is empty.

---

## 4. Conversation Ownership State Machine

Conversation ownership is persisted in SQLite (`conversations.owner`) and enforces a strict lock once sales takes over:

```mermaid
stateDiagram-v2
    [*] --> automated : First lead message received
    automated --> automated : Routine FAQ answered<br/>(grounded + high confidence)
    automated --> sales_owned : Booking / custom quote /<br/>human requested / unresolved /<br/>low confidence / AI failure
    sales_owned --> sales_owned : Follow-up lead messages logged<br/>(auto-replies paused; no duplicate handoff)
    sales_owned --> automated : Explicit sales ops reopen<br/>(POST /api/conversations/{id}/reopen)
```

### Why Ownership Matters
1. **Prevents bot interference:** Once a sales rep receives a handoff, follow-up messages from the lead (e.g., *"Also I'd prefer 10am"*) are appended to the conversation transcript so sales sees them, while automated replies stay **paused**.
2. **Prevents duplicate handoffs:** A `sales_owned` conversation will never trigger a second handoff or repeated "passing you to sales" acknowledgment.

---

## 5. Deterministic Rules vs. AI Responsibilities

A core engineering principle of this design is **never delegating state safety or operational invariants to an LLM**.

| Responsibility | Mechanism | Rationale |
|---|---|---|
| **Event deduplication (`event_id`)** | **Deterministic** (SQLite primary key check) | Guarantees at-most-once execution even under webhook retries. |
| **Conversation ownership lock** | **Deterministic** (`owner == "sales_owned"`) | Guarantees zero automated replies once sales owns the thread. |
| **Explicit human-request override** | **Deterministic** (regex safety check + LLM) | Prevents a model misclassification from keeping a frustrated lead stuck with a bot. |
| **Schema & FAQ citation validation** | **Deterministic** (Pydantic + `faq.valid_ids` check) | Ensures replies only reference real entries in `data/faq.json`. |
| **Confidence threshold enforcement** | **Deterministic** (`confidence >= 0.75`) | Turns uncertain predictions into safe sales escalations. |
| **AI failure fallback** | **Deterministic** (`try/except AIServiceError`) | Routes leads safely to sales during API outages, timeouts, or bad responses. |
| **Intent classification & nuance** | **AI (`gemini-3.5-flash-lite`)** | Handles natural phrasing, typos, and multi-turn conversational context. |
| **Grounded FAQ reply drafting** | **AI (`gemini-3.5-flash-lite`)** | Generates natural, concise answers strictly constrained to `data/faq.json`. |
| **Sales handoff summarization** | **AI (`gemini-3.5-flash-lite`)** | Synthesizes multi-turn history into an actionable `summary`, `reason`, and `suggested_next_action`. |

---

## 6. Idempotency & Failure Handling

### Duplicate Event Replay
- Every incoming webhook carries an `event_id` (unique per message delivery attempt).
- Before any message insertion, AI invocation, or channel write, the workflow queries `processed_events` by `event_id`.
- If found, the workflow immediately returns the exact original response with `duplicate: true` and makes **zero** new entries in `messages`, `outgoing_replies`, or `sales_handoffs`.

### AI Failure Fallback
- The `GeminiAIClient` enforces an explicit request timeout (`AI_TIMEOUT_SECONDS`) and catches network, HTTP, rate-limit, and parsing failures as `AIServiceError`.
- On any AI failure:
  1. The conversation transitions to `sales_owned`.
  2. A deterministic fallback `sales_handoff` is created containing the full `conversation_history`, `reason="ai_failure"`, a concise deterministic summary referencing the latest lead message, and `suggested_next_action="Review the conversation manually and reply to the lead promptly (automated assistant unavailable)."`.
  3. A brief, polite acknowledgment is recorded in `outgoing_replies` so the lead knows a team member will follow up shortly.

---

## 7. Simulated Messaging Channel & Data Model

SQLite stores both workflow state and the simulated external channel outputs:

| Table | Purpose | Key Columns |
|---|---|---|
| `conversations` | Tracks lead metadata & ownership | `conversation_id` (PK), `lead_name`, `owner` (`automated` \| `sales_owned`) |
| `messages` | Full multi-turn transcript | `id`, `conversation_id`, `event_id`, `sender` (`lead` \| `bot` \| `sales`), `body`, `created_at` |
| `processed_events` | Idempotency ledger | `event_id` (PK), `conversation_id`, `outcome`, `response_json`, `processed_at` |
| `outgoing_replies` | Simulated outbound messaging log | `id`, `conversation_id`, `event_id`, `reply_type`, `body`, `cited_faq_ids_json` |
| `sales_handoffs` | Simulated CRM/sales queue | `id`, `conversation_id`, `event_id`, `reason`, `summary`, `suggested_next_action`, `conversation_history_json`, `status` |

---

## 8. Verification, CI/CD & Rollback Strategy

- **Unit & Integration Tests (`tests/`):** Run on every Pull Request using mocked AI clients (fast, deterministic, zero secret exposure). Covers routine FAQ replies, multi-turn escalation, ownership pause, duplicate `event_id` replay, ungrounded citation rejection, low confidence rejection, and AI failure fallback.
- **LLM Evaluation Suite (`evals/`):** Runs against real `gemini-3.5-flash-lite` over a labeled dataset measuring routing accuracy, FAQ grounding/citation validity, mixed-intent handling, and handoff quality.
- **Gated Deployment & Smoke Test (`.github/workflows/deploy.yml`):**
  1. On push to `main`, lint + test gates must pass first.
  2. Builds an immutable Docker image tagged with the commit SHA (`lead-router:<sha>`).
  3. Deploys to the pipeline-managed test environment injecting `GEMINI_API_KEY` safely from GitHub Secrets.
  4. Executes `scripts/smoke_test.py` verifying `/health`, routine reply, escalation handoff, ownership pause, duplicate replay, and simulated AI failure.
- **Rollback Plan:**
  - Every deployment builds and tags an immutable container image by commit SHA.
  - To roll back a faulty release:
    1. **Immediate rollback (manual workflow dispatch):** Run the rollback workflow/job targeting the last known-good image tag or commit SHA, which re-deploys that version and re-runs `scripts/smoke_test.py`.
    2. **Git-history rollback:** `git revert <bad-commit>` on `main` triggers the same gated CI → build → deploy → smoke-test pipeline cleanly.
