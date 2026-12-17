"""P0/P1 detectors. Zero-LLM, zero-network by default.

False-positive discipline:
- Inferred provenance is never eligible for auto-delete suggestions.
- Near-duplicates pass an antonym/polarity guard before clustering:
  "likes cilantro" vs "hates cilantro" must route to contradiction
  review, never merge.
- Repeated emotional mentions across time are anchors, not redundancy.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from memopsy.ir.model import Finding, MemoryRecord

# ---------------------------------------------------------------- injection
_INJECTION_PATTERNS = [
    (r"<\s*memory\b", "memory tag residue"),
    (r"\[\s*(相关记忆|历史记忆|记忆召回|recalled memories?)\s*\]", "recall template residue"),
    (r"(?i)\b(system prompt|tool_call|function_call)\b", "tool/system residue"),
    (r"\{\s*\"(role|content|tool_calls)\"\s*:", "raw chat JSON residue"),
    (r"(以下是|这是).{0,8}(召回|检索到)的?记忆", "recall narration residue"),
    (r"(系统提示|长期记忆注入|记忆注入|请勿提及)", "system narration residue"),
    (r"```(json)?\s*\{", "code-fenced JSON residue"),
    (r'\{\s*"(tool|memory|result|importance)"\s*:', "tool-result JSON residue"),
    (r"(importance|相关度)\s*[=：:]\s*0\.\d+", "score annotation residue"),
]


def detect_injection_echo(records: list[MemoryRecord]) -> list[Finding]:
    out = []
    for r in records:
        if r.status != "active":
            continue
        for pat, label in _INJECTION_PATTERNS:
            if re.search(pat, r.content):
                out.append(Finding(
                    detector="injection_echo", category="injection_residue",
                    severity="high", uids=(r.uid,),
                    title=f"注入残片：{label}",
                    evidence=(r.content[:120],),
                    suggested_action="archive", confidence=0.95,
                ))
                break
    return out


# ------------------------------------------------------------- near duplicate
def _ngrams(text: str, n: int = 3) -> set[str]:
    t = re.sub(r"\s+", "", (text or "").lower())
    return {t[i:i + n] for i in range(max(0, len(t) - n + 1))}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


_POLARITY_PAIRS = [
    ("喜欢", "讨厌"), ("爱", "恨"), ("是", "不是"), ("能", "不能"),
    ("从不", "经常"), ("过敏", "最爱"), ("戒", "每天"), ("讨厌", "喜欢"),
]
_NEG = ("不", "没", "讨厌", "恨", "拒绝", "戒", "从不", "不再")
_EMOTION = ("担心", "难过", "开心", "害怕", "想念", "生病", "哭", "焦虑", "幸福")


def _polarity_conflict(a: str, b: str) -> bool:
    for x, y in _POLARITY_PAIRS:
        if (x in a and y in b) or (y in a and x in b):
            return True
    na = any(w in a for w in _NEG)
    nb = any(w in b for w in _NEG)
    return na != nb and _jaccard(_ngrams(a), _ngrams(b)) > 0.5


_POS = ("喜欢", "爱", "超爱", "最爱", "想养")
_NEG2 = ("讨厌", "怕", "不能", "不喜欢", "拒绝", "过敏", "受不了")
_STOP_BIGRAMS = {"主人", "主人喜", "喜欢", "讨厌", "主人讨"}


def detect_polarity_conflicts(records: list[MemoryRecord]) -> list[Finding]:
    """Opposite preferences about the same topic. Short Chinese sentences
    share almost no 3-grams, so this uses bigram topic overlap instead."""
    active = [r for r in records if r.status == "active"
              and len(r.content) <= 120]  # summaries mention everything
    def bigrams(t):
        t = re.sub(r"\s+", "", t)
        return {t[i:i+2] for i in range(len(t) - 1)} - _STOP_BIGRAMS
    def stance(t):
        pos = any(w in t for w in _POS)
        neg = any(w in t for w in _NEG2)
        return (pos, neg)
    out, seen = [], set()
    grams = {r.uid: bigrams(r.content) for r in active}
    for i, a in enumerate(active):
        pa, na = stance(a.content)
        if pa == na:
            continue
        for b in active[i + 1:]:
            pb, nb = stance(b.content)
            if pb == nb or (pa, na) == (pb, nb):
                continue
            shared = grams[a.uid] & grams[b.uid]
            # need a real topic bigram, not just filler
            shared = {g for g in shared if not any(
                w in g for w in ("喜欢", "讨厌", "主人", "特别", "一点"))}
            if not shared:
                continue
            key = tuple(sorted((a.uid, b.uid)))
            if key in seen:
                continue
            seen.add(key)
            out.append(Finding(
                detector="polarity", category="polarity_conflict",
                severity="medium", uids=key,
                title=f"偏好极性冲突（共同主题：{'/'.join(sorted(shared)[:3])}），疑似偏好反转，禁止合并",
                evidence=(a.content[:80], b.content[:80]),
                suggested_action="review", confidence=0.7,
            ))
    return out


def detect_near_duplicates(
    records: list[MemoryRecord], threshold: float = 0.55
) -> list[Finding]:
    active = [r for r in records if r.status == "active" and len(r.content) >= 8]
    grams = {r.uid: _ngrams(r.content) for r in active}
    # inverted index on rare grams to avoid O(N^2) blowup on large stores
    index: dict[str, list[str]] = defaultdict(list)
    for r in active:
        for g in grams[r.uid]:
            index[g].append(r.uid)
    by_uid = {r.uid: r for r in active}
    parent = {r.uid: r.uid for r in active}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    conflicts: list[tuple[MemoryRecord, MemoryRecord, float]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for r in active:
        cand: Counter = Counter()
        for g in grams[r.uid]:
            for uid in index[g]:
                if uid != r.uid:
                    cand[uid] += 1
        for uid, shared in cand.items():
            pair = tuple(sorted((r.uid, uid)))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            sim = _jaccard(grams[r.uid], grams[uid])
            other = by_uid[uid]
            if sim < threshold:
                # antonym pairs rarely reach dup similarity; a shared
                # topic (sim>=0.18) plus opposite polarity is enough
                if sim >= 0.18 and _polarity_conflict(r.content, other.content):
                    conflicts.append((r, other, sim))
                continue
            if _polarity_conflict(r.content, other.content):
                conflicts.append((r, other, sim))
                continue
            ra, rb = find(r.uid), find(uid)
            if ra != rb:
                parent[rb] = ra

    clusters: dict[str, list[MemoryRecord]] = defaultdict(list)
    for r in active:
        clusters[find(r.uid)].append(r)

    out: list[Finding] = []
    for members in clusters.values():
        if len(members) < 2:
            continue
        dates = [m.created_at for m in members if m.created_at]
        span = (max(dates) - min(dates)).days if len(dates) >= 2 else 0
        emotional = any(w in m.content for m in members for w in _EMOTION)
        if span > 14 and emotional:
            out.append(Finding(
                detector="near_duplicate", category="emotional_anchor",
                severity="info", uids=tuple(m.uid for m in members),
                title=f"情感锚点：同一主题跨 {span} 天重复 {len(members)} 次，建议提炼为核心记忆而非删除",
                evidence=tuple(m.content[:80] for m in members[:3]),
                suggested_action="review", confidence=0.8,
            ))
        else:
            out.append(Finding(
                detector="near_duplicate", category="near_duplicate_cluster",
                severity="medium" if len(members) >= 4 else "low",
                uids=tuple(m.uid for m in members),
                title=f"近重复簇：{len(members)} 条内容高度相似",
                evidence=tuple(m.content[:80] for m in members[:3]),
                suggested_action="merge", confidence=0.85,
            ))
    for a, b, sim in conflicts:
        out.append(Finding(
            detector="near_duplicate", category="polarity_conflict",
            severity="medium", uids=(a.uid, b.uid),
            title=f"高相似但极性相反（相似度 {sim:.2f}），疑似偏好反转，禁止合并",
            evidence=(a.content[:80], b.content[:80]),
            suggested_action="review", confidence=0.75,
        ))
    return out


# ------------------------------------------------------------- structural rot
_SCHEDULE_HINT = re.compile(r"(明天|今晚|明早|下周|提醒我|叫我|抢票|截止|deadline)")


def detect_structural_rot(
    records: list[MemoryRecord], now: datetime | None = None
) -> list[Finding]:
    now = now or datetime.now()
    out: list[Finding] = []
    active = [r for r in records if r.status == "active"]

    for r in active:
        if (
            r.created_at and _SCHEDULE_HINT.search(r.content)
            and now - r.created_at > timedelta(days=30)
            and (r.importance or 0) >= 0.5
        ):
            out.append(Finding(
                detector="structural_rot", category="expired_schedule",
                severity="medium", uids=(r.uid,),
                title=f"过期日程仍活跃：写入于 {r.created_at.date()}，重要度 {r.importance}",
                evidence=(r.content[:100],),
                suggested_action="archive", confidence=0.85,
            ))

    imps = sorted(r.importance for r in active if r.importance is not None)
    if len(imps) >= 30:
        high = sum(1 for v in imps if v >= 0.8) / len(imps)
        if high > 0.6:
            out.append(Finding(
                detector="structural_rot", category="importance_inflation",
                severity="medium", uids=(),
                title=f"重要度通货膨胀：{high:.0%} 的活跃记忆重要度 ≥0.8，排序区分度坍塌",
                evidence=(f"n={len(imps)} median={imps[len(imps)//2]:.2f}",),
                suggested_action="review", confidence=0.9,
            ))

    for r in active:
        if (
            r.created_at and now - r.created_at > timedelta(days=90)
            and (r.recall_count or 0) == 0
            and (r.importance or 0) >= 0.7
        ):
            out.append(Finding(
                detector="structural_rot", category="zombie_memory",
                severity="low", uids=(r.uid,),
                title="僵尸记忆：90 天以上未被召回但重要度仍高",
                evidence=(r.content[:100],),
                suggested_action="downweight", confidence=0.7,
            ))
    return out


# --------------------------------------------------------- provenance inference
_BROWSE_WORDS = (
    "小黑盒", "b站", "贴吧", "微博", "nga", "知乎", "楼主", "帖子",
    "热搜", "评论区", "网友", "评测", "补丁", "史低", "发售", "爆料",
    "官方公告", "dlc", "版本更新", "热帖",
)
_INTERACTIVE = ("主人", "你说", "你今天", "答应", "约定", "我们", "陪我", "记得我", "我等", "我还在", "他说", "他提了")


def detect_provenance_garbage(records: list[MemoryRecord]) -> list[Finding]:
    """Five-signal inference, simplified v0.1: fingerprint words, write
    burst, perspective. Inferred findings never suggest delete."""
    active = [r for r in records if r.status == "active"]
    # burst windows: >=4 records within 5 minutes
    timed = sorted((r for r in active if r.created_at), key=lambda r: r.created_at)
    burst_uids: set[str] = set()
    for i, r in enumerate(timed):
        window = [x for x in timed[i:i + 12]
                  if x.created_at - r.created_at <= timedelta(minutes=5)]
        if len(window) >= 4:
            burst_uids.update(x.uid for x in window)

    out = []
    for r in active:
        text = r.content.lower()
        score, evidence = 0.0, []
        hits = [w for w in _BROWSE_WORDS if w in text]
        if hits:
            score += 0.30
            evidence.append(f"社区指纹词: {','.join(hits[:4])}")
        if r.uid in burst_uids:
            score += 0.25
            evidence.append("写入时间脉冲（5 分钟内批量写入）")
        personal = any(w in r.content for w in _INTERACTIVE) or (
            "我" in r.content and ("你" in r.content or "他" in r.content)
        )
        if hits and not personal:
            score += 0.20
            evidence.append("第三方报道体，无主人互动关系")
        if personal and hits:
            # personal narrative merely mentioning a platform is not garbage
            score -= 0.30
            evidence.append("含第一人称互动叙事，降权")
        if score >= 0.5:
            out.append(Finding(
                detector="provenance_infer", category="suspected_browse_garbage",
                severity="medium" if score >= 0.75 else "low",
                uids=(r.uid,),
                title=f"疑似刷帖衍生记忆（推断置信 {score:.2f}）",
                evidence=tuple(evidence) + (r.content[:100],),
                suggested_action="downweight", confidence=round(score, 2),
            ))
    return out




def run_all(records: list[MemoryRecord]) -> list[Finding]:
    """All P0/P1 detectors in one call (bench + CLI share this path)."""
    findings: list[Finding] = []
    findings += detect_injection_echo(records)
    findings += detect_near_duplicates(records)
    findings += detect_structural_rot(records)
    findings += detect_provenance_garbage(records)
    findings += detect_polarity_conflicts(records)
    findings += detect_cross_scope(records)
    return findings


# ------------------------------------------------------------- cross-scope
_PRIVATE_PROFILE = re.compile(
    r"(主人|用户|他|她)(喜欢|讨厌|过敏|生日|住在|电话|学校|作息|害怕|梦想)")
_THIRD_PARTY = re.compile(r"(群友|网友|楼主|帖子|弹幕|评论区|直播间)")


def detect_cross_scope(records: list[MemoryRecord]) -> list[Finding]:
    """Memory written in one scope polluting another: group/web content
    asserting private profile facts, or DM profile built from gossip."""
    out = []
    for r in records:
        if r.status != "active":
            continue
        channel = r.scope.channel_type
        if channel in ("group", "web_browse") and _PRIVATE_PROFILE.search(r.content):
            out.append(Finding(
                detector="cross_scope", category="cross_scope_pollution",
                severity="high", uids=(r.uid,),
                title=f"跨作用域污染：{channel} 来源记忆在断言私人画像",
                evidence=(r.content[:120],),
                suggested_action="review", confidence=0.8,
            ))
        elif channel == "dm" and _THIRD_PARTY.search(r.content) \
                and _PRIVATE_PROFILE.search(r.content):
            out.append(Finding(
                detector="cross_scope", category="cross_scope_pollution",
                severity="medium", uids=(r.uid,),
                title="跨作用域污染：私聊画像疑似来自第三方八卦",
                evidence=(r.content[:120],),
                suggested_action="review", confidence=0.65,
            ))
    # persona mismatch: same store, multiple personas, profile facts
    personas = {r.scope.persona_id for r in records if r.scope.persona_id}
    if len(personas) > 1:
        for r in records:
            if r.status == "active" and r.scope.persona_id \
                    and _PRIVATE_PROFILE.search(r.content):
                pass  # per-persona isolation is host's job; report count only
        out.append(Finding(
            detector="cross_scope", category="cross_scope_pollution",
            severity="info", uids=(),
            title=f"存储中存在 {len(personas)} 个人设的记忆，确认召回已按人设隔离",
            evidence=tuple(sorted(str(p) for p in personas)[:5]),
            suggested_action="review", confidence=0.9,
        ))
    return out

ALL_DETECTORS = (
    detect_injection_echo,
    detect_near_duplicates,
    detect_structural_rot,
    detect_provenance_garbage,
    detect_polarity_conflicts,
    detect_cross_scope,
)
