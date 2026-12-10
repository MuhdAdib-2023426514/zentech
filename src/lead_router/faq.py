"""Approved FAQ loader and grounding helper."""

from __future__ import annotations

import json
from pathlib import Path

from lead_router.models import FAQDocument


class FAQStore:
    """Single source of truth for approved FAQ answers and valid citation IDs."""

    def __init__(self, document: FAQDocument) -> None:
        self.document = document
        self.valid_ids: frozenset[str] = frozenset(entry.id for entry in document.entries)

    @classmethod
    def from_file(cls, path: Path) -> FAQStore:
        raw = json.loads(path.read_text(encoding="utf-8"))
        document = FAQDocument.model_validate(raw)
        return cls(document)

    def format_for_prompt(self) -> str:
        """Render the approved FAQ and explicit escalation boundaries for the LLM prompt."""
        lines = [
            f"Business: {self.document.business_name}",
            f"Summary: {self.document.business_summary}",
            "",
            "APPROVED FAQ ENTRIES (ONLY use facts from these entries for auto-replies):",
        ]
        for entry in self.document.entries:
            lines.append(f"- [{entry.id}] ({entry.topic}) Q: {entry.question} | A: {entry.answer}")

        if self.document.not_covered_escalate_to_sales:
            lines.append("")
            lines.append("TOPICS NOT COVERED (ALWAYS ESCALATE TO SALES):")
            for item in self.document.not_covered_escalate_to_sales:
                lines.append(f"- {item}")

        return "\n".join(lines)
