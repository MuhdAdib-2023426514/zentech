"""AI client abstraction and Google Gemini implementation with structured outputs."""

from __future__ import annotations

from typing import Protocol

from google import genai
from google.genai import types

from lead_router.faq import FAQStore
from lead_router.models import AIAnalysisResult, MessageRecord


class AIServiceError(RuntimeError):
    """Raised when the upstream AI provider fails, times out, or returns invalid output."""


class AIClient(Protocol):
    """Protocol implemented by real and mocked AI clients."""

    def analyze_message(
        self,
        faq: FAQStore,
        history: list[MessageRecord],
        latest_message: str,
    ) -> AIAnalysisResult:
        """Classify a lead message and draft either a grounded FAQ reply or sales handoff."""
        ...


SYSTEM_PROMPT_TEMPLATE = """\
You are an automated paid-ad lead triage assistant for {business_name}.

Your job is to inspect the conversation history and the latest lead message, then return a
strict JSON object matching the schema.

STRICT RULES:
1. Only classify as intent="routine_faq" AND set can_answer_from_faq=true if the ENTIRE
   latest lead message can be answered accurately and completely using ONLY the APPROVED FAQ
   ENTRIES below.
2. NEVER guess, extrapolate, or fabricate facts (no inventing opening hours, prices,
   postcode eligibility, group discounts, live availability, or booking confirmations).
3. Mixed-intent rule: if the lead asks a routine FAQ question AND ALSO asks to book,
   requests a custom quote/discount, asks for a human, or asks something not covered by the
   FAQ, DO NOT auto-reply. Classify under the escalation intent and set can_answer_from_faq=false.
4. Escalation intents (always set can_answer_from_faq=false):
   - "booking_request": wants to book, reserve, check slot availability, or schedule a ride/tour.
   - "custom_quote": asks for group discounts, bulk pricing, corporate packages, or custom quotes.
   - "human_requested": asks to talk to a person, sales rep, agent, manager, or requests a call.
   - "unresolved_question": asks something not explicitly answered in the approved FAQ
     (including checking whether a specific postcode/address is covered for delivery).
5. When intent="routine_faq" and can_answer_from_faq=true:
   - Populate cited_faq_ids with the exact bracketed IDs (e.g. ["faq_hours"]) from the FAQ.
   - Write a helpful, concise reply_text grounded strictly in those FAQ entries.
   - Leave handoff_summary, handoff_reason, and suggested_next_action as empty strings.
6. When can_answer_from_faq=false (escalation to sales):
   - Leave reply_text as an empty string and cited_faq_ids as [].
   - Write a clear handoff_summary (1-2 concise sentences capturing earlier conversation context
     and the lead's current request).
   - Write a concise handoff_reason explaining why sales needs to take over.
   - Write a concrete suggested_next_action telling the sales rep exactly what to do next.

{faq_context}
"""


def _format_history(history: list[MessageRecord]) -> str:
    if not history:
        return "(no prior messages)"
    lines = []
    for msg in history:
        speaker = msg.sender.upper()
        lines.append(f"{speaker}: {msg.body}")
    return "\n".join(lines)


class GeminiAIClient:
    """Real Google Gemini client using the official google-genai SDK."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        timeout_seconds: float = 20.0,
    ) -> None:
        self._api_key = api_key.strip()
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if not self._api_key:
            raise AIServiceError("GEMINI_API_KEY is not configured")
        if self._client is None:
            timeout_ms = max(1000, int(self._timeout_seconds * 1000))
            self._client = genai.Client(
                api_key=self._api_key,
                http_options=types.HttpOptions(timeout=timeout_ms),
            )
        return self._client

    def analyze_message(
        self,
        faq: FAQStore,
        history: list[MessageRecord],
        latest_message: str,
    ) -> AIAnalysisResult:
        system_instruction = SYSTEM_PROMPT_TEMPLATE.format(
            business_name=faq.document.business_name,
            faq_context=faq.format_for_prompt(),
        )
        user_prompt = (
            "CONVERSATION HISTORY (oldest to newest, including the latest lead message):\n"
            f"{_format_history(history)}\n\n"
            f"LATEST LEAD MESSAGE TO PROCESS:\n{latest_message}"
        )

        try:
            client = self._get_client()
            response = client.models.generate_content(
                model=self._model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=AIAnalysisResult,
                ),
            )
        except AIServiceError:
            raise
        except Exception as exc:
            raise AIServiceError(f"Gemini request failed: {type(exc).__name__}") from exc

        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, AIAnalysisResult):
            return parsed

        text = getattr(response, "text", None)
        if not text:
            raise AIServiceError("Gemini returned an empty response")
        try:
            return AIAnalysisResult.model_validate_json(text)
        except Exception as exc:
            raise AIServiceError(f"Invalid structured output from Gemini: {exc}") from exc


class FailingAIClient:
    """Deterministic failing client used in tests and AI-failure simulations."""

    def __init__(self, error_message: str = "Simulated AI service outage") -> None:
        self._error_message = error_message

    def analyze_message(
        self,
        faq: FAQStore,
        history: list[MessageRecord],
        latest_message: str,
    ) -> AIAnalysisResult:
        raise AIServiceError(self._error_message)
