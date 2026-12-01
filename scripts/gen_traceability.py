"""要件定義書の要件 ID を読み、追跡表（docs/requirements/traceability.md）を作る・更新する。

- 新しい要件 ID の行を、追加する（既存の行は、変更しない）。
- 「設計」の列は、概念設計・基本設計・詳細設計が参照している
  要件 ID から、自動で更新する。空、または「概念:」「基本:」「詳細:」で始まる時だけ
  （手で書いた内容は、守る）。
標準ライブラリだけで動く。
使い方: python scripts/gen_traceability.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "requirements" / "要件定義書.md"
DST = ROOT / "docs" / "requirements" / "traceability.md"
CONCEPT = ROOT / "docs" / "concept"
BASIC = ROOT / "docs" / "basic-design"
DETAIL = ROOT / "docs" / "detail-design"
OPENAPI = BASIC / "openapi.yaml"
APP = ROOT / "app"
TESTS = ROOT / "tests"
AUTO_PREFIXES = ("概念:", "基本:", "詳細:", "API:", "コード:", "tests/")
# 文書を検査するテストは、要件の検証ではない
DOC_TESTS = (
    "test_requirements.py", "test_concept.py", "test_basic_design.py", "test_detail_design.py", "test_records.py",
)
ID_RE = re.compile(r"\b(?:REQ|NFR)-[A-Z]+-\d{3}\b")
HEAD = "| 要件 ID | 要件名 | 優先度 | 設計 | 実装 | テスト |\n|---|---|---|---|---|---|\n"
BLOCK = r"^#### ((?:REQ|NFR)-[A-Z]+-\d{3}) (.+?)\n(.*?)(?=^#### |^## |\Z)"


def parse(text: str):
    items = []
    for m in re.finditer(BLOCK, text, re.S | re.M):
        pri = re.search(r"^- 優先度: (\w+)", m.group(3), re.M)
        items.append((m.group(1), m.group(2).strip(), pri.group(1) if pri else "?"))
    return items


def refs_in(directory: Path, suffixes: tuple[str, ...]) -> dict[str, list[str]]:
    """文書が、どの要件 ID を参照しているか（ID → 文書名の一覧）。"""
    refs: dict[str, list[str]] = {}
    if not directory.exists():
        return refs
    for p in sorted(directory.glob("*")):
        if p.suffix not in suffixes or p.name in ("README.md", "用語集.md"):
            continue
        for rid in set(ID_RE.findall(p.read_text(encoding="utf-8"))):
            refs.setdefault(rid, []).append(p.stem)
    return refs


def design_refs() -> dict[str, str]:
    """設計の列の、自動生成の値。「概念: …／基本: …」の形（ID → 文字列）。"""
    concept = refs_in(CONCEPT, (".md",))
    basic = refs_in(BASIC, (".md", ".yaml"))
    detail = refs_in(DETAIL, (".md",))
    out: dict[str, str] = {}
    for rid in set(concept) | set(basic) | set(detail):
        parts = []
        if rid in concept:
            parts.append("概念: " + "、".join(concept[rid]))
        if rid in basic:
            parts.append("基本: " + "、".join(basic[rid]))
        if rid in detail:
            parts.append("詳細: " + "、".join(detail[rid]))
        out[rid] = "／".join(parts)
    return out


def operations_by_requirement() -> dict[str, list[str]]:
    """OpenAPI の x-requirements から、要件 ID → 操作（operationId）の一覧。"""
    out: dict[str, list[str]] = {}
    if not OPENAPI.exists():
        return out
    current = None
    for line in OPENAPI.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s+operationId: (\w+)", line)
        if m:
            current = m.group(1)
        m = re.match(r"\s+x-requirements: \[(.*)\]", line)
        if m and current:
            for rid in ID_RE.findall(m.group(1)):
                out.setdefault(rid, []).append(current)
    return out


def implementation_refs() -> dict[str, str]:
    """実装の列。API の操作（ルーター）と、コード中の要件 ID の参照（ID → 文字列）。"""
    router_of: dict[str, str] = {}
    for p in sorted((APP / "routers").glob("*.py")):
        for op in re.findall(r'operation_id="(\w+)"', p.read_text(encoding="utf-8")):
            router_of[op] = f"app/routers/{p.name}"
    out: dict[str, str] = {}
    for rid, ops in operations_by_requirement().items():
        files = sorted({router_of[o] for o in ops if o in router_of})
        if files:
            out[rid] = "API: " + "、".join(ops) + "（" + "、".join(files) + "）"
    in_code: dict[str, set[str]] = {}
    for p in sorted(APP.rglob("*.py")):
        for rid in set(ID_RE.findall(p.read_text(encoding="utf-8"))):
            in_code.setdefault(rid, set()).add(p.relative_to(ROOT).as_posix())
    for rid, files in in_code.items():
        extra = "コード: " + "、".join(sorted(files))
        out[rid] = f"{out[rid]}／{extra}" if rid in out else extra
    return out


def test_refs() -> dict[str, str]:
    """テストの列。要件 ID を書いているテストファイル（ID → 文字列）。"""
    found: dict[str, set[str]] = {}
    for p in sorted(TESTS.glob("test_*.py")):
        if p.name in DOC_TESTS:
            continue
        for rid in set(ID_RE.findall(p.read_text(encoding="utf-8"))):
            found.setdefault(rid, set()).add(p.name)
    return {rid: "tests/" + "、".join(sorted(names)) for rid, names in found.items()}


def refresh_column(text: str, index: int, refs: dict[str, str]) -> str:
    """列（要件 ID=0、要件名=1、優先度=2、設計=3、実装=4、テスト=5）を、自動で更新する。
    空、または自動の書式で始まる時だけ（手で書いた内容は、守る）。"""
    out = []
    for line in text.split("\n"):
        m = re.match(r"^\| ((?:REQ|NFR)-[A-Z]+-\d{3}) \|", line)
        if m:
            cells = line.split("|")
            current = cells[index + 1].strip()
            if current == "" or current.startswith(AUTO_PREFIXES):
                value = refs.get(m.group(1), "")
                cells[index + 1] = f" {value} " if value else " "
                line = "|".join(cells)
        out.append(line)
    return "\n".join(out)


def refresh_design_column(text: str, refs: dict[str, str]) -> str:
    """設計の列を、概念設計・基本設計の参照から更新する。
    空、または「概念:」「基本:」で始まる時だけ（手で書いた内容は、守る）。"""
    out = []
    for line in text.split("\n"):
        m = re.match(r"^\| ((?:REQ|NFR)-[A-Z]+-\d{3}) \|", line)
        if m:
            cells = line.split("|")
            design = cells[4].strip()
            if design == "" or design.startswith(("概念:", "基本:", "詳細:")):
                value = refs.get(m.group(1), "")
                cells[4] = f" {value} " if value else " "
                line = "|".join(cells)
        out.append(line)
    return "\n".join(out)


def main() -> None:
    items = parse(SRC.read_text(encoding="utf-8"))
    old = DST.read_text(encoding="utf-8") if DST.exists() else ""
    known = set(re.findall(r"^\| ((?:REQ|NFR)-[A-Z]+-\d{3}) ", old, re.M))
    rows = [f"| {i} | {n} | {p} | | | |" for i, n, p in items if i not in known]
    if not old:
        old = "# 追跡表（要件 → 設計 → 実装 → テスト）\n\n後の巻で、列が埋まる。\n\n" + HEAD
    body = old.rstrip("\n") + ("\n" + "\n".join(rows) if rows else "") + "\n"
    body = refresh_design_column(body, design_refs())
    body = refresh_column(body, 4, implementation_refs())
    body = refresh_column(body, 5, test_refs())
    DST.write_text(body, encoding="utf-8")
    print(f"要件 {len(items)} 件、追加 {len(rows)} 件")


if __name__ == "__main__":
    main()
