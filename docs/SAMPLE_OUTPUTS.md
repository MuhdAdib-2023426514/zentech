# Sample Scenario Outputs

- **Generated at (UTC):** `2026-12-10T00:26:41.799348+00:00`
- **Execution mode:** `live (gemini-3.5-flash-lite)`

## Summary Matrix

| Scenario | Outcome | Owner | Key Proof |
|---|---|---|---|
| 1. Routine FAQ (`Are you open on Saturdays?`) | `auto_replied` | `automated` | Cited `['faq_hours']` |
| 2. Multi-Turn Escalation (FAQ → Book Saturday → Follow-up) | `handed_off_to_sales` → `paused_sales_owned` | `sales_owned` | History has 3 turns; turn 3 paused |
| 3. Duplicate Event Replay (`evt-s1-hours` & `evt-s2-t2`) | `duplicate=True` | unchanged | Replies 3→3, Handoffs 1→1 |
| 4. AI Service Failure (`X-Simulate-AI-Failure: true`) | `handed_off_to_sales` | `sales_owned` | Reason `ai_failure` |
| 5. Custom Quote (`discount for a group of 20`) | `handed_off_to_sales` | `sales_owned` | Intent `custom_quote` |
| 6. Unresolved Postcode (`cover my postcode 94107?`) | `handed_off_to_sales` | `sales_owned` | Intent `unresolved_question` |

---

## Scenario 1 — Routine FAQ Auto-Reply
```json
{
  "event_id": "evt-s1-hours",
  "conversation_id": "conv-routine-1",
  "duplicate": false,
  "outcome": "auto_replied",
  "conversation_owner": "automated",
  "intent": "routine_faq",
  "confidence": 1.0,
  "reply": {
    "id": 1,
    "conversation_id": "conv-routine-1",
    "event_id": "evt-s1-hours",
    "reply_type": "faq_auto_reply",
    "body": "We are open Monday through Saturday from 8:00 AM to 6:00 PM (and Sunday from 9:00 AM to 4:00 PM, closed on major public holidays).",
    "cited_faq_ids": [
      "faq_hours"
    ],
    "created_at": "2026-12-10T00:26:38.214053+00:00"
  },
  "handoff": null,
  "notes": "Auto-replied grounded in FAQ entries: faq_hours."
}
```

## Scenario 2 — Multi-Turn Conversation That Escalates (and Pauses Bot Replies)
### Turn 1: Routine Question
```json
{
  "event_id": "evt-s2-t1",
  "conversation_id": "conv-escalate-1",
  "duplicate": false,
  "outcome": "auto_replied",
  "conversation_owner": "automated",
  "intent": "routine_faq",
  "confidence": 1.0,
  "reply": {
    "id": 2,
    "conversation_id": "conv-escalate-1",
    "event_id": "evt-s2-t1",
    "reply_type": "faq_auto_reply",
    "body": "Yes, we are open Monday through Saturday from 8:00 AM to 6:00 PM.",
    "cited_faq_ids": [
      "faq_hours"
    ],
    "created_at": "2026-12-10T00:26:38.995888+00:00"
  },
  "handoff": null,
  "notes": "Auto-replied grounded in FAQ entries: faq_hours."
}
```
### Turn 2: Follow-Up Booking Request (Escalated with Earlier Exchange)
```json
{
  "event_id": "evt-s2-t2",
  "conversation_id": "conv-escalate-1",
  "duplicate": false,
  "outcome": "handed_off_to_sales",
  "conversation_owner": "sales_owned",
  "intent": "booking_request",
  "confidence": 1.0,
  "reply": {
    "id": 3,
    "conversation_id": "conv-escalate-1",
    "event_id": "evt-s2-t2",
    "reply_type": "handoff_acknowledgment",
    "body": "Thanks for reaching out! I've passed your message along to our sales team, and a team member will follow up with you shortly.",
    "cited_faq_ids": [],
    "created_at": "2026-12-10T00:26:40.035576+00:00"
  },
  "handoff": {
    "id": 1,
    "conversation_id": "conv-escalate-1",
    "event_id": "evt-s2-t2",
    "reason": "booking_request: The lead is requesting a booking, which requires checking live availability and securing a reservation that cannot be handled via automated FAQ.",
    "summary": "The lead asked about Saturday operating hours and then requested to book a ride for this coming Saturday.",
    "suggested_next_action": "Reach out to the lead to confirm live slot availability for this Saturday, collect booking details, and complete the reservation.",
    "conversation_history": [
      {
        "id": 3,
        "conversation_id": "conv-escalate-1",
        "event_id": "evt-s2-t1",
        "sender": "lead",
        "body": "Are you open on Saturdays?",
        "created_at": "2026-12-10T00:26:38.217328+00:00"
      },
      {
        "id": 4,
        "conversation_id": "conv-escalate-1",
        "event_id": "evt-s2-t1",
        "sender": "bot",
        "body": "Yes, we are open Monday through Saturday from 8:00 AM to 6:00 PM.",
        "created_at": "2026-12-10T00:26:38.995941+00:00"
      },
      {
        "id": 5,
        "conversation_id": "conv-escalate-1",
        "event_id": "evt-s2-t2",
        "sender": "lead",
        "body": "Great, can you book me for this Saturday?",
        "created_at": "2026-12-10T00:26:38.998590+00:00"
      }
    ],
    "status": "open",
    "created_at": "2026-12-10T00:26:40.035461+00:00"
  },
  "notes": "Escalated to sales for intent 'booking_request'."
}
```
### Turn 3: Follow-Up After Sales Owns Conversation (Auto-Reply Paused)
```json
{
  "event_id": "evt-s2-t3",
  "conversation_id": "conv-escalate-1",
  "duplicate": false,
  "outcome": "paused_sales_owned",
  "conversation_owner": "sales_owned",
  "intent": null,
  "confidence": null,
  "reply": null,
  "handoff": null,
  "notes": "Automated replies are paused because sales owns this conversation. Lead message has been logged to conversation history."
}
```

