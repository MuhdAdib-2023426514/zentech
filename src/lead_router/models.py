"""Pydantic v2 domain, API, and structured LLM output models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

IntentType = Literal[
    "routine_faq",
    "booking_request",
    "custom_quote",
    "human_requested",
    "unresolved_question",
]
ConversationOwner = Literal["automated", "sales_owned"]
MessageSender = Literal["lead", "bot", "sales"]
ReplyType = Literal["faq_auto_reply", "handoff_acknowledgment"]
EventOutcome = Literal["auto_replied", "handed_off_to_sales", "paused_sales_owned"]
HandoffStatus = Literal["open", "resolved"]


class FAQEntry(BaseModel):
    """Single approved FAQ entry."""

    id: str
    topic: str
    question: str
    answer: str


class FAQDocument(BaseModel):
    """Full approved FAQ knowledge base for the business."""

    business_name: str
    business_summary: str
    entries: list[FAQEntry]
    not_covered_escalate_to_sales: list[str] = Field(default_factory=list)


class IncomingMessageEvent(BaseModel):
    """Webhook payload representing an incoming paid-ad lead message."""

    event_id: str = Field(..., min_length=1, max_length=128)
    conversation_id: str = Field(..., min_length=1, max_length=128)
    lead_name: str = Field(default="Ad Lead", min_length=1, max_length=128)
    channel: str = Field(default="paid_ad_chat", min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=4000)
    timestamp: datetime | None = None


class AIAnalysisResult(BaseModel):
    """Strict structured output returned by the LLM."""

    intent: IntentType
    confidence: float = Field(..., ge=0.0, le=1.0)
    can_answer_from_faq: bool
    cited_faq_ids: list[str] = Field(default_factory=list)
    reply_text: str = Field(default="")
    handoff_summary: str = Field(default="")
    handoff_reason: str = Field(default="")
    suggested_next_action: str = Field(default="")


class MessageRecord(BaseModel):
    """Single persisted message in a conversation transcript."""

    id: int
    conversation_id: str
    event_id: str | None = None
    sender: MessageSender
    body: str
    created_at: str


class OutgoingReplyRecord(BaseModel):
    """Simulated outbound message recorded by the messaging channel."""

    id: int
    conversation_id: str
    event_id: str
    reply_type: ReplyType
    body: str
    cited_faq_ids: list[str] = Field(default_factory=list)
    created_at: str


class SalesHandoffRecord(BaseModel):
    """Structured sales handoff ticket recorded when escalating a lead."""

    id: int
    conversation_id: str
    event_id: str
    reason: str
    summary: str
    suggested_next_action: str
    conversation_history: list[MessageRecord]
    status: HandoffStatus = "open"
    created_at: str


class ConversationSummary(BaseModel):
    """High-level conversation metadata including ownership status."""

    conversation_id: str
    lead_name: str
    channel: str
    owner: ConversationOwner
    message_count: int = 0
    created_at: str
    updated_at: str


class ConversationDetail(BaseModel):
    """Full conversation snapshot for inspection and live demos."""

    conversation: ConversationSummary
    messages: list[MessageRecord]
    outgoing_replies: list[OutgoingReplyRecord]
    sales_handoffs: list[SalesHandoffRecord]


class WebhookProcessResponse(BaseModel):
    """Deterministic result returned by the message ingestion webhook."""

    event_id: str
    conversation_id: str
    duplicate: bool = False
    outcome: EventOutcome
    conversation_owner: ConversationOwner
    intent: str | None = None
    confidence: float | None = None
    reply: OutgoingReplyRecord | None = None
    handoff: SalesHandoffRecord | None = None
    notes: str = ""
