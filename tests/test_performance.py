"""性能の確認（NFR-PERF-001・NFR-PERF-002）。時間がかかり、機器で結果が変わるため、既定では、実行しない（PERF=1）。

実行: `PERF=1 pytest -m perf`（PostgreSQL で測る時は、TEST_DATABASE_URL も指定）。
結果の、読み方・記録は、docs/test/性能試験結果.md。**開発用のパソコンの結果は、確認環境の結果ではない。**
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.perf

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(os.environ.get("PERF") != "1", reason="PERF=1 の時だけ、実行する")
def test_response_time_and_concurrency_meet_the_acceptance_criteria():
    command = [sys.executable, "scripts/perf_check.py"]
    if os.environ.get("TEST_DATABASE_URL"):
        command += ["--database-url", os.environ["TEST_DATABASE_URL"]]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(result.stdout)
    assert result.returncode == 0, result.stdout
