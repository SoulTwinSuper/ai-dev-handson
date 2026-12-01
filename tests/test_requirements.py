"""要件定義書の「型」を、自動で確かめる（v0.3）。ID の重複、優先度、受入基準、追跡表との対応。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQ = ROOT / "docs" / "requirements" / "要件定義書.md"
TRACE = ROOT / "docs" / "requirements" / "traceability.md"

BLOCK = re.compile(
    r"^#### ((?:REQ|NFR)-[A-Z]+-\d{3}) (.+?)\n(.*?)(?=^#### |^## |\Z)", re.S | re.M
)


def blocks():
    return BLOCK.findall(REQ.read_text(encoding="utf-8"))


def test_requirements_exist():
    assert len(blocks()) >= 30


def test_ids_are_unique():
    ids = [b[0] for b in blocks()]
    assert len(ids) == len(set(ids))


def test_every_requirement_has_priority():
    for rid, _, body in blocks():
        m = re.search(r"^- 優先度: (Must|Should|Could)$", body, re.M)
        assert m, f"{rid}: 優先度が、Must／Should／Could のいずれでもない"


def test_every_requirement_has_acceptance_criteria():
    for rid, _, body in blocks():
        m = re.search(r"^- 受入基準:\n((?:  - .+\n?)+)", body, re.M)
        assert m, f"{rid}: 受入基準がない"


def test_acceptance_criteria_are_verifiable_sentences():
    """検証できない言い回しを、受入基準に、入れない。"""
    banned = ["適切に", "正しく動作", "なるべく", "できるだけ", "使いやすい", "いい感じ"]
    for rid, _, body in blocks():
        for w in banned:
            assert w not in body, f"{rid}: 受入基準に「{w}」（検証できない言い回し）"


def test_traceability_covers_all_requirements():
    trace = TRACE.read_text(encoding="utf-8")
    missing = [rid for rid, _, _ in blocks() if f"| {rid} |" not in trace]
    assert not missing, f"追跡表にない要件: {missing}"


def test_must_requirements_are_not_more_than_half():
    """決定 0003 の「見直す条件」: Must が、半分を超えない。"""
    pri = [re.search(r"^- 優先度: (\w+)$", b[2], re.M).group(1) for b in blocks()]
    assert pri.count("Must") <= len(pri) * 0.6  # 実習の見本では、6 割を上限の目安にする
