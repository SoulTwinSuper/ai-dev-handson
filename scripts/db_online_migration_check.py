"""構造の変更（制約・索引）を、行っている間も、書き込みが、止まらないことを、測る（決定 0039）。

大きな表（db_seed.py で、入れた、100 万件など）に、変更を、適用しながら、別の接続で、問い合わせを、書き込み続け、
**書き込みの、最大の待ち時間**を、記録する。2 つの方式を、比べる:
- **安全な方式**（マイグレーション 0002: `NOT VALID` → `VALIDATE`・`CREATE INDEX CONCURRENTLY`）
- **素朴な方式**（`ADD CONSTRAINT`・`CREATE INDEX` を、そのまま）

使い方: python scripts/db_online_migration_check.py --database-url postgresql+psycopg://…
（データは、scripts/db_seed.py で、入れておく。基準の版（0001）の状態から、始める。実行の後は、どちらも、適用済みになる）
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import threading
import time
from pathlib import Path

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

NAIVE_CHECKS = [
    ("tickets", "ck_tickets_status", "status IN ('new', 'in_progress', 'resolved', 'closed')"),
    ("tickets", "ck_tickets_category", "category IN ('account', 'device', 'application', 'other')"),
]
NAIVE_INDEXES = [
    "CREATE INDEX ix_tickets_created ON tickets (created_at DESC, id DESC)",
    "CREATE INDEX ix_tickets_requester_created ON tickets (requester_id, created_at DESC, id DESC)",
    "CREATE INDEX ix_tickets_status_created ON tickets (status, created_at DESC, id DESC)",
]


def writer(url: str, stop: threading.Event, latencies: list[float], errors: list[str]) -> None:
    engine = create_engine(url, pool_size=1, connect_args={"options": "-c lock_timeout=60000"})
    with engine.connect() as conn:
        while not stop.is_set():
            started = time.perf_counter()
            try:
                conn.execute(text(
                    "INSERT INTO tickets (title, body, category, status, requester_id, created_at, updated_at) "
                    "VALUES ('負荷の中の書き込み', 'b', 'device', 'new', 3, now(), now())"))
                conn.commit()
            except Exception as exc:  # 失敗も、記録する（数えないと、失敗が、見えなくなる）
                conn.rollback()
                errors.append(type(exc).__name__ + ": " + str(exc).splitlines()[0][:70])
            latencies.append(time.perf_counter() - started)
            time.sleep(0.02)


def measure(url: str, label: str, apply) -> dict:
    stop, latencies, errors = threading.Event(), [], []
    thread = threading.Thread(target=writer, args=(url, stop, latencies, errors))
    thread.start()
    time.sleep(1)  # 書き込みが、始まってから、変更を、適用する
    started = time.perf_counter()
    apply()
    elapsed = time.perf_counter() - started
    time.sleep(1)
    stop.set()
    thread.join()
    ordered = sorted(latencies)
    return {"label": label, "seconds": elapsed, "writes": len(latencies), "errors": len(errors), "error_kinds": sorted(set(errors)),
            "max_ms": max(latencies) * 1000, "p99_ms": ordered[int(len(ordered) * 0.99) - 1] * 1000,
            "median_ms": statistics.median(latencies) * 1000}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    args = parser.parse_args()
    url = args.database_url
    os.environ["DATABASE_URL"] = url
    from alembic import command
    from alembic.config import Config

    engine = create_engine(url, isolation_level="AUTOCOMMIT")

    def naive() -> None:
        with engine.connect() as conn:
            for table, name, expression in NAIVE_CHECKS:
                conn.execute(text(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expression})"))
            for statement in NAIVE_INDEXES:
                conn.execute(text(statement))

    def cleanup() -> None:
        with engine.connect() as conn:
            for _, name, _ in NAIVE_CHECKS:
                conn.execute(text(f"ALTER TABLE tickets DROP CONSTRAINT IF EXISTS {name}"))
            for statement in NAIVE_INDEXES:
                conn.execute(text("DROP INDEX IF EXISTS " + statement.split()[2]))

    results = []
    results.append(measure(url, "素朴（そのまま追加）", naive))
    cleanup()
    results.append(measure(url, "安全（NOT VALID → VALIDATE・CONCURRENTLY）", lambda: command.upgrade(Config(str(ROOT / "alembic.ini")), "0002")))
    print("| 方式 | 変更に、要した時間 | その間の書き込み | 失敗 | 書き込みの待ち（中央値）| 99 パーセンタイル | **最大** |\n|---|---|---|---|---|---|---|")
    for r in results:
        print(f"| {r['label']} | {r['seconds']:.1f} 秒 | {r['writes']} 回 | {r['errors']} | {r['median_ms']:.0f} ms | "
              f"{r['p99_ms']:.0f} ms | **{r['max_ms']:.0f} ms** |")
        if r["error_kinds"]:
            print(f"|   └ 失敗の種類 | {'、'.join(r['error_kinds'])} | | | | | |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
