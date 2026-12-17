"""mem0 adapter: reads mem0's local history.db (SQLite) or a get_all
JSON export, externally, without importing mem0 (Apache-2.0 either way,
but zero-dependency is the point).

history.db schema (mem0 OSS): table `history` with columns
id, memory_id, old_memory, new_memory, event (ADD/UPDATE/DELETE/NONE),
created_at, updated_at, is_deleted, actor_id, role.
Latest non-deleted new_memory per memory_id = current memory.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterator

from memopsy.adapters.base import AdapterCapabilities
from memopsy.ir.model import MemoryKind, MemoryRecord, ScopeInfo


def _parse_dt(v) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


class Mem0Adapter:
    name = "mem0"
    capabilities = AdapterCapabilities(
        has_scope_metadata=True, supports_incremental_cursor=True,
    )

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def create_readonly_snapshot(self, tmpdir: Path) -> Path:
        return self.path

    def iter_records(self, snap: Path) -> Iterator[MemoryRecord]:
        if snap.suffix.lower() == ".json":
            yield from self._from_json(snap)
        else:
            yield from self._from_history_db(snap)

    def _from_history_db(self, path: Path) -> Iterator[MemoryRecord]:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(
                "SELECT * FROM history ORDER BY created_at").fetchall()
        finally:
            con.close()
        latest: dict[str, sqlite3.Row] = {}
        for r in rows:
            latest[r["memory_id"]] = r
        for mid, r in latest.items():
            if (r["event"] or "").upper() == "DELETE" or r["is_deleted"]:
                continue
            content = r["new_memory"] or r["old_memory"] or ""
            if not content.strip():
                continue
            yield MemoryRecord(
                uid=f"mem0:{mid}", native_id=str(mid), content=content,
                kind=MemoryKind.SEMANTIC,
                scope=ScopeInfo(speaker_id=r["actor_id"]),
                created_at=_parse_dt(r["created_at"]),
                updated_at=_parse_dt(r["updated_at"]),
                status="active",
                raw_extra={"event": r["event"], "role": r["role"]},
            )

    def _from_json(self, path: Path) -> Iterator[MemoryRecord]:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data.get("results", data) if isinstance(data, dict) else data
        for it in items:
            content = it.get("memory") or it.get("data") or ""
            if not str(content).strip():
                continue
            yield MemoryRecord(
                uid=f"mem0:{it.get('id')}", native_id=str(it.get("id")),
                content=str(content), kind=MemoryKind.SEMANTIC,
                scope=ScopeInfo(speaker_id=it.get("user_id")),
                created_at=_parse_dt(it.get("created_at")),
                updated_at=_parse_dt(it.get("updated_at")),
                status="active",
                raw_extra={"metadata": it.get("metadata") or {}},
            )
