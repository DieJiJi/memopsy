"""memopsy CLI: scan (read-only audit). diff/apply land in later versions."""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from memopsy.adapters.mem0 import Mem0Adapter
from memopsy.adapters.sillytavern import SillyTavernAdapter
from memopsy.adapters.generic import GenericSQLiteAdapter, JSONLAdapter
from memopsy.adapters.livingmemory import LivingMemoryAdapter
from memopsy.detectors.core import ALL_DETECTORS
from memopsy.reporters.basic import health_scores, render_json, render_markdown
from memopsy.engine import (build_prune_plan, diff_states,
                            render_diff_markdown, save_state,
                            simulate_hijack)
from memopsy.reporters.html_report import render_html


def _scan(args) -> int:
    db = Path(args.db)
    if not db.exists():
        print(f"找不到数据库：{db}", file=sys.stderr)
        return 2
    if db.suffix == ".jsonl":
        adapter = JSONLAdapter(db)
    elif args.adapter == "sillytavern":
        adapter = SillyTavernAdapter(db)
    elif args.adapter == "mem0":
        adapter = Mem0Adapter(db)
    elif args.adapter == "generic":
        adapter = GenericSQLiteAdapter(db)
    else:
        adapter = LivingMemoryAdapter(db)
    with tempfile.TemporaryDirectory(prefix="memopsy-") as tmp:
        snap = adapter.create_readonly_snapshot(Path(tmp))
        records = list(adapter.iter_records(snap))
    findings = []
    for detector in ALL_DETECTORS:
        findings.extend(detector(records))
    scores = health_scores(records, findings)
    hijack = simulate_hijack(records, findings)
    scores.update({
        "hijack_rate": hijack.hijack_rate,
        "hijack_wasted_tokens": hijack.wasted_tokens_per_round,
        "hijack_probes": hijack.probes,
        "hijack_top_k": hijack.top_k,
    })
    print(f"扫描完成：{scores['records_total']} 条记忆"
          f"（活跃 {scores['records_active']}），"
          f"发现 {len(findings)} 项，被标记占比 {scores['flagged_ratio']:.1%}")
    print(f"纯净度 {scores['purity']} · 去重度 {scores['dedup']} · "
          f"一致性 {scores['consistency']}")
    print(f"召回劫持模拟：{hijack.probes} 个话题 × Top-{hijack.top_k}，"
          f"{hijack.hijack_rate:.1%} 槽位被污染记忆占据，"
          f"每轮约白烧 {hijack.wasted_tokens_per_round} tokens（估算）")
    if args.plan:
        import json as _json
        Path(args.plan).write_text(
            _json.dumps(build_prune_plan(findings, str(db)),
                        ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"修剪计划：{args.plan}")
    if args.state:
        save_state(records, args.state)
        print(f"快照状态已保存：{args.state}（下周用 memopsy diff 对比）")
    if args.out:
        out = Path(args.out)
        out.write_text(render_markdown(records, findings, str(db)), encoding="utf-8")
        print(f"Markdown 报告：{out}")
    if args.json:
        out = Path(args.json)
        out.write_text(render_json(records, findings, str(db)), encoding="utf-8")
        print(f"JSON 报告：{out}")
    if args.html:
        out = Path(args.html)
        out.write_text(render_html(records, findings, scores, str(db)),
                       encoding="utf-8")
        print(f"HTML 报告：{out}")
    if not args.out and not args.json and not args.html:
        print()
        print(render_markdown(records, findings, str(db)))
    return 0


def _diff(args) -> int:
    import json as _json
    old = _json.loads(Path(args.old).read_text(encoding="utf-8"))
    new = _json.loads(Path(args.new).read_text(encoding="utf-8"))
    report = render_diff_markdown(old, new, diff_states(old, new))
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"周报：{args.out}")
    else:
        print(report)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="memopsy",
        description="Offline audit & hygiene for LLM long-term memory stores. "
                    "Read-only by default; your memories never leave this machine.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    scan = sub.add_parser("scan", help="只读体检一个记忆库")
    scan.add_argument("db", help="记忆库文件路径（LivingMemory 的 livingmemory.db）")
    scan.add_argument("--out", help="Markdown 报告输出路径")
    scan.add_argument("--json", help="JSON 报告输出路径")
    scan.add_argument("--html", help="HTML 体检报告输出路径")
    scan.add_argument("--plan", help="导出声明式修剪计划 JSON")
    scan.add_argument("--state", help="保存快照状态 JSON，供 diff 周报对比")
    scan.add_argument("--adapter", choices=["livingmemory", "generic", "mem0", "sillytavern"],
                      default="livingmemory", help="记忆库类型（.jsonl 自动识别）")
    scan.set_defaults(func=_scan)
    diff = sub.add_parser("diff", help="对比两份快照状态，生成记忆变更周报")
    diff.add_argument("old", help="旧快照状态 JSON")
    diff.add_argument("new", help="新快照状态 JSON")
    diff.add_argument("--out", help="周报 Markdown 输出路径")
    diff.set_defaults(func=_diff)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
