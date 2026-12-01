"""概念設計の「型」を、自動で確かめる（v0.4）。用語集、禁止語、要件 ID の実在、決定の記録。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONCEPT = ROOT / "docs" / "concept"
REQ = ROOT / "docs" / "requirements" / "要件定義書.md"
DECISIONS = ROOT / "docs" / "records" / "decisions"

ID_PATTERN = re.compile(r"\b(?:REQ|NFR)-[A-Z]+-\d{3}\b|\bIF-\d{3}\b")


def glossary_rows():
    """用語集の表の、行（用語、定義、使ってはいけない言い方、コード上の名前）。"""
    text = (CONCEPT / "用語集.md").read_text(encoding="utf-8")
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and cells[0].startswith("**") and cells[0].endswith("**"):
            rows.append((cells[0].strip("*"), cells[1], cells[2], cells[3]))
    return rows


def forbidden_words():
    words = []
    for _, _, banned, _ in glossary_rows():
        if banned in ("", "—"):
            continue
        for w in banned.split("、"):
            w = re.sub(r"（.*?）", "", w).strip()
            if w:
                words.append(w)
    return words


def concept_texts_except_glossary():
    """禁止語の検査の対象: 概念設計（用語集・README を除く）・基本設計・詳細設計・要件定義書。"""
    files = [p for p in CONCEPT.glob("*.md") if p.name not in ("用語集.md", "README.md")]
    for sub in ("basic-design", "detail-design"):
        d = ROOT / "docs" / sub
        files += [p for p in d.glob("*") if p.suffix in (".md", ".yaml") and p.name != "README.md"]
    return {p.name: p.read_text(encoding="utf-8") for p in files} | {
        REQ.name: REQ.read_text(encoding="utf-8")
    }


def test_glossary_has_terms_with_definitions():
    rows = glossary_rows()
    assert len(rows) >= 15
    for term, definition, _, _ in rows:
        assert definition, f"{term}: 定義がない"


def test_glossary_terms_are_unique():
    terms = [r[0] for r in glossary_rows()]
    assert len(terms) == len(set(terms))


def test_forbidden_words_are_not_used():
    """用語集の「使ってはいけない言い方」を、要件・概念設計で使わない。"""
    words = forbidden_words()
    assert words
    for name, text in concept_texts_except_glossary().items():
        for w in words:
            assert w not in text, f"{name}: 使ってはいけない言い方「{w}」"


def test_referenced_requirement_ids_exist():
    """概念設計が参照する要件 ID は、要件定義書に、実在する。"""
    known = set(ID_PATTERN.findall(REQ.read_text(encoding="utf-8")))
    for p in CONCEPT.glob("*.md"):
        for rid in ID_PATTERN.findall(p.read_text(encoding="utf-8")):
            assert rid in known, f"{p.name}: 存在しない要件 ID {rid}"


def test_domain_model_names_are_in_glossary():
    """ドメインモデルの、コード上の名前は、用語集に、ある。"""
    glossary = (CONCEPT / "用語集.md").read_text(encoding="utf-8")
    model = (CONCEPT / "ドメインモデル.md").read_text(encoding="utf-8")
    names = re.findall(r"`([A-Z][A-Za-z]+)`", model)
    assert names
    for n in set(names):
        assert f"`{n}`" in glossary, f"用語集にない名前: {n}"


def test_referenced_decisions_exist():
    text = (CONCEPT / "アーキテクチャ方針.md").read_text(encoding="utf-8")
    nums = set(re.findall(r"decisions/(\d{4})-", text))
    assert nums
    for n in nums:
        assert list(DECISIONS.glob(f"{n}-*.md")), f"決定の記録がない: {n}"


def test_every_decision_has_options_and_revisit_condition():
    for p in DECISIONS.glob("0*.md"):
        t = p.read_text(encoding="utf-8")
        assert "選択肢" in t and "見直す条件" in t, f"{p.name}: 選択肢または見直す条件がない"


def test_every_must_requirement_is_covered_by_concept_design():
    """Must の要件は、概念設計のどこかで、参照されている（設計の抜けを、見つける）。"""
    req = REQ.read_text(encoding="utf-8")
    musts = []
    for rid, _, body in re.findall(
        r"^#### ((?:REQ|NFR)-[A-Z]+-\d{3}) (.+?)\n(.*?)(?=^#### |^## |\Z)", req, re.S | re.M
    ):
        if re.search(r"^- 優先度: Must$", body, re.M):
            musts.append(rid)
    referenced = set()
    for p in CONCEPT.glob("*.md"):
        referenced |= set(ID_PATTERN.findall(p.read_text(encoding="utf-8")))
    missing = [r for r in musts if r not in referenced]
    assert not missing, f"概念設計で参照されていない Must: {missing}"


def test_decisions_have_status_and_related_requirements():
    for p in DECISIONS.glob("0*.md"):
        t = p.read_text(encoding="utf-8")
        assert "**状態**" in t, f"{p.name}: 状態がない"
        assert "**関連する要件**" in t, f"{p.name}: 関連する要件がない"
