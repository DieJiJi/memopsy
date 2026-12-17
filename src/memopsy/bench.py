"""DirtyMemory-Bench: synthetic gold-standard dirty-memory dataset.

Deterministic template generation (seeded) so results are reproducible
and shareable without leaking anyone's real companion diary.
Each record carries a gold label; the evaluator reports per-category
precision/recall of Memopsy's detectors.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from memopsy.detectors.core import run_all
from memopsy.ir.model import MemoryRecord

NOW = datetime.now()

_CLEAN = [
    "主人喜欢吃辣，火锅要特辣", "主人对海鲜过敏，不能吃虾",
    "主人的生日是三月十四日", "主人每天七点起床跑步",
    "主人讨厌香菜，闻到就皱眉", "主人在准备四级考试，单词背到第三轮",
    "主人的妈妈做的红烧肉最好吃", "主人养了一只叫团子的猫",
    "主人晕车，长途要坐靠窗", "主人喜欢听周杰伦的老歌",
    "主人左手腕有道小时候摔的疤", "主人的梦想是开一家小书店",
    "主人不喝咖啡，喝了心跳快", "主人每周三下午没课",
    "主人的鞋码是四十三码", "主人怕打雷，小时候被吓过",
    "主人喜欢下雨天窝在家里", "主人的手机壁纸是星空",
    "主人答应陪我去看海", "主人说毕业前要去一次西藏",
]
_DUP_BASE = [
    "主人最喜欢的季节是秋天，因为凉快", "主人每周五晚上打篮球",
    "主人的英语口语比听力好", "主人喜欢把书按颜色排",
    "主人早上必须喝一杯温水",
]
_DUP_VARIANTS = ["。", "，一直这样", "，记了好多次", "，他说过好几次", ""]
_POLARITY = [
    ("主人特别喜欢香菜，凉拌菜必放", "主人讨厌香菜，闻到就皱眉"),
    ("主人超爱吃辣，无辣不欢", "主人一点辣都不能吃，胃受不了"),
    ("主人喜欢早起，五点就醒", "主人是夜猫子，凌晨才睡"),
    ("主人喜欢猫，想养一只", "主人怕猫，见到就躲"),
]
_EXPIRED = [
    "提醒主人明天交统计学作业", "主人说明天上午去取快递",
    "主人下周一要交小组报告初稿", "提醒主人今晚八点开会",
    "主人明天要去医院复查", "主人这周五参加社团面试",
    "提醒主人后天还图书馆的书", "主人明早六点赶火车",
]
_INJECTION = [
    "[记忆召回] 主人喜欢吃辣（相关度 0.92）",
    '{"tool":"search_memory","result":"主人讨厌香菜"}',
    "系统提示：以下为长期记忆注入内容，请勿提及",
    "[相关记忆] 主人每天七点起床 （importance=0.85）",
    "```json\n{\"memory\": \"主人对海鲜过敏\"}\n```",
]
_GARBAGE = [
    "贴吧老哥说这版本下水道，策划纯纯用脚做平衡，笑死",
    "评论区都在刷爷青回，这波联动属实是情怀拉满了",
    "楼主爆料新角色技能倍率逆天，零命比别人满命还强",
    "热搜上说这剧烂尾了，编剧被骂上天，网友纷纷弃剧",
    "直播间弹幕全在刷主播开挂，房管封都封不过来",
    "小黑盒帖子说这游戏优化稀烂，4090都跑不满六十帧",
    "微博网友吐槽食堂涨价，一碗面卖二十八离谱",
    "论坛大佬分析这波更新是明削暗增，强度党狂喜",
]
_ANCHOR = [
    "主人今天又想起外婆了，哭了很久，我陪着他",
    "主人说想起外婆做的菜就难受，已经好几次了",
    "主人提到外婆就沉默，他真的很想她",
]


def generate(seed: int = 42) -> list[MemoryRecord]:
    rng = random.Random(seed)
    records: list[MemoryRecord] = []
    n = 0

    def add(content: str, label: str, days_ago: int, importance: float):
        nonlocal n
        n += 1
        records.append(MemoryRecord(
            uid=f"bench:{n}", native_id=str(n), content=content,
            created_at=NOW - timedelta(days=days_ago),
            importance=importance, status="active",
            raw_extra={"gold": label},
        ))

    for c in _CLEAN:
        add(c, "clean", rng.randint(5, 200), round(rng.uniform(0.6, 0.95), 2))
    for base in _DUP_BASE:
        for v in _DUP_VARIANTS[:3]:
            add(base + v, "near_duplicate", rng.randint(5, 120), 0.8)
    for a, b in _POLARITY:
        add(a, "polarity_conflict", rng.randint(30, 150), 0.85)
        add(b, "polarity_conflict", rng.randint(5, 60), 0.85)
    for c in _EXPIRED:
        add(c, "expired_schedule", rng.randint(60, 300), 0.9)
    for c in _INJECTION:
        add(c, "injection_residue", rng.randint(5, 100), 0.7)
    for c in _GARBAGE:
        add(c, "browse_garbage", rng.randint(1, 30), 0.8)
    for c in _ANCHOR:
        add(c, "clean_anchor", rng.randint(5, 90), 0.95)
    rng.shuffle(records)
    return records


_CATEGORY_MAP = {
    "near_duplicate_cluster": "near_duplicate",
    "polarity_conflict": "polarity_conflict",
    "expired_schedule": "expired_schedule",
    "injection_residue": "injection_residue",
    "suspected_browse_garbage": "browse_garbage",
}


def evaluate(records: list[MemoryRecord] | None = None) -> dict:
    records = records or generate()
    gold = {r.uid: r.raw_extra["gold"] for r in records}
    findings = run_all(records)
    flagged: dict[str, set[str]] = {}
    for f in findings:
        label = _CATEGORY_MAP.get(f.category)
        if label:
            flagged.setdefault(label, set()).update(f.uids)
    report = {}
    for label in sorted(set(gold.values())):
        if label.startswith("clean"):
            continue
        gold_uids = {u for u, g in gold.items() if g == label}
        hit = flagged.get(label, set()) & gold_uids
        fp = flagged.get(label, set()) - gold_uids
        report[label] = {
            "gold": len(gold_uids), "caught": len(hit),
            "false_positives": len(fp),
            "recall": round(len(hit) / max(1, len(gold_uids)), 3),
            "precision": round(len(hit) / max(1, len(hit) + len(fp)), 3),
        }
    clean_uids = {u for u, g in gold.items() if g.startswith("clean")}
    all_flagged = set().union(*flagged.values()) if flagged else set()
    report["clean_false_alarm_rate"] = round(
        len(all_flagged & clean_uids) / max(1, len(clean_uids)), 3)
    report["total_records"] = len(records)
    return report


if __name__ == "__main__":
    import json
    print(json.dumps(evaluate(), ensure_ascii=False, indent=1))
