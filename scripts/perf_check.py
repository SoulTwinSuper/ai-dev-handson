"""性能の確認（NFR-PERF-001・NFR-PERF-002）。受入基準の、数値を、実際に、測る。

- NFR-PERF-001: 問い合わせ 1 万件で、一覧（20 件）と検索の応答は、1 秒以内（10 回測定の 95 パーセンタイル）。
- NFR-PERF-002: 同時 30 人が、一覧・詳細・コメントを操作して、エラー率 1% 未満。

測る相手は、実際に起動した API（uvicorn）。データベースは、--database-url で、指定する
（既定: SQLite の一時ファイル。本番と同じ PostgreSQL は、postgresql+psycopg://… を指定）。
結果は、測った環境（機器・DB）つきで、表示する。**開発用のパソコンの結果は、確認環境の結果ではない。**

使い方: python scripts/perf_check.py [--database-url URL] [--tickets 10000] [--repeat 10] [--users 30]
"""
from __future__ import annotations

import argparse
import math
import os
import platform
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PASSWORD = "correct-horse-battery"
KEYWORDS = ["プリンタ", "パスワード", "VPN", "ライセンス", "会議室", "モニター"]
CATEGORIES = ["account", "device", "application", "other"]
STATUSES = ["new", "in_progress", "resolved", "closed"]


def percentile95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]  # 最近順位法


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def seed(env: dict[str, str], tickets: int, users: int) -> None:
    """データを、直接、入れる（API 経由だと、1 万件の作成に、時間がかかる）。"""
    os.environ.update(env)
    from app.db import Base, make_engine, make_session_factory
    from app.models import Ticket, User
    from app.security import hash_password

    engine = make_engine(env["DATABASE_URL"])
    Base.metadata.create_all(engine)
    session = make_session_factory(engine)()
    now = datetime.now(UTC)
    rounds = int(env["BCRYPT_ROUNDS"])
    staff = User(email="agent@example.com", password_hash=hash_password(PASSWORD, rounds), role="agent",
                 active=True, created_at=now)
    members = [User(email=f"user{i}@example.com", password_hash=hash_password(PASSWORD, rounds), role="requester",
                    active=True, created_at=now) for i in range(users)]
    session.add_all([staff, *members])
    session.flush()
    rng = random.Random(20261205)
    rows = []
    for i in range(tickets):
        owner = members[i % users]
        created = now - timedelta(minutes=rng.randint(0, 60 * 24 * 365))
        keyword = rng.choice(KEYWORDS)
        rows.append(Ticket(
            title=f"{keyword}の件 {i}", body=f"{keyword}について、お問い合わせです。詳細は、次のとおりです。" * 3,
            category=rng.choice(CATEGORIES), status=rng.choice(STATUSES), requester_id=owner.id,
            created_at=created, updated_at=created))
    session.add_all(rows)
    session.commit()
    session.close()
    engine.dispose()  # ファイルを、手放す（Windows では、使用中のファイルを、消せない）


# 実際に起動した構成（確認環境）を測る時の、設定。ログインは、入口（edge）の、ログイン試行の制限に、かからないよう、
# API へ、直接、行ってよい（--login-url）。自己署名の証明書の時は、--insecure
TARGET = {"login_url": "", "verify": True}


def login(client: httpx.Client, email: str) -> dict[str, str]:
    if TARGET["login_url"]:
        r = httpx.post(f"{TARGET['login_url']}/api/auth/login", json={"email": email, "password": PASSWORD},
                       timeout=30, verify=TARGET["verify"])
    else:
        r = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def timed(client: httpx.Client, method: str, path: str, **kwargs) -> tuple[float, int]:
    started = time.perf_counter()
    response = client.request(method, path, **kwargs)
    return time.perf_counter() - started, response.status_code


def measure_response_time(base: str, repeat: int) -> list[tuple[str, float, float]]:
    results = []
    with httpx.Client(base_url=base, timeout=30, verify=TARGET["verify"]) as client:
        staff = login(client, "agent@example.com")
        user = login(client, "user0@example.com")
        cases = [
            ("一覧（20 件・担当者）", "/api/tickets", staff),
            ("一覧（20 件・依頼者）", "/api/tickets", user),
            ("検索（キーワード）", "/api/tickets?q=プリンタ", staff),
            ("検索（絞り込み: 状態・カテゴリ・期間）", "/api/tickets?status=new&category=device&created_from=2026-01-01", staff),
            ("一覧（最終ページ付近）", "/api/tickets?page=400", staff),
        ]
        for name, path, headers in cases:
            timed(client, "GET", path, headers=headers)  # 準備運動（接続・キャッシュ）は、除く
            times = []
            for _ in range(repeat):
                elapsed, status = timed(client, "GET", path, headers=headers)
                assert status == 200, (path, status)
                times.append(elapsed)
            results.append((name, statistics.median(times), percentile95(times)))
    return results


