"""要件定義書の要件 ID を読み、追跡表（docs/requirements/traceability.md）を作る・更新する。

- 新しい要件 ID の行を、追加する（既存の行は、変更しない）。
- 「設計」の列は、概念設計（docs/concept/）が参照している要件 ID から、自動で更新する
  （空、または「概念:」で始まる時だけ。手で書いた内容は、守る）。
標準ライブラリだけで動く。
使い方: python scripts/gen_traceability.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "requirements" / "要件定義書.md"
DST = ROOT / "docs" / "requirements" / "traceability.md"
CONCEPT = ROOT / "docs" / "concept"
ID_RE = re.compile(r"\b(?:REQ|NFR)-[A-Z]+-\d{3}\b")
HEAD = "| 要件 ID | 要件名 | 優先度 | 設計 | 実装 | テスト |\n|---|---|---|---|---|---|\n"
BLOCK = r"^#### ((?:REQ|NFR)-[A-Z]+-\d{3}) (.+?)\n(.*?)(?=^#### |^## |\Z)"


def parse(text: str):
    items = []
    for m in re.finditer(BLOCK, text, re.S | re.M):
        pri = re.search(r"^- 優先度: (\w+)", m.group(3), re.M)
        items.append((m.group(1), m.group(2).strip(), pri.group(1) if pri else "?"))
    return items


def concept_refs() -> dict[str, list[str]]:
    """概念設計の文書が、どの要件 ID を参照しているか（ID → 文書名の一覧）。"""
    refs: dict[str, list[str]] = {}
    if not CONCEPT.exists():
        return refs
    for p in sorted(CONCEPT.glob("*.md")):
        if p.name in ("README.md", "用語集.md"):
            continue
        for rid in set(ID_RE.findall(p.read_text(encoding="utf-8"))):
            refs.setdefault(rid, []).append(p.stem)
    return refs


def refresh_design_column(text: str, refs: dict[str, list[str]]) -> str:
    """設計の列を、概念設計の参照から更新する（空、または「概念:」で始まる時だけ）。"""
    out = []
    for line in text.split("\n"):
        m = re.match(r"^\| ((?:REQ|NFR)-[A-Z]+-\d{3}) \|", line)
        if m:
            cells = line.split("|")
            design = cells[4].strip()
            if design == "" or design.startswith("概念:"):
                names = refs.get(m.group(1), [])
                cells[4] = " 概念: " + "、".join(names) + " " if names else " "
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
    DST.write_text(refresh_design_column(body, concept_refs()), encoding="utf-8")
    print(f"要件 {len(items)} 件、追加 {len(rows)} 件")


if __name__ == "__main__":
    main()