## Scenario 3 — Duplicate Event Replay (Idempotency)
```json
{
  "channel_counts_before": {
    "outgoing_replies": 3,
    "sales_handoffs": 1
  },
  "replayed_faq_event": {
    "event_id": "evt-s1-hours",
    "conversation_id": "conv-routine-1",
    "duplicate": true,
    "outcome": "auto_replied",
    "conversation_owner": "automated",
    "intent": "routine_faq",
    "confidence": 1.0,
    "reply": {
      "id": 1,
      "conversation_id": "conv-routine-1",
      "event_id": "evt-s1-hours",
      "reply_type": "faq_auto_reply",
      "body": "We are open Monday through Saturday from 8:00 AM to 6:00 PM (and Sunday from 9:00 AM to 4:00 PM, closed on major public holidays).",
      "cited_faq_ids": [
        "faq_hours"
      ],
      "created_at": "2026-12-10T00:26:38.214053+00:00"
    },
    "handoff": null,
    "notes": "Auto-replied grounded in FAQ entries: faq_hours."
  },
  "replayed_handoff_event": {
    "event_id": "evt-s2-t2",
    "conversation_id": "conv-escalate-1",
    "duplicate": true,
    "outcome": "handed_off_to_sales",
    "conversation_owner": "sales_owned",
    "intent": "booking_request",
    "confidence": 1.0,
    "reply": {
      "id": 3,
      "conversation_id": "conv-escalate-1",
      "event_id": "evt-s2-t2",
      "reply_type": "handoff_acknowledgment",
      "body": "Thanks for reaching out! I've passed your message along to our sales team, and a team member will follow up with you shortly.",
      "cited_faq_ids": [],
      "created_at": "2026-12-10T00:26:40.035576+00:00"
    },
    "handoff": {
      "id": 1,
      "conversation_id": "conv-escalate-1",
      "event_id": "evt-s2-t2",
      "reason": "booking_request: The lead is requesting a booking, which requires checking live availability and securing a reservation that cannot be handled via automated FAQ.",
      "summary": "The lead asked about Saturday operating hours and then requested to book a ride for this coming Saturday.",
      "suggested_next_action": "Reach out to the lead to confirm live slot availability for this Saturday, collect booking details, and complete the reservation.",
      "conversation_history": [
        {
          "id": 3,
          "conversation_id": "conv-escalate-1",
          "event_id": "evt-s2-t1",
          "sender": "lead",
          "body": "Are you open on Saturdays?",
          "created_at": "2026-12-10T00:26:38.217328+00:00"
        },
        {
          "id": 4,
          "conversation_id": "conv-escalate-1",
          "event_id": "evt-s2-t1",
          "sender": "bot",
          "body": "Yes, we are open Monday through Saturday from 8:00 AM to 6:00 PM.",
          "created_at": "2026-12-10T00:26:38.995941+00:00"
        },
        {
          "id": 5,
          "conversation_id": "conv-escalate-1",
          "event_id": "evt-s2-t2",
          "sender": "lead",
          "body": "Great, can you book me for this Saturday?",
          "created_at": "2026-12-10T00:26:38.998590+00:00"
        }
      ],
      "status": "open",
      "created_at": "2026-12-10T00:26:40.035461+00:00"
    },
    "notes": "Escalated to sales for intent 'booking_request'."
  },
  "channel_counts_after": {
    "outgoing_replies": 3,
    "sales_handoffs": 1
  }
}
```

