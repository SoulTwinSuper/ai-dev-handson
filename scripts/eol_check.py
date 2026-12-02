"""サポート終了（EOL）の、確認（運用・保守編 第 7 章。要件 NFR-MNT-002。決定 0059）。

`ops/eol.json` の、各項目について、**終了までの日数**を、数え、**半年前に、警告・3 か月前に、重大**を、出す。
EOL を、過ぎた物は、重大。日付が、未確認（verified: false）の物は、**確認が、必要**と、表示する（日付が、誤っていると、計画が、狂う）。
標準ライブラリだけ。毎週、CI（.github/workflows/ops-weekly.yml）で、実行し、失敗で、通知する。

使い方: python scripts/eol_check.py [--today YYYY-MM-DD] [--file ops/eol.json]      終了コード: 0＝正常／1＝警告／2＝重大
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

WARN_DAYS = 180
CRIT_DAYS = 90


def evaluate(items: list[dict], today: date) -> list[tuple[str, str, str]]:
    """(重大度, 名前, 説明) の一覧。重大度: ok / info / warn / critical。"""
    rows = []
    for item in items:
        name = item["name"]
        suffix = "" if item.get("verified") else "（日付は、未確認。公式で、確認する）"
        if not item.get("eol"):
            rows.append(("info", name, "追従型（日付なし）。" + item.get("note", "")))
            continue
        days = (datetime.strptime(item["eol"], "%Y-%m-%d").date() - today).days
        if days < 0:
            rows.append(("critical", name, f"サポート終了から {-days} 日{suffix}"))
        elif days <= CRIT_DAYS:
            rows.append(("critical", name, f"サポート終了まで {days} 日（{item['eol']}）。移行を、今すぐ{suffix}"))
        elif days <= WARN_DAYS:
            rows.append(("warn", name, f"サポート終了まで {days} 日（{item['eol']}）。移行の計画を、実行に{suffix}"))
        else:
            rows.append(("ok", name, f"サポート終了まで {days} 日（{item['eol']}）{suffix}"))
    return rows


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser()
    parser.add_argument("--today")
    parser.add_argument("--file", default=str(Path(__file__).resolve().parent.parent / "ops" / "eol.json"))
    args = parser.parse_args(argv)
    today = datetime.strptime(args.today, "%Y-%m-%d").date() if args.today else date.today()
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    rows = evaluate(data["items"], today)
    for level, name, text in rows:
        print(f"  {level.upper():8} {name}: {text}")
    stale = (today - datetime.strptime(data["checked_at"], "%Y-%m-%d").date()).days
    if stale > 90:
        print(f"  WARN     この一覧の、確認日が、{stale} 日前（90 日ごとに、確認する）")
    levels = {r[0] for r in rows} | ({"warn"} if stale > 90 else set())
    return 2 if "critical" in levels else 1 if "warn" in levels else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
