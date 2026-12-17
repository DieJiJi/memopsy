"""Markdown + JSON reporters (v0.1). HTML report lands in v0.2."""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime

from memopsy.ir.model import Finding, MemoryRecord

_SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
_SEV_LABEL = {"high": "高", "medium": "中", "low": "低", "info": "提示"}


def health_scores(records: list[MemoryRecord], findings: list[Finding]) -> dict:
    active = [r for r in records if r.status == "active"]
    n = max(1, len(active))
    flagged = {uid for f in findings for uid in f.uids}
    dup = sum(len(f.uids) for f in findings if f.category == "near_duplicate_cluster")
    garbage = sum(1 for f in findings if f.category == "suspected_browse_garbage")
    conflict = sum(1 for f in findings if f.category == "polarity_conflict")
    return {
        "records_total": len(records),
        "records_active": len(active),
        "flagged_ratio": round(len(flagged & {r.uid for r in active}) / n, 3),
        "purity": max(0, round(100 - 100 * garbage / n)),
        "dedup": max(0, round(100 - 100 * dup / n)),
        "consistency": max(0, 100 - 5 * conflict),
    }


def render_markdown(records, findings, source: str) -> str:
    scores = health_scores(records, findings)
    findings = sorted(findings, key=lambda f: (_SEV_ORDER[f.severity], f.detector))
    lines = [
        "# Memopsy 记忆体检报告",
        "",
        f"- 来源：`{source}`",
        f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M}",
        f"- 记忆条目：共 {scores['records_total']}，活跃 {scores['records_active']}",
        f"- 被标记占比：{scores['flagged_ratio']:.1%}",
        f"- 纯净度 {scores['purity']} · 去重度 {scores['dedup']} · 一致性 {scores['consistency']}",
        "",
        "## 发现汇总",
        "",
    ]
    counts = Counter((f.severity, f.category) for f in findings)
    for (sev, cat), c in sorted(counts.items(), key=lambda kv: _SEV_ORDER[kv[0][0]]):
        lines.append(f"- [{_SEV_LABEL[sev]}] {cat} × {c}")
    lines += ["", "## 明细", ""]
    for f in findings:
        lines.append(f"### [{_SEV_LABEL[f.severity]}] {f.title}")
        lines.append(f"- 检测器：{f.detector} · 建议：{f.suggested_action}"
                     + (f" · 置信 {f.confidence}" if f.confidence else ""))
        if f.uids:
            lines.append(f"- 条目：{', '.join(f.uids[:6])}")
        for ev in f.evidence:
            lines.append(f"  > {ev}")
        lines.append("")
    lines.append("---")
    lines.append("Memopsy 默认只读：本报告未修改任何记忆。推断类发现仅供人工复核。")
    return "\n".join(lines)


def render_json(records, findings, source: str) -> str:
    return json.dumps(
        {
            "tool": "memopsy",
            "source": source,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "scores": health_scores(records, findings),
            "findings": [asdict(f) for f in findings],
        },
        ensure_ascii=False, indent=2,
    )
