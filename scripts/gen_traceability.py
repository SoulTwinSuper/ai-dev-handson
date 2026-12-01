"""要件定義書の要件 ID を読み、追跡表（docs/requirements/traceability.md）の雛形を作る。
標準ライブラリだけで動く。既存の追跡表に、新しい ID だけを、追加する（既存の行は、変更しない）。
使い方: python scripts/gen_traceability.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "requirements" / "要件定義書.md"
DST = ROOT / "docs" / "requirements" / "traceability.md"
HEAD = "| 要件 ID | 要件名 | 優先度 | 設計 | 実装 | テスト |\n|---|---|---|---|---|---|\n"


def parse(text: str):
    items = []
    pattern = r"^#### ((?:REQ|NFR)-[A-Z]+-\d{3}) (.+?)\n(.*?)(?=^#### |^## |\Z)"
    for m in re.finditer(pattern, text, re.S | re.M):
        pri = re.search(r"^- 優先度: (\w+)", m.group(3), re.M)
        items.append((m.group(1), m.group(2).strip(), pri.group(1) if pri else "?"))
    return items


def main() -> None:
    items = parse(SRC.read_text(encoding="utf-8"))
    old = DST.read_text(encoding="utf-8") if DST.exists() else ""
    known = set(re.findall(r"^\| ((?:REQ|NFR)-[A-Z]+-\d{3}) ", old, re.M))
    rows = [f"| {i} | {n} | {p} | | | |" for i, n, p in items if i not in known]
    if not old:
        old = "# 追跡表（要件 → 設計 → 実装 → テスト）\n\n後の巻で、列が埋まる。\n\n" + HEAD
    body = old.rstrip("\n") + ("\n" + "\n".join(rows) if rows else "") + "\n"
    DST.write_text(body, encoding="utf-8")
    print(f"要件 {len(items)} 件、追加 {len(rows)} 件")


if __name__ == "__main__":
    main()
