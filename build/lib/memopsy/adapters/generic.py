"""Generic adapters: any memory store that lands in SQLite or JSONL.

This is the "works with other people's memory systems" path: the owner
describes where text/time/importance live (field mapping), Memopsy does
the rest. No host code is imported, ever.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterator

from memopsy.adapters.base import AdapterCapabilities, LockStatus
from memopsy.adapters.livingmemory import _dt, _f, _i
from memopsy.ir.model import MemoryKind, MemoryRecord, ScopeInfo

# sensible defaults; override via mapping dict / YAML in CLI later
DEFAULT_MAPPING = {
    "table": "memories",
    "id": "id",
    "content": "content",
    "created_at": "created_at",
    "importance": "importance",
    "recall_count": "access_count",
    "status": "status",
}


class GenericSQLiteAdapter:
    adapter_id = "generic-sqlite"
    schema_version = "mapping"

    def __init__(self, db_path: str | Path, mapping: dict | None = None):
        self.db_path = Path(db_path)
        self.mapping = {**DEFAULT_MAPPING, **(mapping or {})}

    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(
            has_recall_count=True, has_importance=True,
            has_scope_metadata=False, write_level=0,
        )

    def probe_lock(self) -> LockStatus:
        wal = self.db_path.with_suffix(self.db_path.suffix + "-wal")
        return LockStatus(host_running=wal.exists(),
                          db_locked_or_wal_active=wal.exists())

    def create_readonly_snapshot(self, work_dir: Path) -> Path:
        work_dir.mkdir(parents=True, exist_ok=True)
        snap = work_dir / "generic-snapshot.db"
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
        m = self.mapping
        db = sqlite3.connect(f"file:{snapshot_path}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        try:
            cols = {r[1] for r in db.execute(f'pragma table_info("{m["table"]}")')}
            if not cols:
                raise ValueError(f"表不存在：{m['table']}")
            for row in db.execute(f'select * from "{m["table"]}"'):
                d = dict(row)
                yield _record_from_dict(
                    d, m, uid_prefix=f"generic-sqlite:{m['table']}")
        finally:
            db.close()


class JSONLAdapter:
    adapter_id = "jsonl"
    schema_version = "mapping"

    def __init__(self, path: str | Path, mapping: dict | None = None):
        self.path = Path(path)
        self.mapping = {**DEFAULT_MAPPING, **(mapping or {})}

    def capabilities(self) -> AdapterCapabilities:
        return AdapterCapabilities(has_importance=True, write_level=0)

    def probe_lock(self) -> LockStatus:
        return LockStatus(host_running=False, db_locked_or_wal_active=False)

    def create_readonly_snapshot(self, work_dir: Path) -> Path:
        work_dir.mkdir(parents=True, exist_ok=True)
        snap = work_dir / self.path.name
        shutil.copyfile(self.path, snap)
        return snap

    def iter_records(self, snapshot_path: Path) -> Iterator[MemoryRecord]:
        with open(snapshot_path, encoding="utf-8") as fh:
            for i, line in enumerate(fh):
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, str):
                    d = {"content": d}
                d.setdefault("id", i)
                yield _record_from_dict(d, self.mapping, uid_prefix="jsonl")


def _record_from_dict(d: dict, m: dict, uid_prefix: str) -> MemoryRecord:
    native = str(d.get(m["id"], ""))
    status = str(d.get(m["status"]) or "active").lower()
    return MemoryRecord(
        uid=f"{uid_prefix}:{native}",
        native_id=native,
        content=str(d.get(m["content"]) or ""),
        kind=MemoryKind.UNKNOWN,
        scope=ScopeInfo(
            persona_id=d.get("persona_id"),
            channel_id=d.get("session_id") or d.get("channel_id"),
            subject_id=d.get("subject_id") or d.get("user_id"),
        ),
        created_at=_dt(d.get(m["created_at"])),
        importance=_f(d.get(m["importance"])),
        recall_count=_i(d.get(m["recall_count"])),
        status="active" if status in ("active", "") else "archived",
        raw_extra={k: v for k, v in d.items()
                   if k not in set(m.values()) and not isinstance(v, (dict, list))},
    )
