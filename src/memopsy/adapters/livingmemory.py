"""LivingMemory (AstrBot) read-only snapshot adapter.

Legal boundary: LivingMemory is AGPL-3.0. This adapter never imports its
code; it only parses its SQLite file format from the outside.
Schema observed on db_version=8 (plugin 2.7.0-beta.2):
  documents(id, doc_id, text, metadata JSON, created_at, updated_at)
  memory_atoms(id, parent_memory_id, atom_type, content, entities,
               importance, confidence, created_at, last_accessed_at,
               last_reinforced_at, event_time, ttl_days, expires_at, status)
  graph_entries / graph_nodes / graph_edges (profile+graph layer)
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterator

from memopsy.adapters.base import AdapterCapabilities, LockStatus
from memopsy.ir.model import MemoryKind, MemoryRecord, ScopeInfo


def _dt(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:26], fmt)
        except ValueError:
            continue
    return None


_ATOM_KIND = {
    "episodic": MemoryKind.EPISODIC,
    "factual": MemoryKind.SEMANTIC,
    "preference": MemoryKind.SEMANTIC,
    "planned": MemoryKind.EPISODIC,
}


class LivingMemoryAdapter:
    adapter_id = "livingmemory"

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.schema_version = "unknown"

    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            has_native_embeddings=True,   # FAISS sidecar; not read in v0.1
            has_recall_count=True,
            has_last_recalled_at=True,
            has_importance=True,
            has_native_provenance=False,
            has_scope_metadata=True,
            has_graph_or_profile=True,
            write_level=0,
        )

    def probe_lock(self) -> LockStatus:
        wal = self.db_path.with_suffix(self.db_path.suffix + "-wal")
        return LockStatus(
            host_running=wal.exists(),
            db_locked_or_wal_active=wal.exists(),
            detail="WAL present; snapshot via sqlite backup API" if wal.exists() else "",
        )

    def create_readonly_snapshot(self, work_dir: Path) -> Path:
        work_dir.mkdir(parents=True, exist_ok=True)
        snap = work_dir / "livingmemory-snapshot.db"
        src = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(snap)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        return snap

    def iter_records(self, snapshot_path: Path) -> Iterator[MemoryRecord]:
        db = sqlite3.connect(f"file:{snapshot_path}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            try:
                row = db.execute("select version from db_version").fetchone()
                if row:
                    self.schema_version = str(row[0])
            except sqlite3.Error:
                pass
            yield from self._documents(db)
            yield from self._atoms(db)
        finally:
            db.close()

    def _documents(self, db) -> Iterator[MemoryRecord]:
        for row in db.execute(
            "select id, doc_id, text, metadata, created_at, updated_at from documents"
        ):
            try:
                meta = json.loads(row["metadata"] or "{}")
            except (ValueError, TypeError):
                meta = {}
            status = str(meta.get("status") or "active").lower()
            yield MemoryRecord(
                uid=f"livingmemory:documents:{row['doc_id']}",
                native_id=str(row["doc_id"]),
                content=row["text"] or "",
                kind=MemoryKind.SUMMARY,
                scope=ScopeInfo(
                    persona_id=meta.get("persona_id"),
                    channel_id=meta.get("session_id"),
                ),
                created_at=_dt(meta.get("create_time")) or _dt(row["created_at"]),
                updated_at=_dt(row["updated_at"]),
                last_recalled_at=_dt(meta.get("last_access_time")),
                importance=_f(meta.get("importance")),
                recall_count=_i(meta.get("access_count")),
                status="archived" if status not in ("active", "") else "active",
                raw_extra={
                    "topics": meta.get("topics"),
                    "key_facts": meta.get("key_facts"),
                    "canonical_summary": meta.get("canonical_summary"),
                    "archived_at": meta.get("archived_at"),
                    "consolidated_from": meta.get("consolidated_from"),
                },
            )

    def _atoms(self, db) -> Iterator[MemoryRecord]:
        cols = {r[1] for r in db.execute("pragma table_info(memory_atoms)")}
        if not cols:
            return
        for row in db.execute("select * from memory_atoms"):
            d = dict(row)
            status = str(d.get("status") or "active").lower()
            yield MemoryRecord(
                uid=f"livingmemory:memory_atoms:{d['id']}",
                native_id=str(d["id"]),
                content=d.get("content") or "",
                kind=_ATOM_KIND.get(str(d.get("atom_type")), MemoryKind.UNKNOWN),
                created_at=_dt(d.get("created_at")),
                last_recalled_at=_dt(d.get("last_accessed_at")),
                event_time=_dt(d.get("event_time")),
                importance=_f(d.get("importance")),
                status=(
                    "active" if status == "active"
                    else "tombstoned" if status == "forgotten"
                    else "archived"
                ),
                relations=(("parent", f"livingmemory:documents:{d.get('parent_memory_id')}"),)
                if d.get("parent_memory_id") else (),
                raw_extra={
                    "atom_type": d.get("atom_type"),
                    "confidence": d.get("confidence"),
                    "expires_at": d.get("expires_at"),
                    "ttl_days": d.get("ttl_days"),
                },
            )


def _f(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _i(v):
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None