def measure_concurrency(base: str, users: int, loops: int) -> tuple[int, int, float, dict[str, int]]:
    """同時 N 人が、一覧・詳細・コメントを、繰り返す。戻り値: (要求数, エラー数, 所要秒, エラーの内訳)。

    通信の失敗（接続が切れた・時間切れ）も、エラーとして、数える（数えないと、失敗が、見えなくなる）。
    """
    breakdown: dict[str, int] = {}
    counts = {"total": 0, "errors": 0}
    lock = threading.Lock()
    barrier = threading.Barrier(users)

    def record(outcome: str) -> None:
        with lock:
            counts["total"] += 1
            if outcome != "200" and outcome != "201":
                counts["errors"] += 1
                breakdown[outcome] = breakdown.get(outcome, 0) + 1

    def call(client: httpx.Client, method: str, path: str, **kwargs):
        try:
            response = client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            record(type(exc).__name__)
            return None
        record(str(response.status_code))
        return response

    def worker(i: int) -> None:
        with httpx.Client(base_url=base, timeout=30, verify=TARGET["verify"]) as client:
            headers = login(client, f"user{i}@example.com")
            barrier.wait()
            for _ in range(loops):
                listing = call(client, "GET", "/api/tickets", headers=headers)
                items = listing.json().get("items", []) if listing is not None and listing.status_code == 200 else []
                # クローズ済みへの書き込みは、設計どおり 409（決定 0022）。性能の測定では、書き込める問い合わせを、選ぶ
                open_items = [item for item in items if item["status"] != "closed"]
                if open_items:
                    tid = open_items[0]["id"]
                    call(client, "GET", f"/api/tickets/{tid}", headers=headers)
                    call(client, "POST", f"/api/tickets/{tid}/comments", headers=headers,
                         json={"body": f"確認します（{i}）"})

    started = time.perf_counter()
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(users)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return counts["total"], counts["errors"], time.perf_counter() - started, breakdown


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", default="")
    parser.add_argument("--tickets", type=int, default=10000)
    parser.add_argument("--repeat", type=int, default=10)
    parser.add_argument("--users", type=int, default=30)
    parser.add_argument("--loops", type=int, default=5)
    parser.add_argument("--base-url", default="", help="起動済みの構成（確認環境）を測る。例: https://edge:8443")
    parser.add_argument("--login-url", default="", help="ログインの要求の宛先（既定: --base-url と同じ）。例: http://api:8000")
    parser.add_argument("--insecure", action="store_true", help="自己署名の証明書を、受け入れる（確認環境）")
    args = parser.parse_args()
    TARGET["login_url"], TARGET["verify"] = args.login_url, not args.insecure

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        url = args.database_url or f"sqlite:///{Path(tmp) / 'perf.db'}"
        env = {"DATABASE_URL": url, "BCRYPT_ROUNDS": "4",  # 準備（ログイン）を、速くする。測る対象は、一覧・検索・コメント
               "SECRET_KEY": "b3d5f7a9c1e3052d4f6a8c0e2b4d6f8a1c3e5b7d9f0a2c4e"}  # 弱い鍵では、起動しない（決定 0044）
        if args.database_url:
            from sqlalchemy import text

            from app.db import make_engine
            os.environ.update(env)
            engine = make_engine(url)
            with engine.begin() as conn:  # 前回のデータを消す
                conn.execute(text("DROP SCHEMA public CASCADE"))
                conn.execute(text("CREATE SCHEMA public"))
        started = time.perf_counter()
        seed(env, args.tickets, args.users)
        print(f"データ投入: {args.tickets} 件、{time.perf_counter() - started:.1f} 秒", file=sys.stderr)
        api = None
        if args.base_url:
            base = args.base_url
        else:
            port = free_port()
            api = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory", "--port", str(port),
                 "--log-level", "warning"], cwd=ROOT, env={**os.environ, **env},
                stdout=open(os.environ["PERF_SERVER_LOG"], "w") if os.environ.get("PERF_SERVER_LOG") else subprocess.DEVNULL,
                stderr=subprocess.STDOUT if os.environ.get("PERF_SERVER_LOG") else subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                try:
                    if httpx.get(f"{base}/health", timeout=1, verify=not args.insecure).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.3)
            response_times = measure_response_time(base, args.repeat)
            total, errors, seconds, breakdown = measure_concurrency(base, args.users, args.loops)
        finally:
            if api is not None:
                api.terminate()
                api.wait(10)

    db_kind = "PostgreSQL" if url.startswith("postgres") else "SQLite（ファイル）"
    print(f"測定の対象: {args.base_url or '手元で起動した API（uvicorn）'}")
    print(f"環境: {platform.platform()} / Python {platform.python_version()} / CPU {os.cpu_count()} 論理コア / DB {db_kind}")
    print(f"データ: 問い合わせ {args.tickets} 件、利用者 {args.users + 1} 人\n")
    print("| 項目（NFR-PERF-001）| 中央値 | 95 パーセンタイル | 基準（1 秒）|\n|---|---|---|---|")
    failed = False
    for name, median, p95 in response_times:
        ok = p95 <= 1.0
        failed |= not ok
        print(f"| {name} | {median * 1000:.0f} ms | {p95 * 1000:.0f} ms | {'合格' if ok else '**不合格**'} |")
    rate = errors / total if total else 1.0
    ok = rate < 0.01
    failed |= not ok
    print("\n| 項目（NFR-PERF-002）| 同時 | 要求数 | エラー | エラー率 | 所要 | 基準（1% 未満）|\n|---|---|---|---|---|---|---|")
    print(f"| 一覧・詳細・コメント | {args.users} 人 | {total} | {errors} | {rate:.2%} | {seconds:.1f} 秒 | {'合格' if ok else '**不合格**'} |")
    if breakdown:
        print("エラーの内訳:", ", ".join(f"{k}: {v} 件" for k, v in sorted(breakdown.items())))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
