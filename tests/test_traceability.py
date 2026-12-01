"""追跡表: 要件 → 設計 → 実装 → テスト。機能要件（REQ-）は、全て、実装とテストの列が、埋まっている。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "docs" / "requirements" / "traceability.md"


def rows():
    for line in TABLE.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 6 and re.match(r"(REQ|NFR)-", cells[0]):
            yield dict(zip(("id", "name", "priority", "design", "impl", "test"), cells, strict=True))


def test_every_functional_requirement_has_implementation_and_tests():
    missing = [r["id"] for r in rows() if r["id"].startswith("REQ-") and not (r["impl"] and r["test"])]
    assert not missing, f"実装またはテストが、追跡表にない: {missing}"


def test_every_non_functional_requirement_has_an_entry_or_a_planned_volume():
    """非機能要件は、実装・テストがあるか、「未対応（どの巻で扱うか）」と、明記されている。"""
    missing = [r["id"] for r in rows() if r["id"].startswith("NFR-") and not (r["impl"] and r["test"])]
    assert not missing, f"空欄の非機能要件: {missing}"


def test_traceability_table_is_up_to_date():
    """`python scripts/gen_traceability.py` を実行し忘れていない（実行すると、差分が出る状態ではない）。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("gen_traceability", ROOT / "scripts" / "gen_traceability.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    text = TABLE.read_text(encoding="utf-8")
    refreshed = mod.refresh_design_column(text, mod.design_refs())
    refreshed = mod.refresh_column(refreshed, 4, mod.implementation_refs())
    refreshed = mod.refresh_column(refreshed, 5, mod.test_refs())
    assert refreshed == text, "追跡表が、古い。python scripts/gen_traceability.py を実行する"
