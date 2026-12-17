"""Memopsy 单文件离线 HTML 记忆体检报告生成器。"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import html
from pathlib import Path
from typing import Any, Iterable, Mapping

_SEVERITY_ORDER = ("high", "medium", "low", "info")
_SEVERITY_META = {
    "high": ("高危", "sev-high"),
    "medium": ("中危", "sev-medium"),
    "low": ("低危", "sev-low"),
    "info": ("提示", "sev-info"),
}


def _esc(value: Any) -> str:
    """对任意值进行 HTML 转义，防止 XSS。"""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def _normalize_severity(severity: Any) -> str:
    sev = str(severity or "info").strip().lower()
    return sev if sev in _SEVERITY_META else "info"


def _to_score_100(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if 0.0 <= num <= 1.0:
        return num * 100.0
    return num


def _fmt_score(value: Any) -> str:
    score = _to_score_100(value)
    if score is None:
        return "--"
    if abs(score - round(score)) < 0.05:
        return f"{int(round(score))}"
    return f"{score:.1f}"


def _fmt_pct(value: Any) -> str:
    score = _to_score_100(value)
    if score is None:
        return "--"
    return f"{score:.1f}%"


def _fmt_datetime(dt: Any) -> str:
    if isinstance(dt, datetime):
        return dt.strftime("%Y-%m-%d %H:%M")
    if dt is None:
        return "未知时间"
    return str(dt)


def _score_level_class(value: Any) -> str:
    score = _to_score_100(value)
    if score is None:
        return "score-neutral"
    if score >= 85:
        return "score-good"
    if score >= 65:
        return "score-warn"
    return "score-bad"


def _render_health_cards(scores: Mapping[str, Any]) -> str:
    records_total = int(scores.get("records_total", 0) or 0)
    records_active = int(scores.get("records_active", 0) or 0)
    flagged_ratio = scores.get("flagged_ratio", 0.0)
    try:
        flagged_f = float(flagged_ratio)
        if flagged_f > 1.0:
            flagged_f /= 100.0
    except (TypeError, ValueError):
        flagged_f = 0.0

    purity = scores.get("purity")
    dedup = scores.get("dedup")
    consistency = scores.get("consistency")
    cleanliness = scores.get("cleanliness", max(0.0, 1.0 - flagged_f))
    activity = scores.get(
        "activity",
        (records_active / records_total) if records_total > 0 else 0.0,
    )

    dims = [
        ("纯净度", purity, "噪声、注入与低质条目抑制", True),
        ("去重度", dedup, "重复与高度冗余记忆控制", True),
        ("一致性", consistency, "事实冲突与自相矛盾检测", True),
        ("洁净度", cleanliness, "未被标记为异常的条目占比", False),
        ("活跃度", activity, "当前有效活跃记忆占比", False),
    ]

    cards_html: list[str] = []
    for label, raw_val, desc, is_primary in dims:
        val_str = _fmt_score(raw_val)
        cls = _score_level_class(raw_val)
        primary_cls = " score-card-primary" if is_primary else ""
        pct_width = _to_score_100(raw_val)
        bar_width = max(0.0, min(100.0, pct_width if pct_width is not None else 0.0))
        cards_html.append(
            f"""
            <div class="score-card{primary_cls}">
              <div class="score-label">{_esc(label)}</div>
              <div class="score-value {cls}">{_esc(val_str)}<span class="score-unit">/100</span></div>
              <div class="score-bar"><div class="score-bar-fill {cls}" style="width:{bar_width:.1f}%"></div></div>
              <div class="score-desc">{_esc(desc)}</div>
            </div>
            """
        )
    return "\n".join(cards_html)


def _render_summary_table(findings: list[Any]) -> str:
    sev_counter: Counter[str] = Counter()
    cat_sev: dict[str, Counter[str]] = defaultdict(Counter)

    for f in findings:
        sev = _normalize_severity(getattr(f, "severity", "info"))
        cat = str(getattr(f, "category", "未分类") or "未分类")
        sev_counter[sev] += 1
        cat_sev[cat][sev] += 1

    badges_html = "".join(
        f'<span class="sev-pill {_SEVERITY_META[s][1]}">'
        f'{_SEVERITY_META[s][0]} <strong>{sev_counter[s]}</strong></span>'
        for s in _SEVERITY_ORDER
    )

    if not findings:
        return f"""
        <div class="summary-pills">{badges_html}</div>
        <div class="empty-state">本次离线审计未发现异常项，记忆库健康状况良好。</div>
        """

    sorted_cats = sorted(
        cat_sev.items(),
        key=lambda item: (
            -item[1]["high"],
            -item[1]["medium"],
            -sum(item[1].values()),
            item[0],
        ),
    )

    rows_html: list[str] = []
    for cat, counts in sorted_cats:
        total = sum(counts.values())
        rows_html.append(
            f"""
            <tr>
              <td class="col-cat">{_esc(cat)}</td>
              <td class="num {('has-high' if counts['high'] else 'muted')}">{counts['high']}</td>
              <td class="num {('has-medium' if counts['medium'] else 'muted')}">{counts['medium']}</td>
              <td class="num {('has-low' if counts['low'] else 'muted')}">{counts['low']}</td>
              <td class="num {('has-info' if counts['info'] else 'muted')}">{counts['info']}</td>
              <td class="num total-col">{total}</td>
            </tr>
            """
        )

    total_all = len(findings)
    return f"""
    <div class="summary-pills">{badges_html}<span class="sev-pill sev-total">发现总计 <strong>{total_all}</strong></span></div>
    <div class="table-wrap">
      <table class="summary-table">
        <thead>
          <tr>
            <th>问题类别 (Category)</th>
            <th class="num">高危</th>
            <th class="num">中危</th>
            <th class="num">低危</th>
            <th class="num">提示</th>
            <th class="num">合计</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
        <tfoot>
          <tr>
            <td>总计</td>
            <td class="num">{sev_counter['high']}</td>
            <td class="num">{sev_counter['medium']}</td>
            <td class="num">{sev_counter['low']}</td>
            <td class="num">{sev_counter['info']}</td>
            <td class="num">{total_all}</td>
          </tr>
        </tfoot>
      </table>
    </div>
    """


def _render_findings_cards(findings: list[Any], record_map: Mapping[str, Any]) -> str:
    if not findings:
        return '<div class="empty-state">暂无问题明细。</div>'

    sev_rank = {s: idx for idx, s in enumerate(_SEVERITY_ORDER)}
    ordered = sorted(
        findings,
        key=lambda f: (
            sev_rank[_normalize_severity(getattr(f, "severity", "info"))],
            -float(getattr(f, "confidence", 0.0) or 0.0),
        ),
    )

    cards: list[str] = []
    for idx, f in enumerate(ordered, start=1):
        sev = _normalize_severity(getattr(f, "severity", "info"))
        sev_label, sev_cls = _SEVERITY_META[sev]
        title = _esc(getattr(f, "title", "未命名发现"))
        detector = _esc(getattr(f, "detector", "unknown"))
        category = _esc(getattr(f, "category", "未分类"))
        action = _esc(getattr(f, "suggested_action", "人工复核"))
        confidence = _fmt_pct(getattr(f, "confidence", None))

        uids = tuple(getattr(f, "uids", ()) or ())
        uids_html = (
            "".join(f'<code class="uid-chip">{_esc(u)}</code>' for u in uids)
            if uids
            else '<span class="muted">无关联条目</span>'
        )

        evidences = tuple(getattr(f, "evidence", ()) or ())
        if evidences:
            ev_items = "".join(
                f'<blockquote class="evidence-quote redactable">{_esc(ev)}</blockquote>'
                for ev in evidences
            )
        else:
            ev_items = '<div class="muted">无额外证据片段</div>'

        related_blocks: list[str] = []
        for u in uids:
            rec = record_map.get(str(u))
            if rec is None:
                continue
            r_kind = _esc(getattr(rec, "kind", "-"))
            r_status = _esc(getattr(rec, "status", "-"))
            r_time = _esc(_fmt_datetime(getattr(rec, "created_at", None)))
            r_imp = getattr(rec, "importance", None)
            r_imp_str = f"{float(r_imp):.2f}" if isinstance(r_imp, (int, float)) else "--"
            r_content = _esc(getattr(rec, "content", ""))
            related_blocks.append(
                f"""
                <div class="related-record">
                  <div class="related-meta">
                    <code class="uid-chip">{_esc(u)}</code>
                    <span>类型: {r_kind}</span>
                    <span>状态: {r_status}</span>
                    <span>重要度: {_esc(r_imp_str)}</span>
                    <span>时间: {r_time}</span>
                  </div>
                  <div class="related-content redactable">{r_content}</div>
                </div>
                """
            )

        related_html = ""
        if related_blocks:
            related_html = f"""
            <details class="related-details">
              <summary>查看关联记忆原文（{len(related_blocks)} 条）</summary>
              <div class="related-list">{''.join(related_blocks)}</div>
            </details>
            """

        cards.append(
            f"""
            <article class="finding-card {sev_cls}" data-severity="{sev}">
              <header class="finding-head">
                <div class="finding-title-wrap">
                  <span class="sev-badge {sev_cls}">{sev_label}</span>
                  <h3 class="finding-title">#{idx} {title}</h3>
                </div>
                <div class="finding-conf">置信度 <strong>{_esc(confidence)}</strong></div>
              </header>
              <div class="finding-meta">
                <span><strong>检测器：</strong><code>{detector}</code></span>
                <span><strong>类别：</strong>{category}</span>
                <span><strong>建议动作：</strong><span class="action-tag">{action}</span></span>
              </div>
              <div class="finding-section">
                <div class="section-sublabel">涉及条目 UID</div>
                <div class="uid-list">{uids_html}</div>
              </div>
              <div class="finding-section">
                <div class="section-sublabel">证据引用</div>
                <div class="evidence-list">{ev_items}</div>
              </div>
              {related_html}
            </article>
            """
        )

    return "\n".join(cards)


def _render_records_section(records: list[Any]) -> str:
    if not records:
        return ""
    rows: list[str] = []
    for rec in records:
        uid = _esc(getattr(rec, "uid", ""))
        kind = _esc(getattr(rec, "kind", ""))
        status = _esc(getattr(rec, "status", ""))
        created = _esc(_fmt_datetime(getattr(rec, "created_at", None)))
        imp = getattr(rec, "importance", None)
        imp_str = f"{float(imp):.2f}" if isinstance(imp, (int, float)) else "--"
        content = _esc(getattr(rec, "content", ""))
        rows.append(
            f"""
            <tr>
              <td><code class="uid-chip">{uid}</code></td>
              <td>{kind}</td>
              <td>{status}</td>
              <td class="num">{_esc(imp_str)}</td>
              <td class="nowrap">{created}</td>
              <td class="record-content-cell redactable">{content}</td>
            </tr>
            """
        )
    return f"""
    <section class="panel">
      <details class="records-details">
        <summary class="records-summary">全部记忆条目清单（共 {len(records)} 条，点击展开）</summary>
        <div class="table-wrap" style="margin-top:14px;">
          <table class="records-table">
            <thead>
              <tr>
                <th>UID</th>
                <th>类型</th>
                <th>状态</th>
                <th class="num">重要度</th>
                <th>创建时间</th>
                <th>记忆内容</th>
              </tr>
            </thead>
            <tbody>
              {''.join(rows)}
            </tbody>
          </table>
        </div>
      </details>
    </section>
    """


def render_html(
    records: Iterable[Any],
    findings: Iterable[Any],
    scores: Mapping[str, Any],
    source: str,
) -> str:
    """渲染单文件离线自包含 HTML 记忆体检报告。"""
    record_list = list(records or ())
    finding_list = list(findings or ())
    score_map = dict(scores or {})

    record_map = {str(getattr(r, "uid", "")): r for r in record_list}
    records_total = int(score_map.get("records_total", len(record_list)) or 0)
    records_active = int(score_map.get("records_active", 0) or 0)
    flagged_ratio = _fmt_pct(score_map.get("flagged_ratio", 0.0))
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    health_cards_html = _render_health_cards(score_map)
    hijack_html = ""
    if score_map.get("hijack_rate") is not None:
        rate = float(score_map["hijack_rate"])
        wasted = int(score_map.get("hijack_wasted_tokens", 0))
        probes = int(score_map.get("hijack_probes", 0))
        top_k = int(score_map.get("hijack_top_k", 5))
        color = "#ef4444" if rate >= 0.25 else ("#f59e0b" if rate >= 0.1 else "#22c55e")
        hijack_html = (
            '<div style="border:1px solid ' + color + ';background:rgba(0,0,0,0.25);'
            'border-radius:12px;padding:16px 20px;margin-bottom:20px">'
            '<div style="font-size:15px;color:#94a3c8">召回劫持模拟'
            f'（{probes} 个话题 × Top-{top_k}，估算）</div>'
            f'<div style="font-size:30px;font-weight:700;color:{color}">'
            f'{rate:.1%} 的召回槽位被污染记忆占据</div>'
            f'<div style="color:#e6ecff">每轮对话约白烧 {wasted} tokens 在'
            '刷帖八卦、过期日程与注入残片上，真正重要的记忆被挤出上下文。'
            '</div></div>'
        )
    summary_html = _render_summary_table(finding_list)
    findings_html = _render_findings_cards(finding_list, record_map)
    records_html = _render_records_section(record_list)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Memopsy 记忆体检报告</title>
<style>
:root {{
  --bg: #0b1020;
  --bg-elev: #121933;
  --bg-card: #161f3d;
  --bg-soft: #1d284d;
  --border: #283562;
  --text: #e6ecff;
  --text-muted: #94a3c8;
  --accent: #60a5fa;
  --high: #ef4444;
  --high-bg: rgba(239, 68, 68, 0.14);
  --medium: #f97316;
  --medium-bg: rgba(249, 115, 22, 0.14);
  --low: #eab308;
  --low-bg: rgba(234, 179, 8, 0.14);
  --info: #94a3b8;
  --info-bg: rgba(148, 163, 184, 0.14);
  --good: #22c55e;
  --warn: #f59e0b;
  --bad: #ef4444;
  --radius: 12px;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: radial-gradient(circle at top right, #17234a 0%, var(--bg) 55%);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.6;
  min-height: 100vh;
}}
.container {{
  max-width: 1180px;
  margin: 0 auto;
  padding: 28px 20px 56px;
}}
.hero {{
  background: linear-gradient(135deg, rgba(22, 31, 61, 0.96), rgba(18, 25, 51, 0.96));
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 26px 28px;
  box-shadow: 0 18px 40px rgba(0, 0, 0, 0.35);
}}
.hero-top {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 22px;
}}
.hero-title {{
  margin: 0 0 6px;
  font-size: 28px;
  font-weight: 700;
  letter-spacing: 0.4px;
}}
.hero-meta {{
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  color: var(--text-muted);
  font-size: 13px;
}}
.redact-btn {{
  appearance: none;
  border: 1px solid #3b82f6;
  background: rgba(59, 130, 246, 0.16);
  color: #dbeafe;
  padding: 10px 16px;
  border-radius: 10px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.18s ease;
}}
.redact-btn:hover {{
  background: rgba(59, 130, 246, 0.28);
}}
.redact-btn.active {{
  border-color: var(--good);
  background: rgba(34, 197, 94, 0.2);
  color: #dcfce7;
}}
.scores-grid {{
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 20px;
}}
@media (max-width: 960px) {{
  .scores-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}
@media (max-width: 560px) {{
  .scores-grid {{ grid-template-columns: 1fr; }}
}}
.score-card {{
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
}}
.score-card-primary {{
  border-color: rgba(96, 165, 250, 0.45);
  background: linear-gradient(180deg, rgba(30, 44, 86, 0.9), rgba(22, 31, 61, 0.95));
}}
.score-label {{
  font-size: 13px;
  color: var(--text-muted);
  margin-bottom: 6px;
}}
.score-value {{
  font-size: 36px;
  font-weight: 800;
  line-height: 1.1;
  margin-bottom: 10px;
  font-variant-numeric: tabular-nums;
}}
.score-unit {{
  font-size: 13px;
  font-weight: 500;
  color: var(--text-muted);
  margin-left: 3px;
}}
.score-good {{ color: var(--good); }}
.score-warn {{ color: var(--warn); }}
.score-bad {{ color: var(--bad); }}
.score-neutral {{ color: var(--text-muted); }}
.score-bar {{
  height: 6px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.18);
  overflow: hidden;
  margin-bottom: 8px;
}}
.score-bar-fill {{ height: 100%; border-radius: 999px; }}
.score-bar-fill.score-good {{ background: var(--good); }}
.score-bar-fill.score-warn {{ background: var(--warn); }}
.score-bar-fill.score-bad {{ background: var(--bad); }}
.score-bar-fill.score-neutral {{ background: var(--info); }}
.score-desc {{
  font-size: 12px;
  color: var(--text-muted);
}}
.kpi-strip {{
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}}
@media (max-width: 680px) {{
  .kpi-strip {{ grid-template-columns: 1fr; }}
}}
.kpi-item {{
  background: rgba(11, 16, 32, 0.55);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 16px;
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}}
.kpi-label {{ font-size: 13px; color: var(--text-muted); }}
.kpi-num {{ font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }}
.panel {{
  margin-top: 24px;
  background: var(--bg-elev);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 22px 24px;
}}
.panel-title {{
  margin: 0 0 16px;
  font-size: 18px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}}
.summary-pills {{
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 16px;
}}
.sev-pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 13px;
  border: 1px solid transparent;
}}
.sev-pill.sev-high {{ color: #fecaca; background: var(--high-bg); border-color: rgba(239, 68, 68, 0.35); }}
.sev-pill.sev-medium {{ color: #fed7aa; background: var(--medium-bg); border-color: rgba(249, 115, 22, 0.35); }}
.sev-pill.sev-low {{ color: #fef08a; background: var(--low-bg); border-color: rgba(234, 179, 8, 0.35); }}
.sev-pill.sev-info {{ color: #cbd5e1; background: var(--info-bg); border-color: rgba(148, 163, 184, 0.35); }}
.sev-pill.sev-total {{ color: var(--text); background: var(--bg-soft); border-color: var(--border); }}
.table-wrap {{ overflow-x: auto; }}
table {{
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
}}
th, td {{
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  text-align: left;
}}
th {{
  color: var(--text-muted);
  font-weight: 600;
  font-size: 13px;
  background: rgba(11, 16, 32, 0.45);
}}
tfoot td {{
  font-weight: 700;
  background: rgba(11, 16, 32, 0.35);
  border-bottom: none;
}}
.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
.nowrap {{ white-space: nowrap; }}
.muted {{ color: var(--text-muted); }}
.has-high {{ color: var(--high); font-weight: 700; }}
.has-medium {{ color: var(--medium); font-weight: 700; }}
.has-low {{ color: var(--low); font-weight: 700; }}
.has-info {{ color: var(--info); font-weight: 700; }}
.total-col {{ font-weight: 700; }}
.findings-list {{
  display: flex;
  flex-direction: column;
  gap: 16px;
}}
.finding-card {{
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-left: 4px solid var(--info);
  border-radius: var(--radius);
  padding: 18px 20px;
}}
.finding-card.sev-high {{ border-left-color: var(--high); }}
.finding-card.sev-medium {{ border-left-color: var(--medium); }}
.finding-card.sev-low {{ border-left-color: var(--low); }}
.finding-card.sev-info {{ border-left-color: var(--info); }}
.finding-head {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}}
.finding-title-wrap {{
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}}
.sev-badge {{
  padding: 2px 10px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 700;
  flex-shrink: 0;
}}
.sev-badge.sev-high {{ background: var(--high-bg); color: #fca5a5; border: 1px solid rgba(239, 68, 68, 0.45); }}
.sev-badge.sev-medium {{ background: var(--medium-bg); color: #fdba74; border: 1px solid rgba(249, 115, 22, 0.45); }}
.sev-badge.sev-low {{ background: var(--low-bg); color: #fde047; border: 1px solid rgba(234, 179, 8, 0.45); }}
.sev-badge.sev-info {{ background: var(--info-bg); color: #cbd5e1; border: 1px solid rgba(148, 163, 184, 0.45); }}
.finding-title {{
  margin: 0;
  font-size: 16px;
  font-weight: 700;
}}
.finding-conf {{
  font-size: 13px;
  color: var(--text-muted);
}}
.finding-conf strong {{ color: var(--text); }}
.finding-meta {{
  display: flex;
  flex-wrap: wrap;
  gap: 14px 22px;
  font-size: 13px;
  color: var(--text-muted);
  margin-bottom: 14px;
}}
.finding-meta strong {{ color: var(--text); }}
.finding-meta code {{
  background: rgba(11, 16, 32, 0.6);
  padding: 2px 6px;
  border-radius: 5px;
  color: #93c5fd;
}}
.action-tag {{
  background: rgba(96, 165, 250, 0.14);
  color: #bfdbfe;
  padding: 2px 8px;
  border-radius: 6px;
}}
.finding-section {{ margin-top: 12px; }}
.section-sublabel {{
  font-size: 12px;
  color: var(--text-muted);
  margin-bottom: 6px;
  font-weight: 600;
}}
.uid-list {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}}
.uid-chip {{
  display: inline-block;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
  background: rgba(11, 16, 32, 0.65);
  border: 1px solid var(--border);
  color: #c7d2fe;
  padding: 2px 8px;
  border-radius: 6px;
}}
.evidence-list {{
  display: flex;
  flex-direction: column;
  gap: 8px;
}}
.evidence-quote {{
  margin: 0;
  padding: 10px 14px;
  background: rgba(11, 16, 32, 0.65);
  border-left: 3px solid var(--accent);
  border-radius: 0 8px 8px 0;
  font-size: 13px;
  color: #dbeafe;
  white-space: pre-wrap;
  word-break: break-word;
}}
.related-details, .records-details {{
  margin-top: 12px;
}}
.related-details summary, .records-summary {{
  cursor: pointer;
  font-size: 13px;
  color: var(--accent);
  user-select: none;
}}
.records-summary {{
  font-size: 16px;
  font-weight: 700;
  color: var(--text);
}}
.related-list {{
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 10px;
}}
.related-record {{
  background: rgba(11, 16, 32, 0.55);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
}}
.related-meta {{
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--text-muted);
  margin-bottom: 6px;
}}
.related-content, .record-content-cell {{
  font-size: 13px;
  white-space: pre-wrap;
  word-break: break-word;
}}
.empty-state {{
  padding: 24px;
  text-align: center;
  color: var(--text-muted);
  background: rgba(11, 16, 32, 0.45);
  border: 1px dashed var(--border);
  border-radius: 10px;
}}
.footer {{
  margin-top: 28px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
}}
</style>
</head>
<body>
  <main class="container">
    <section class="hero">
      <div class="hero-top">
        <div>
          <h1 class="hero-title">Memopsy 记忆体检报告</h1>
          <div class="hero-meta">
            <span>审计来源：<strong>{_esc(source)}</strong></span>
            <span>生成时间：{_esc(generated_at)}</span>
            <span>离线模式：单文件自包含</span>
          </div>
        </div>
        <button id="redactToggle" type="button" class="redact-btn" aria-pressed="false">一键脱敏：已关闭</button>
      </div>
      {hijack_html}
      <div class="scores-grid">
        {health_cards_html}
      </div>
      <div class="kpi-strip">
        <div class="kpi-item">
          <span class="kpi-label">条目总数</span>
          <span class="kpi-num">{records_total}</span>
        </div>
        <div class="kpi-item">
          <span class="kpi-label">活跃条目数</span>
          <span class="kpi-num">{records_active}</span>
        </div>
        <div class="kpi-item">
          <span class="kpi-label">被标记占比</span>
          <span class="kpi-num">{_esc(flagged_ratio)}</span>
        </div>
      </div>
    </section>

    <section class="panel">
      <h2 class="panel-title">发现汇总表</h2>
      {summary_html}
    </section>

    <section class="panel">
      <h2 class="panel-title">问题明细（{len(finding_list)} 项）</h2>
      <div class="findings-list">
        {findings_html}
      </div>
    </section>

    {records_html}

    <footer class="footer">
      Generated by Memopsy · 离线静态体检报告（所有用户内容均已 HTML 转义）
    </footer>
  </main>
<script>
(function () {{
  var btn = document.getElementById("redactToggle");
  if (!btn) return;
  var redacted = false;
  var nodes = document.querySelectorAll(".redactable");

  function maskSensitive(text) {{
    return text
      .replace(/(?:QQ|qq|扣扣)\\s*[:：#\\-]?\\s*[1-9]\\d{{4,10}}\\b/g, "QQ:***")
      .replace(/\\d{{4,}}/g, "***");
  }}

  btn.addEventListener("click", function () {{
    redacted = !redacted;
    for (var i = 0; i < nodes.length; i++) {{
      var el = nodes[i];
      if (el.dataset.raw === undefined) {{
        el.dataset.raw = el.textContent;
      }}
      el.textContent = redacted ? maskSensitive(el.dataset.raw) : el.dataset.raw;
    }}
    btn.classList.toggle("active", redacted);
    btn.setAttribute("aria-pressed", String(redacted));
    btn.textContent = redacted ? "一键脱敏：已开启（点击恢复）" : "一键脱敏：已关闭";
  }});
}})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    from dataclasses import dataclass

    @dataclass
    class _DemoRecord:
        uid: str
        content: str
        kind: str
        status: str
        created_at: datetime | None
        importance: float | None

    @dataclass
    class _DemoFinding:
        detector: str
        category: str
        severity: str
        uids: tuple[str, ...]
        title: str
        evidence: tuple[str, ...]
        suggested_action: str
        confidence: float

    demo_records = [
        _DemoRecord(
            uid="mem_001",
            content="用户常用联系 QQ: 100861234，备用手机号 13800138000，偏好简洁回复。",
            kind="profile",
            status="active",
            created_at=datetime(2026, 11, 2, 14, 30),
            importance=0.92,
        ),
        _DemoRecord(
            uid="mem_002",
            content="用户居住在上海浦东新区，不吃香菜。",
            kind="fact",
            status="active",
            created_at=datetime(2026, 11, 10, 9, 15),
            importance=0.78,
        ),
        _DemoRecord(
            uid="mem_003",
            content="用户居住在北京海淀区，订单号 202612170042。<script>alert('xss')</script>",
            kind="fact",
            status="active",
            created_at=datetime(2026, 12, 1, 20, 45),
            importance=0.81,
        ),
        _DemoRecord(
            uid="mem_004",
            content="用户不吃香菜，点外卖时提醒不要放香菜。",
            kind="preference",
            status="active",
            created_at=datetime(2026, 12, 5, 12, 0),
            importance=0.65,
        ),
        _DemoRecord(
            uid="mem_005",
            content="2025年临时测试账号密码 952700，已归档。",
            kind="note",
            status="archived",
            created_at=None,
            importance=None,
        ),
    ]

    demo_findings = [
        _DemoFinding(
            detector="pii_leak_detector",
            category="隐私敏感信息",
            severity="high",
            uids=("mem_001",),
            title="记忆中疑似包含明文 QQ 号与手机号",
            evidence=("用户常用联系 QQ: 100861234，备用手机号 13800138000",),
            suggested_action="脱敏或删除个人联系方式",
            confidence=0.96,
        ),
        _DemoFinding(
            detector="fact_conflict_detector",
            category="事实冲突",
            severity="medium",
            uids=("mem_002", "mem_003"),
            title="用户常住城市存在前后矛盾",
            evidence=(
                "mem_002: 用户居住在上海浦东新区",
                "mem_003: 用户居住在北京海淀区，订单号 202612170042。<script>alert('xss')</script>",
            ),
            suggested_action="保留最新事实并将旧条目归档",
            confidence=0.88,
        ),
        _DemoFinding(
            detector="semantic_dedup_detector",
            category="冗余重复",
            severity="low",
            uids=("mem_002", "mem_004"),
            title="饮食偏好“不吃香菜”被重复记录",
            evidence=("mem_002: 不吃香菜", "mem_004: 用户不吃香菜，点外卖时提醒不要放香菜"),
            suggested_action="合并相似偏好条目",
            confidence=0.82,
        ),
        _DemoFinding(
            detector="metadata_audit_detector",
            category="元数据缺失",
            severity="info",
            uids=("mem_005",),
            title="归档条目缺少创建时间与重要度字段",
            evidence=("mem_005: 2025年临时测试账号密码 952700，已归档。",),
            suggested_action="补齐元数据或定期清理归档",
            confidence=0.75,
        ),
    ]

    demo_scores = {
        "records_total": len(demo_records),
        "records_active": sum(1 for r in demo_records if r.status == "active"),
        "flagged_ratio": 0.8,
        "purity": 0.74,
        "dedup": 0.86,
        "consistency": 0.68,
    }

    html_output = render_html(
        records=demo_records,
        findings=demo_findings,
        scores=demo_scores,
        source="demo_memory_store.sqlite",
    )
    out_path = Path(__file__).resolve().parent / "demo.html"
    out_path.write_text(html_output, encoding="utf-8")
    print(str(out_path))
