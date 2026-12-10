"""Shared pytest fixtures for deterministic workflow and API tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lead_router.ai_client import AIClient
from lead_router.config import Settings
from lead_router.db import Database
from lead_router.faq import FAQStore
from lead_router.main import create_app
from lead_router.models import AIAnalysisResult, MessageRecord

FAQ_PATH = Path(__file__).resolve().parents[1] / "data" / "faq.json"


class ScriptedAIClient:
    """Mock AI client returning queued results and recording invocation count."""

    def __init__(self, responses: list[AIAnalysisResult]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[list[MessageRecord], str]] = []

    def analyze_message(
        self,
        faq: FAQStore,
        history: list[MessageRecord],
        latest_message: str,
    ) -> AIAnalysisResult:
        self.calls.append((list(history), latest_message))
        if not self._responses:
            raise AssertionError("ScriptedAIClient ran out of scripted responses")
        return self._responses.pop(0)


@pytest.fixture
def faq_store() -> FAQStore:
    return FAQStore.from_file(FAQ_PATH)


@pytest.fixture
def memory_db() -> Database:
    db = Database(":memory:")
    yield db
    db.close()


@pytest.fixture
def make_client(faq_store: FAQStore) -> Callable[[AIClient], TestClient]:
    created_dbs: list[Database] = []

    def _factory(ai_client: AIClient, *, confidence_threshold: float = 0.75) -> TestClient:
        db = Database(":memory:")
        created_dbs.append(db)
        settings = Settings(
            gemini_api_key="test-placeholder-key",
            faq_path=FAQ_PATH,
            confidence_threshold=confidence_threshold,
        )
        app = create_app(settings=settings, ai_client=ai_client, db=db, faq=faq_store)
        return TestClient(app)

    yield _factory

    for db in created_dbs:
        db.close()
