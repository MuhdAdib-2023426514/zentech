"""FastAPI application exposing the lead webhook, simulated channel API, and demo UI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from lead_router.ai_client import AIClient, GeminiAIClient
from lead_router.config import Settings
from lead_router.db import Database
from lead_router.faq import FAQStore
from lead_router.models import (
    ConversationDetail,
    ConversationSummary,
    FAQDocument,
    IncomingMessageEvent,
    OutgoingReplyRecord,
    SalesHandoffRecord,
    WebhookProcessResponse,
)
from lead_router.workflow import LeadRouterWorkflow

STATIC_DIR = Path(__file__).parent / "static"


class FailureToggleRequest(BaseModel):
    """Toggle simulated AI failure mode for testing and live demos."""

    enabled: bool


def create_app(
    *,
    settings: Settings | None = None,
    ai_client: AIClient | None = None,
    db: Database | None = None,
    faq: FAQStore | None = None,
) -> FastAPI:
    """Build and wire the FastAPI app with optional dependency overrides for tests."""
    cfg = settings or Settings()
    faq_store = faq or FAQStore.from_file(cfg.faq_path)
    database = db or Database(cfg.database_path)
    client = ai_client or GeminiAIClient(
        api_key=cfg.gemini_api_key,
        model=cfg.gemini_model,
        timeout_seconds=cfg.ai_timeout_seconds,
    )
    workflow = LeadRouterWorkflow(
        db=database,
        faq=faq_store,
        ai_client=client,
        confidence_threshold=cfg.confidence_threshold,
        simulate_ai_failure=cfg.simulate_ai_failure,
    )

    app = FastAPI(
        title="CityRide Ad Lead Replies & Sales Handoffs",
        version=cfg.app_version,
        description=(
            "Automated routine FAQ replies and structured sales handoffs with deterministic "
            "ownership locks, idempotency, and fail-safe AI error handling."
        ),
    )

    # Expose handles on app.state for programmatic inspection in tests/scripts.
    app.state.settings = cfg
    app.state.db = database
    app.state.faq = faq_store
    app.state.workflow = workflow

    @app.get("/", include_in_schema=False)
    def root() -> Any:
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return JSONResponse(
            {
                "service": "CityRide Ad Lead Replies & Sales Handoffs",
                "docs": "/docs",
                "health": "/health",
            }
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": cfg.app_version,
            "business": faq_store.document.business_name,
            "model": cfg.gemini_model,
            "faq_entries": len(faq_store.document.entries),
            "simulate_ai_failure": workflow.simulate_ai_failure,
        }

    @app.get("/api/faq", response_model=FAQDocument)
    def get_faq() -> FAQDocument:
        return faq_store.document

    @app.post("/webhook/messages", response_model=WebhookProcessResponse)
    def ingest_message(
        event: IncomingMessageEvent,
        x_simulate_ai_failure: bool | None = Header(default=None, alias="X-Simulate-AI-Failure"),
    ) -> WebhookProcessResponse:
        return workflow.process_event(event, force_ai_failure=x_simulate_ai_failure)

    @app.get("/api/conversations", response_model=list[ConversationSummary])
    def list_conversations() -> list[ConversationSummary]:
        return database.list_conversations()

    @app.get("/api/conversations/{conversation_id}", response_model=ConversationDetail)
    def get_conversation(conversation_id: str) -> ConversationDetail:
        detail = database.get_conversation_detail(conversation_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return detail

    @app.post("/api/conversations/{conversation_id}/reopen", response_model=ConversationSummary)
    def reopen_conversation(conversation_id: str) -> ConversationSummary:
        updated = database.reopen_conversation(conversation_id)
        if updated is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return updated

    @app.get("/api/channel/replies", response_model=list[OutgoingReplyRecord])
    def list_outgoing_replies(
        conversation_id: str | None = None,
    ) -> list[OutgoingReplyRecord]:
        return database.get_outgoing_replies(conversation_id=conversation_id)

    @app.get("/api/channel/handoffs", response_model=list[SalesHandoffRecord])
    def list_sales_handoffs(
        conversation_id: str | None = None,
    ) -> list[SalesHandoffRecord]:
        return database.get_sales_handoffs(conversation_id=conversation_id)

    @app.post("/api/admin/simulate-failure")
    def toggle_simulate_failure(payload: FailureToggleRequest) -> dict[str, bool]:
        workflow.simulate_ai_failure = payload.enabled
        return {"simulate_ai_failure": workflow.simulate_ai_failure}

    @app.post("/api/admin/reset")
    def reset_channel_state() -> dict[str, str]:
        database.reset_all()
        workflow.simulate_ai_failure = False
        return {"status": "reset"}

    return app


app = create_app()