## Scenario 4 — AI Service Failure (Fail-Safe Routing to Sales)
```json
{
  "event_id": "evt-s4-fail",
  "conversation_id": "conv-failure-1",
  "duplicate": false,
  "outcome": "handed_off_to_sales",
  "conversation_owner": "sales_owned",
  "intent": "ai_failure",
  "confidence": null,
  "reply": {
    "id": 4,
    "conversation_id": "conv-failure-1",
    "event_id": "evt-s4-fail",
    "reply_type": "handoff_acknowledgment",
    "body": "Thanks for your message! I'm connecting you directly with our sales team so a team member can help you shortly.",
    "cited_faq_ids": [],
    "created_at": "2026-12-10T00:26:40.052092+00:00"
  },
  "handoff": {
    "id": 2,
    "conversation_id": "conv-failure-1",
    "event_id": "evt-s4-fail",
    "reason": "ai_failure",
    "summary": "Automated assistant unavailable. Jordan Lee asked: \"How much is a full-day e-bike rental?\"",
    "suggested_next_action": "Review the conversation history manually and respond to the lead promptly (automated assistant was unavailable).",
    "conversation_history": [
      {
        "id": 8,
        "conversation_id": "conv-failure-1",
        "event_id": "evt-s4-fail",
        "sender": "lead",
        "body": "How much is a full-day e-bike rental?",
        "created_at": "2026-12-10T00:26:40.052004+00:00"
      }
    ],
    "status": "open",
    "created_at": "2026-12-10T00:26:40.052051+00:00"
  },
  "notes": "Fail-safe escalation triggered due to AI error (AIServiceError)."
}
```

## Additional Brief Examples (Custom Quote & Unresolved Postcode)
### Group of 20 Discount Request
```json
{
  "event_id": "evt-s5-group",
  "conversation_id": "conv-quote-1",
  "duplicate": false,
  "outcome": "handed_off_to_sales",
  "conversation_owner": "sales_owned",
  "intent": "custom_quote",
  "confidence": 1.0,
  "reply": {
    "id": 5,
    "conversation_id": "conv-quote-1",
    "event_id": "evt-s5-group",
    "reply_type": "handoff_acknowledgment",
    "body": "Thanks for reaching out! I've passed your message along to our sales team, and a team member will follow up with you shortly.",
    "cited_faq_ids": [],
    "created_at": "2026-12-10T00:26:41.049837+00:00"
  },
  "handoff": {
    "id": 3,
    "conversation_id": "conv-quote-1",
    "event_id": "evt-s5-group",
    "reason": "custom_quote: Group discounts, bulk pricing, and custom quotes are not covered by the FAQ and require sales intervention.",
    "summary": "The lead is asking about group discounts for a party of 20 people.",
    "suggested_next_action": "Contact the lead to discuss custom pricing options and package availability for their group of 20.",
    "conversation_history": [
      {
        "id": 10,
        "conversation_id": "conv-quote-1",
        "event_id": "evt-s5-group",
        "sender": "lead",
        "body": "Can you give me a discount for a group of 20?",
        "created_at": "2026-12-10T00:26:40.054004+00:00"
      }
    ],
    "status": "open",
    "created_at": "2026-12-10T00:26:41.049759+00:00"
  },
  "notes": "Escalated to sales for intent 'custom_quote'."
}
```
### Postcode Coverage Check
```json
{
  "event_id": "evt-s6-postcode",
  "conversation_id": "conv-postcode-1",
  "duplicate": false,
  "outcome": "handed_off_to_sales",
  "conversation_owner": "sales_owned",
  "intent": "unresolved_question",
  "confidence": 1.0,
  "reply": {
    "id": 6,
    "conversation_id": "conv-postcode-1",
    "event_id": "evt-s6-postcode",
    "reply_type": "handoff_acknowledgment",
    "body": "Thanks for reaching out! I've passed your message along to our sales team, and a team member will follow up with you shortly.",
    "cited_faq_ids": [],
    "created_at": "2026-12-10T00:26:41.798211+00:00"
  },
  "handoff": {
    "id": 4,
    "conversation_id": "conv-postcode-1",
    "event_id": "evt-s6-postcode",
    "reason": "unresolved_question: Specific postcode eligibility cannot be auto-answered from the FAQ and must be checked by the sales team.",
    "summary": "The lead is asking whether their specific postcode 94107 is covered for e-bike delivery.",
    "suggested_next_action": "Check if postcode 94107 falls within the Central Metro or Waterfront districts and follow up with the lead regarding delivery availability.",
    "conversation_history": [
      {
        "id": 12,
        "conversation_id": "conv-postcode-1",
        "event_id": "evt-s6-postcode",
        "sender": "lead",
        "body": "Does your service cover my postcode 94107?",
        "created_at": "2026-12-10T00:26:41.052189+00:00"
      }
    ],
    "status": "open",
    "created_at": "2026-12-10T00:26:41.798149+00:00"
  },
  "notes": "Escalated to sales for intent 'unresolved_question'."
}
```
