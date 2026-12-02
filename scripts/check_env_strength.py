"""`.env` の、認証情報の、強さの検査（反映の前。問題 #032。決定 0044）。

起動してから、失敗する（アプリが、弱い鍵を、拒否して、落ちる）と、**反映が、失敗し、巻き戻しても、`.env` は、戻らない**
（同じ `.env` で、前の版も、落ちる）。そこで、**起動の前**に、止める。値は、表示しない（名前と、理由だけ）。
標準ライブラリと、`app/weak_values.py`（標準ライブラリだけ）で、動く。アプリの依存は、要らない。

使い方: python3 scripts/check_env_strength.py .env      終了コード: 0＝問題なし／2＝弱い・短い値がある
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.weak_values import secret_key_weakness  # noqa: E402

# 名前 → 最小の長さ。AUDIT_CHAIN_KEY・SECRET_KEY_PREVIOUS は、あれば、検査（なければ、別の検査が、警告）
CHECKS = {"SECRET_KEY": 32, "APP_DB_PASSWORD": 16, "AUDIT_CHAIN_KEY": 32}
LIST_CHECKS = {"SECRET_KEY_PREVIOUS": 32}  # カンマ区切り


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def problems(values: dict[str, str]) -> list[str]:
    found: list[str] = []
    candidates = [(name, values[name], minimum) for name, minimum in CHECKS.items() if values.get(name)]
    for name, minimum in LIST_CHECKS.items():
        candidates += [(name, part.strip(), minimum) for part in values.get(name, "").split(",") if part.strip()]
    for name, value, minimum in candidates:
        if len(value) < minimum:
            found.append(f"{name}: 短い（{minimum} 文字以上）")
        elif reason := secret_key_weakness(value):
            found.append(f"{name}: 推測されやすい（{reason}）")
    return found


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    path = Path(argv[0] if argv else ".env")
    if not path.exists():
        print(f"NG: {path} がない")
        return 2
    found = problems(read_env(path))
    for line in found:
        print(f"NG: .env の {line}（値は、表示しない）")
    return 2 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
