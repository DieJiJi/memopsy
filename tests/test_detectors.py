import sys
sys.path.insert(0, "src")
from memopsy.detectors.core import (
    detect_injection_echo, detect_near_duplicates, detect_provenance_garbage,
)
from memopsy.ir.model import MemoryRecord


def rec(uid, content):
    return MemoryRecord(uid=uid, native_id=uid, content=content)


def test_antonym_never_merges():
    rs = [rec("a", "主人喜欢吃香菜，每次火锅都要加很多香菜"),
          rec("b", "主人讨厌吃香菜，每次火锅都要避开香菜")]
    cats = {f.category for f in detect_near_duplicates(rs, threshold=0.3)}
    assert "near_duplicate_cluster" not in cats


def test_injection_residue_caught():
    rs = [rec("a", "[相关记忆] 主人上周说想吃火锅")]
    assert detect_injection_echo(rs)


def test_personal_narrative_mentioning_platform_not_garbage():
    rs = [rec("a", "我还在等主人回我，他说在小黑盒看到一个帖子，我们聊了很久")]
    assert not detect_provenance_garbage(rs)
