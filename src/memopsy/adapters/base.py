"""Adapter contracts: capability negotiation + strict read/write separation.

Write levels:
  0 = read-only audit + human action list (v0.1 ships only this)
  1 = write through host's official API (host keeps indexes consistent)
  2 = cold-offline transactional patch with physical backup + undo journal
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Literal, Protocol, runtime_checkable

from memopsy.ir.model import MemoryRecord


@dataclass(frozen=True)
class AdapterCapabilities:
    has_native_embeddings: bool = False
    has_recall_count: bool = False
    has_last_recalled_at: bool = False
    has_importance: bool = False
    has_native_provenance: bool = False
    has_scope_metadata: bool = False
    has_graph_or_profile: bool = False
    supports_incremental_cursor: bool = False
    write_level: Literal[0, 1, 2] = 0


@dataclass(frozen=True)
class LockStatus:
    host_running: bool
    db_locked_or_wal_active: bool
    detail: str = ""


@runtime_checkable
class ReadAdapter(Protocol):
    adapter_id: str
    schema_version: str

    def capabilities(self) -> AdapterCapabilities: ...

    def probe_lock(self) -> LockStatus: ...

    def create_readonly_snapshot(self, work_dir: Path) -> Path:
        """Copy the store to a read-only snapshot; never long-query prod."""
        ...

    def iter_records(self, snapshot_path: Path) -> Iterator[MemoryRecord]: ...
