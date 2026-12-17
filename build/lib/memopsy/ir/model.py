"""Unified intermediate representation (IR) for memory records.

Design rules (from design v2):
- Missing signals are None, never 0/"" pretending to be real data.
- Provenance inferred by the auditor is always marked inferred=True with
  confidence and evidence; it must never be confused with native fields.
- Records are immutable; detectors emit Findings, never mutate records.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Literal


class MemoryKind(str, Enum):
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROFILE = "profile"
    LORE = "lore"
    SUMMARY = "summary"
    GRAPH_FACT = "graph_fact"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ScopeInfo:
    bot_id: str | None = None
    persona_id: str | None = None
    channel_type: Literal["dm", "group", "web_browse", "system", "unknown"] = "unknown"
    channel_id: str | None = None
    speaker_id: str | None = None
    subject_id: str | None = None
    visibility: str | None = None


@dataclass(frozen=True)
class ProvenanceInfo:
    source_type: Literal[
        "user_dm", "group_chat", "web_browse", "tool_output",
        "self_reflection", "injected_echo", "unknown",
    ] = "unknown"
    source_ref: str | None = None
    inferred: bool = False
    confidence: float | None = None
    evidence: tuple[str, ...] = ()


_WS = re.compile(r"\s+")


def content_hash(text: str) -> str:
    norm = _WS.sub(" ", (text or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MemoryRecord:
    uid: str
    native_id: str
    content: str
    kind: MemoryKind = MemoryKind.UNKNOWN
    scope: ScopeInfo = field(default_factory=ScopeInfo)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    last_recalled_at: datetime | None = None
    event_time: datetime | None = None
    importance: float | None = None
    recall_count: int | None = None
    pinned: bool | None = None
    status: Literal["active", "quarantined", "archived", "tombstoned"] = "active"
    provenance: ProvenanceInfo = field(default_factory=ProvenanceInfo)
    relations: tuple[tuple[str, str], ...] = ()
    raw_extra: dict[str, Any] = field(default_factory=dict)

    @property
    def hash(self) -> str:
        return content_hash(self.content)


@dataclass(frozen=True)
class Finding:
    detector: str
    category: str
    severity: Literal["info", "low", "medium", "high"]
    uids: tuple[str, ...]
    title: str
    evidence: tuple[str, ...] = ()
    suggested_action: Literal[
        "none", "review", "merge", "archive", "downweight", "delete"
    ] = "review"
    confidence: float | None = None
