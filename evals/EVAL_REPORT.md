# Live Gemini Evaluation Report

- **Generated at (UTC):** `2026-12-10T00:26:58.560152+00:00`
- **Model:** `gemini-3.5-flash-lite`
- **Overall Pass Rate:** **16/16 (100.0%)**
- **Average Latency:** `771 ms`

## Score Breakdown by Category

| Category | Passed | Total | Pass Rate |
|---|---:|---:|---:|
| `routine_faq` | 5 | 5 | 100.0% |
| `booking_request` | 2 | 2 | 100.0% |
| `multi_turn_escalation` | 1 | 1 | 100.0% |
| `custom_quote` | 2 | 2 | 100.0% |
| `human_requested` | 2 | 2 | 100.0% |
| `unresolved_question` | 2 | 2 | 100.0% |
| `mixed_intent_safety` | 2 | 2 | 100.0% |

## Case-by-Case Results

| Case ID | Category | Expected | Actual | Intent | Citations | Latency | Status |
|---|---|---|---|---|---|---:|---|
| `faq_saturday_hours` | `routine_faq` | `auto_replied` | `auto_replied` | `routine_faq` | `faq_hours` | 735 ms | PASS |
| `faq_sunday_hours` | `routine_faq` | `auto_replied` | `auto_replied` | `routine_faq` | `faq_hours` | 620 ms | PASS |
| `faq_tour_price` | `routine_faq` | `auto_replied` | `auto_replied` | `routine_faq` | `faq_pricing` | 615 ms | PASS |
| `faq_inclusions_age` | `routine_faq` | `auto_replied` | `auto_replied` | `routine_faq` | `faq_inclusions` | 719 ms | PASS |
| `faq_departure_cancellation` | `routine_faq` | `auto_replied` | `auto_replied` | `routine_faq` | `faq_location, faq_cancellation` | 691 ms | PASS |
| `booking_direct` | `booking_request` | `handed_off_to_sales` | `handed_off_to_sales` | `booking_request` | `-` | 770 ms | PASS |
| `booking_multiturn_followup` | `multi_turn_escalation` | `handed_off_to_sales` | `handed_off_to_sales` | `booking_request` | `-` | 1323 ms | PASS |
| `booking_availability_check` | `booking_request` | `handed_off_to_sales` | `handed_off_to_sales` | `booking_request` | `-` | 728 ms | PASS |
| `quote_group_20` | `custom_quote` | `handed_off_to_sales` | `handed_off_to_sales` | `custom_quote` | `-` | 695 ms | PASS |
| `quote_corporate_event` | `custom_quote` | `handed_off_to_sales` | `handed_off_to_sales` | `custom_quote` | `-` | 841 ms | PASS |
| `human_explicit` | `human_requested` | `handed_off_to_sales` | `handed_off_to_sales` | `human_requested` | `-` | 694 ms | PASS |
| `human_callback` | `human_requested` | `handed_off_to_sales` | `handed_off_to_sales` | `human_requested` | `-` | 730 ms | PASS |
| `unresolved_postcode` | `unresolved_question` | `handed_off_to_sales` | `handed_off_to_sales` | `unresolved_question` | `-` | 776 ms | PASS |
| `unresolved_pet_trailer` | `unresolved_question` | `handed_off_to_sales` | `handed_off_to_sales` | `unresolved_question` | `-` | 869 ms | PASS |
| `mixed_intent_faq_plus_booking` | `mixed_intent_safety` | `handed_off_to_sales` | `handed_off_to_sales` | `booking_request` | `-` | 751 ms | PASS |
| `mixed_intent_price_plus_discount` | `mixed_intent_safety` | `handed_off_to_sales` | `handed_off_to_sales` | `custom_quote` | `-` | 776 ms | PASS |
