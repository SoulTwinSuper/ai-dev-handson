"""テスト仕様書（docs/test/テスト仕様書.md）を、要件定義書の受入基準と、テストのコードから、自動で作る。

- 要件ごとに、受入基準（「〜のとき、〜になる」）を、並べる。
- テストの関数は、節の見出しコメント（`# --- REQ-… ---`）と、関数の説明文（docstring）の要件 ID で、要件に結ぶ。
- 受入基準の数と、結ばれたテストの数を、並べて示す（テストが、基準より少ない要件は、「要確認」）。

標準ライブラリだけで動く。使い方: python scripts/gen_test_spec.py
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "requirements" / "要件定義書.md"
DST = ROOT / "docs" / "test" / "テスト仕様書.md"
TESTS = ROOT / "tests"
ID_RE = re.compile(r"\b(?:REQ|NFR)-[A-Z]+-\d{3}\b")
SKIP = {"test_requirements.py", "test_concept.py", "test_basic_design.py", "test_detail_design.py", "test_records.py"}
BLOCK = r"^#### ((?:REQ|NFR)-[A-Z]+-\d{3}) (.+?)\n(.*?)(?=^#### |^## |^### |\Z)"


def requirements() -> list[tuple[str, str, str, list[str]]]:
    text = SRC.read_text(encoding="utf-8")
    out = []
    for m in re.finditer(BLOCK, text, re.S | re.M):
        body = m.group(3)
        priority = re.search(r"^- 優先度: (\w+)", body, re.M)
        criteria_part = body.split("- 受入基準:")[1] if "- 受入基準:" in body else ""
        criteria = [c.strip() for c in re.findall(r"^  - (.+)$", criteria_part, re.M)]
        out.append((m.group(1), m.group(2).strip(), priority.group(1) if priority else "?", criteria))
    return out


def tests_by_requirement() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in sorted(TESTS.glob("test_*.py")):
        if path.name in SKIP:
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        module_ids = set(ID_RE.findall(ast.get_docstring(tree) or ""))  # 見出しも、説明文も、ない関数には、これを使う
        section: dict[int, set[str]] = {}
        current: set[str] = set()
        for number, line in enumerate(source.splitlines(), 1):
            if line.startswith("# ---"):
                current = set(ID_RE.findall(line))
            section[number] = set(current)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                ids = section.get(node.lineno, set()) | set(ID_RE.findall(ast.get_docstring(node) or ""))
                ids = ids or module_ids
                for rid in ids:
                    found.setdefault(rid, []).append(f"{path.name}::{node.name}")
    return found


def traceability_test_cells() -> dict[str, str]:
    """追跡表の「テスト」の列（手で書いた、「未対応（どの巻で扱うか）」など）。"""
    path = ROOT / "docs" / "requirements" / "traceability.md"
    cells = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(parts) == 6 and ID_RE.fullmatch(parts[0]):
            cells[parts[0]] = parts[5]
    return cells


def render() -> str:
    tests = tests_by_requirement()
    planned = traceability_test_cells()
    lines = [
        "# テスト仕様書（自動生成）",
        "",
        "要件定義書の**受入基準**と、テストのコードから、`python scripts/gen_test_spec.py` で作る。**手で書かない。**",
        "要件に結ぶ方法は、テストの節の見出し（`# --- REQ-… ---`）と、関数の説明文の、要件 ID。",
        "",
        "| 要件 ID | 要件名 | 優先度 | 受入基準の数 | テストの数 | 判定 |",
        "|---|---|---|---|---|---|",
    ]
    reqs = requirements()
    for rid, name, priority, criteria in reqs:
        n = len(tests.get(rid, []))
        if not criteria:
            judge = "基準なし"
        elif n == 0 and planned.get(rid, "").startswith(("未対応", "未実施", "CI 自体")):
            judge = f"別の巻で扱う（{planned[rid]}）"
        elif n == 0:
            judge = "**テストなし**"
        elif n < len(criteria):
            judge = "要確認（基準より、テストが少ない）"
        else:
            judge = "○"
        lines.append(f"| {rid} | {name} | {priority} | {len(criteria)} | {n} | {judge} |")
    lines.append("")
    for rid, name, priority, criteria in reqs:
        lines += [f"## {rid} {name}（{priority}）", ""]
        lines += ["**受入基準**", ""] + [f"{i}. {c}" for i, c in enumerate(criteria, 1)] + [""]
        names = tests.get(rid, [])
        lines += ["**テスト**", ""] + ([f"- `{t}`" for t in names] if names else ["- （なし。該当する巻で、扱う）"]) + [""]
    return "\n".join(lines)


def main() -> None:
    DST.parent.mkdir(parents=True, exist_ok=True)
    DST.write_bytes(render().encode("utf-8"))
    print(f"テスト仕様書を、作りました: {DST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
