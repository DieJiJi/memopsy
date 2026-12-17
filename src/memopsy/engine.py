"""Recall-hijack simulation + snapshot diff (weekly memory report).

Hijack simulation approximates the host's hybrid recall (text similarity
weighted by importance) over probe topics, then measures how many Top-K
slots are held by flagged records and how many tokens that wastes.
It is an estimate, labeled as such in reports.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from memopsy.detectors.core import _jaccard, _ngrams
from memopsy.ir.model import Finding, MemoryRecord

_PRESET_TOPICS = [
    "主人喜欢吃什么 饮食偏好", "主人的作息 睡觉起床", "主人的生日",
    "主人最近的烦恼 心情", "主人的学习 考试", "主人和我的约定",
    "主人的家人 朋友", "主人的健康 身体", "主人喜欢的游戏",
    "主人的计划 安排",
]
_POLLUTED_CATEGORIES = {
    "suspected_browse_garbage", "expired_schedule", "injection_residue",
    "near_duplicate_cluster", "zombie_memory",
}


@dataclass
class HijackReport:
    probes: int
    top_k: int
    hijack_rate: float
    wasted_tokens_per_round: int
    examples: list[dict]


def simulate_hijack(
    records: list[MemoryRecord],
    findings: list[Finding],
    top_k: int = 5,
) -> HijackReport:
    active = [r for r in records if r.status == "active"]
    polluted = {uid for f in findings
                if f.category in _POLLUTED_CATEGORIES for uid in f.uids}
    topics = _probe_topics(active)
    grams = {r.uid: _ngrams(r.content) for r in active}
    total_slots = 0
    hijacked = 0
    wasted_chars = 0
    examples: list[dict] = []
    for topic in topics:
        q = _ngrams(topic)
        def score(r):
            # containment: fraction of query grams covered by the record;
            # jaccard punishes long summary documents unfairly
            cover = len(q & grams[r.uid]) / max(1, len(q))
            return cover * (0.5 + (r.importance or 0.5))
        scored = [r for r in sorted(active, key=score, reverse=True)[:top_k]
                  if score(r) > 0.05]
        for r in scored:
            total_slots += 1
            if r.uid in polluted:
                hijacked += 1
                wasted_chars += len(r.content)
                if len(examples) < 5:
                    examples.append({
                        "topic": topic, "uid": r.uid,
                        "preview": r.content[:80],
                    })
    rate = hijacked / total_slots if total_slots else 0.0
    wasted_tokens = round(wasted_chars / max(1, len(topics)) / 1.5)
    return HijackReport(
        probes=len(topics), top_k=top_k, hijack_rate=round(rate, 3),
        wasted_tokens_per_round=wasted_tokens, examples=examples,
    )


def _probe_topics(active: list[MemoryRecord]) -> list[str]:
    counter: Counter = Counter()
    for r in active:
        topics = r.raw_extra.get("topics") or []
        if isinstance(topics, list):
            counter.update(str(t) for t in topics if t)
    derived = [t for t, _ in counter.most_common(20)]
    merged = derived + [t for t in _PRESET_TOPICS if t not in derived]
    return merged[:30]


# --------------------------------------------------------------------- diff
def snapshot_state(records: list[MemoryRecord]) -> dict:
    return {
        r.uid: {
            "hash": r.hash,
            "importance": r.importance,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "preview": r.content[:60],
        }
        for r in records
    }


def save_state(records: list[MemoryRecord], path: str | Path) -> None:
    Path(path).write_text(
        json.dumps(snapshot_state(records), ensure_ascii=False, indent=1),
        encoding="utf-8",
    )


def diff_states(old: dict, new: dict) -> dict:
    added = [uid for uid in new if uid not in old]
    removed = [uid for uid in old if uid not in new]
    changed, fading, promoted = [], [], []
    for uid in new:
        if uid not in old:
            continue
        o, n = old[uid], new[uid]
        if o["hash"] != n["hash"]:
            changed.append(uid)
        oi, ni = o.get("importance"), n.get("importance")
        if oi is not None and ni is not None:
            if ni - oi <= -0.2:
                fading.append(uid)
            elif ni - oi >= 0.2:
                promoted.append(uid)
    return {
        "added": added, "removed": removed, "changed": changed,
        "fading": fading, "promoted": promoted,
    }


def render_diff_markdown(old: dict, new: dict, diff: dict) -> str:
    lines = [
        "# Memopsy 记忆变更周报",
        "",
        f"- 新增记忆：{len(diff['added'])} 条",
        f"- 消失/归档：{len(diff['removed'])} 条",
        f"- 内容被改写：{len(diff['changed'])} 条",
        f"- 权重上升（被强化）：{len(diff['promoted'])} 条",
        f"- 权重跌落（快被遗忘）：{len(diff['fading'])} 条",
        "",
    ]
    def section(title, uids, src):
        if not uids:
            return
        lines.append(f"## {title}")
        for uid in uids[:15]:
            lines.append(f"- {src[uid].get('preview', uid)}")
        lines.append("")
    section("这周新记住的", diff["added"], new)
    section("被改写的", diff["changed"], new)
    section("快被遗忘的", diff["fading"], new)
    section("消失的", diff["removed"], old)
    return "\n".join(lines)


# ---------------------------------------------------------------- prune plan
def build_prune_plan(findings: list[Finding], source: str) -> dict:
    """Declarative prune plan: reviewed by a human first, executed later
    through host APIs (write level 1). Inferred findings are never
    marked auto-executable."""
    actions = []
    for f in findings:
        if not f.uids or f.suggested_action in ("none", "review"):
            continue
        actions.append({
            "action": f.suggested_action,
            "uids": list(f.uids),
            "category": f.category,
            "reason": f.title,
            "confidence": f.confidence,
            "auto_executable": bool(
                f.confidence and f.confidence >= 0.9
                and f.category == "injection_residue"),
            "requires_human_review": True,
        })
    return {
        "memopsy_plan_version": 1,
        "source": source,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "write_level": 0,
        "note": "声明式计划：先人工复核，执行走宿主官方 API，执行前自动快照备份",
        "actions": actions,
    }
