"""SillyTavern adapter: chat JSONL + World Info JSON, read externally.

SillyTavern has no single memory DB; memory lives in chat logs
(data/<user>/chats/<char>/*.jsonl, one message per line: name, is_user,
mes, send_date) and World Info / lorebooks (entries: key, content,
comment, disable). Both are auditable memory surfaces: lore entries are
injected into context by keyword, chat summaries rot the same way.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Iterator

from memopsy.adapters.base import AdapterCapabilities
from memopsy.ir.model import MemoryKind, MemoryRecord, ScopeInfo


def _parse_dt(v) -> datetime | None:
    if not v:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%d %H:%M:%S", "%B %d, %Y %I:%M%p"):
        try:
            return datetime.strptime(str(v), fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


class SillyTavernAdapter:
    name = "sillytavern"
    capabilities = AdapterCapabilities(
        has_scope_metadata=True, supports_incremental_cursor=True,
    )

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def create_readonly_snapshot(self, tmpdir: Path) -> Path:
        return self.path

    def iter_records(self, snap: Path) -> Iterator[MemoryRecord]:
        if snap.is_dir():
            for f in sorted(snap.rglob("*.jsonl")):
                yield from self._chat(f)
            for f in sorted(snap.rglob("*.json")):
                yield from self._worldinfo(f)
        elif snap.suffix == ".jsonl":
            yield from self._chat(snap)
        else:
            yield from self._worldinfo(snap)

    def _chat(self, path: Path) -> Iterator[MemoryRecord]:
        char = path.parent.name
        for i, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            mes = (msg.get("mes") or "").strip()
            if not mes or "user_name" in msg and "mes" not in msg:
                continue
            yield MemoryRecord(
                uid=f"st:{path.stem}:{i}", native_id=f"{path.stem}:{i}",
                content=mes, kind=MemoryKind.EPISODIC,
                scope=ScopeInfo(persona_id=char, channel_type="dm",
                                speaker_id=msg.get("name")),
                created_at=_parse_dt(msg.get("send_date")),
                status="active",
                raw_extra={"is_user": bool(msg.get("is_user")),
                           "file": path.name},
            )

    def _worldinfo(self, path: Path) -> Iterator[MemoryRecord]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        entries = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(entries, dict):
            return
        for key, e in entries.items():
            if not isinstance(e, dict):
                continue
            content = (e.get("content") or "").strip()
            if not content:
                continue
            yield MemoryRecord(
                uid=f"st-lore:{path.stem}:{key}", native_id=str(key),
                content=content, kind=MemoryKind.LORE,
                scope=ScopeInfo(persona_id=path.stem),
                status="archived" if e.get("disable") else "active",
                raw_extra={"keys": e.get("key") or [],
                           "comment": e.get("comment") or "",
                           "constant": bool(e.get("constant"))},
            )
