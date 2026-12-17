"""memopsy CLI: scan (read-only audit). diff/apply land in later versions."""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from memopsy.adapters.generic import GenericSQLiteAdapter, JSONLAdapter
from memopsy.adapters.livingmemory import LivingMemoryAdapter
from memopsy.detectors.core import ALL_DETECTORS
from memopsy.reporters.basic import health_scores, render_json, render_markdown
from memopsy.reporters.html_report import render_html


def _scan(args) -> int:
    db = Path(args.db)
    if not db.exists():
        print(f"找不到数据库：{db}", file=sys.stderr)
        return 2
    if db.suffix == ".jsonl":
        adapter = JSONLAdapter(db)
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
    print(f"扫描完成：{scores['records_total']} 条记忆"
          f"（活跃 {scores['records_active']}），"
          f"发现 {len(findings)} 项，被标记占比 {scores['flagged_ratio']:.1%}")
    print(f"纯净度 {scores['purity']} · 去重度 {scores['dedup']} · "
          f"一致性 {scores['consistency']}")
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
    scan.add_argument("--adapter", choices=["livingmemory", "generic"],
                      default="livingmemory", help="记忆库类型（.jsonl 自动识别）")
    scan.set_defaults(func=_scan)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
