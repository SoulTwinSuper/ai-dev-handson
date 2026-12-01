"""テスト仕様書（自動生成）が、最新であること。機能要件に、「テストなし」が、ないこと。"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "docs" / "test" / "テスト仕様書.md"


def generator():
    spec = importlib.util.spec_from_file_location("gen_test_spec", ROOT / "scripts" / "gen_test_spec.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_test_specification_is_up_to_date():
    assert SPEC.read_text(encoding="utf-8") == generator().render().replace("\r\n", "\n"), (
        "テスト仕様書が、古い。python scripts/gen_test_spec.py を実行する"
    )


def test_no_requirement_is_left_without_tests_or_a_stated_reason():
    lines = SPEC.read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.startswith(("| REQ-", "| NFR-"))]
    bad = [row.split("|")[1].strip() for row in rows if "**テストなし**" in row or "要確認" in row]
    assert not bad, f"テストが、ない・足りない要件: {bad}"
