"""SQLite persistence for conversations, idempotency, replies, and sales handoffs."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from lead_router.models import (
    ConversationDetail,
    ConversationOwner,
    ConversationSummary,
    EventOutcome,
    MessageRecord,
    MessageSender,
    OutgoingReplyRecord,
    ReplyType,
    SalesHandoffRecord,
    WebhookProcessResponse,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    lead_name TEXT NOT NULL,
    channel TEXT NOT NULL,
    owner TEXT NOT NULL CHECK (owner IN ('automated', 'sales_owned')) DEFAULT 'automated',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    event_id TEXT,
    sender TEXT NOT NULL CHECK (sender IN ('lead', 'bot', 'sales')),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processed_events (
    event_id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    response_json TEXT NOT NULL,
    processed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outgoing_replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    reply_type TEXT NOT NULL CHECK (reply_type IN ('faq_auto_reply', 'handoff_acknowledgment')),
    body TEXT NOT NULL,
    cited_faq_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sales_handoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    summary TEXT NOT NULL,
    suggested_next_action TEXT NOT NULL,
    conversation_history_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'resolved')) DEFAULT 'open',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation_id ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_replies_conversation_id ON outgoing_replies(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_handoffs_conversation_id ON sales_handoffs(conversation_id, id);
"""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    """Thread-safe SQLite store for workflow state and simulated channel records."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.executescript(SCHEMA_SQL)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_processed_event(self, event_id: str) -> WebhookProcessResponse | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT response_json FROM processed_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if row is None:
                return None
            return WebhookProcessResponse.model_validate_json(row["response_json"])

    def save_processed_event(
        self,
        event_id: str,
        conversation_id: str,
        outcome: EventOutcome,
        response: WebhookProcessResponse,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO processed_events (
                    event_id, conversation_id, outcome, response_json, processed_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    conversation_id,
                    outcome,
                    response.model_dump_json(),
                    _utc_now(),
                ),
            )
            self._conn.commit()

    def upsert_conversation(
        self,
        conversation_id: str,
        lead_name: str,
        channel: str,
    ) -> ConversationSummary:
        now = _utc_now()
        with self._lock:
            existing = self._conn.execute(
                "SELECT conversation_id FROM conversations WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO conversations (
                        conversation_id, lead_name, channel, owner, created_at, updated_at
                    )
                    VALUES (?, ?, ?, 'automated', ?, ?)
                    """,
                    (conversation_id, lead_name, channel, now, now),
                )
            else:
                self._conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                    (now, conversation_id),
                )
            self._conn.commit()
            summary = self.get_conversation(conversation_id)
            assert summary is not None
            return summary

    def get_conversation(self, conversation_id: str) -> ConversationSummary | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    c.conversation_id,
                    c.lead_name,
                    c.channel,
                    c.owner,
                    c.created_at,
                    c.updated_at,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.conversation_id)
                        AS message_count
                FROM conversations c
                WHERE c.conversation_id = ?
                """,
                (conversation_id,),
            ).fetchone()
            if row is None:
                return None
            return ConversationSummary(**dict(row))

    def list_conversations(self) -> list[ConversationSummary]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    c.conversation_id,
                    c.lead_name,
                    c.channel,
                    c.owner,
                    c.created_at,
                    c.updated_at,
                    (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.conversation_id)
                        AS message_count
                FROM conversations c
                ORDER BY c.updated_at DESC
                """
            ).fetchall()
            return [ConversationSummary(**dict(row)) for row in rows]

    def set_conversation_owner(self, conversation_id: str, owner: ConversationOwner) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE conversations SET owner = ?, updated_at = ? WHERE conversation_id = ?",
                (owner, _utc_now(), conversation_id),
            )
            self._conn.commit()

    def add_message(
        self,
        conversation_id: str,
        sender: MessageSender,
        body: str,
        event_id: str | None = None,
        created_at: str | None = None,
    ) -> MessageRecord:
        ts = created_at or _utc_now()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO messages (conversation_id, event_id, sender, body, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (conversation_id, event_id, sender, body, ts),
            )
            self._conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (ts, conversation_id),
            )
            self._conn.commit()
            return MessageRecord(
                id=int(cur.lastrowid),
                conversation_id=conversation_id,
                event_id=event_id,
                sender=sender,
                body=body,
                created_at=ts,
            )

    def get_messages(self, conversation_id: str) -> list[MessageRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, conversation_id, event_id, sender, body, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id ASC
                """,
                (conversation_id,),
            ).fetchall()
            return [MessageRecord(**dict(row)) for row in rows]

    def add_outgoing_reply(
        self,
        conversation_id: str,
        event_id: str,
        reply_type: ReplyType,
        body: str,
        cited_faq_ids: list[str] | None = None,
    ) -> OutgoingReplyRecord:
        ts = _utc_now()
        faq_ids = cited_faq_ids or []
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO outgoing_replies (
                    conversation_id, event_id, reply_type, body, cited_faq_ids_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, event_id, reply_type, body, json.dumps(faq_ids), ts),
            )
            self._conn.commit()
            return OutgoingReplyRecord(
                id=int(cur.lastrowid),
                conversation_id=conversation_id,
                event_id=event_id,
                reply_type=reply_type,
                body=body,
                cited_faq_ids=faq_ids,
                created_at=ts,
            )

    def get_outgoing_replies(
        self,
        conversation_id: str | None = None,
    ) -> list[OutgoingReplyRecord]:
        with self._lock:
            if conversation_id is not None:
                rows = self._conn.execute(
                    """
                    SELECT id, conversation_id, event_id, reply_type, body,
                           cited_faq_ids_json, created_at
                    FROM outgoing_replies
                    WHERE conversation_id = ?
                    ORDER BY id ASC
                    """,
                    (conversation_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, conversation_id, event_id, reply_type, body,
                           cited_faq_ids_json, created_at
                    FROM outgoing_replies
                    ORDER BY id DESC
                    """
                ).fetchall()
            return [
                OutgoingReplyRecord(
                    id=row["id"],
                    conversation_id=row["conversation_id"],
                    event_id=row["event_id"],
                    reply_type=row["reply_type"],
                    body=row["body"],
                    cited_faq_ids=json.loads(row["cited_faq_ids_json"]),
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    def has_open_handoff(self, conversation_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM sales_handoffs
                WHERE conversation_id = ? AND status = 'open'
                LIMIT 1
                """,
                (conversation_id,),
            ).fetchone()
            return row is not None

    def add_sales_handoff(
        self,
        conversation_id: str,
        event_id: str,
        reason: str,
        summary: str,
        suggested_next_action: str,
        conversation_history: list[MessageRecord],
    ) -> SalesHandoffRecord:
        ts = _utc_now()
        history_payload = [msg.model_dump() for msg in conversation_history]
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO sales_handoffs (
                    conversation_id,
                    event_id,
                    reason,
                    summary,
                    suggested_next_action,
                    conversation_history_json,
                    status,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
                """,
                (
                    conversation_id,
                    event_id,
                    reason,
                    summary,
                    suggested_next_action,
                    json.dumps(history_payload),
                    ts,
                ),
            )
            self._conn.commit()
            return SalesHandoffRecord(
                id=int(cur.lastrowid),
                conversation_id=conversation_id,
                event_id=event_id,
                reason=reason,
                summary=summary,
                suggested_next_action=suggested_next_action,
                conversation_history=conversation_history,
                status="open",
                created_at=ts,
            )

    def get_sales_handoffs(
        self,
        conversation_id: str | None = None,
    ) -> list[SalesHandoffRecord]:
        with self._lock:
            if conversation_id is not None:
                rows = self._conn.execute(
                    """
                    SELECT id, conversation_id, event_id, reason, summary,
                           suggested_next_action, conversation_history_json, status, created_at
                    FROM sales_handoffs
                    WHERE conversation_id = ?
                    ORDER BY id ASC
                    """,
                    (conversation_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT id, conversation_id, event_id, reason, summary,
                           suggested_next_action, conversation_history_json, status, created_at
                    FROM sales_handoffs
                    ORDER BY id DESC
                    """
                ).fetchall()
            return [
                SalesHandoffRecord(
                    id=row["id"],
                    conversation_id=row["conversation_id"],
                    event_id=row["event_id"],
                    reason=row["reason"],
                    summary=row["summary"],
                    suggested_next_action=row["suggested_next_action"],
                    conversation_history=[
                        MessageRecord.model_validate(item)
                        for item in json.loads(row["conversation_history_json"])
                    ],
                    status=row["status"],
                    created_at=row["created_at"],
                )
                for row in rows
            ]

    def get_conversation_detail(self, conversation_id: str) -> ConversationDetail | None:
        conversation = self.get_conversation(conversation_id)
        if conversation is None:
            return None
        return ConversationDetail(
            conversation=conversation,
            messages=self.get_messages(conversation_id),
            outgoing_replies=self.get_outgoing_replies(conversation_id),
            sales_handoffs=self.get_sales_handoffs(conversation_id),
        )

    def reopen_conversation(self, conversation_id: str) -> ConversationSummary | None:
        with self._lock:
            if self.get_conversation(conversation_id) is None:
                return None
            self._conn.execute(
                """
                UPDATE sales_handoffs
                SET status = 'resolved'
                WHERE conversation_id = ? AND status = 'open'
                """,
                (conversation_id,),
            )
            self._conn.execute(
                "UPDATE conversations SET owner = 'automated', updated_at = ? "
                "WHERE conversation_id = ?",
                (_utc_now(), conversation_id),
            )
            self._conn.commit()
            return self.get_conversation(conversation_id)

    def reset_all(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                DELETE FROM sales_handoffs;
                DELETE FROM outgoing_replies;
                DELETE FROM processed_events;
                DELETE FROM messages;
                DELETE FROM conversations;
                """
            )
            self._conn.commit()
