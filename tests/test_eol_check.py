"""サポート終了（EOL）の、確認（scripts/eol_check.py。運用・保守編 第 7 章。要件 NFR-MNT-002）の検査。"""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("eol_check", ROOT / "scripts" / "eol_check.py")
eol = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
sys.modules["eol_check"] = eol
spec.loader.exec_module(eol)  # type: ignore[union-attr]

TODAY = date(2026, 12, 3)


def level(eol_date, verified=True):
    return eol.evaluate([{"name": "x", "eol": eol_date, "verified": verified}], TODAY)[0][0]


def test_levels_by_days_left():
    assert level("2029-01-01") == "ok"
    assert level("2027-05-31") == "warn"  # 179 日
    assert level("2027-02-01") == "critical"  # 60 日
    assert level("2026-12-01") == "critical"  # 過ぎた


def test_boundaries():
    assert level("2027-06-02") == "ok"  # 181 日（180 日より、先）
    assert level("2027-06-01") == "warn"  # ちょうど 180 日
    assert level("2027-03-03") == "critical"  # ちょうど 90 日


def test_unverified_dates_are_flagged_and_tracking_items_are_information():
    rows = eol.evaluate([{"name": "a", "eol": "2029-01-01", "verified": False}, {"name": "n", "eol": None, "note": "追従"}], TODAY)
    assert "未確認" in rows[0][2] and rows[1][0] == "info"


def test_the_repository_list_is_well_formed_and_exit_codes(tmp_path, capsys):
    data = json.loads((ROOT / "ops" / "eol.json").read_text(encoding="utf-8"))
    names = " ".join(i["name"] for i in data["items"])
    for needed in ("PostgreSQL", "Python", "Node", "Ubuntu", "nginx"):  # 使っている物が、載っている
        assert needed in names
    assert all("source" in i and "where" in i for i in data["items"])
    assert eol.main(["--today", "2026-12-03"]) == 1  # Ubuntu 22.04 の、警告（2027-04-30 まで 148 日）
    assert eol.main(["--today", "2026-06-01"]) == 0  # 22.04・Node 22 まで、180 日より、先
    assert eol.main(["--today", "2027-05-02"]) == 2  # 22.04 と Node 22 が、過ぎた
    out = capsys.readouterr().out
    assert "Ubuntu 22.04" in out


def test_a_stale_list_warns(tmp_path, capsys):
    stale = tmp_path / "e.json"
    stale.write_text(json.dumps({"checked_at": "2026-01-01", "items": [{"name": "x", "eol": "2030-01-01", "verified": True}]}), encoding="utf-8")
    assert eol.main(["--today", "2026-12-03", "--file", str(stale)]) == 1
    assert "確認日" in capsys.readouterr().out
