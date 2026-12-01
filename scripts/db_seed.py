"""測定用の、大量のデータを、PostgreSQL に、入れる（SQL の generate_series。ORM より、桁違いに速い）。

実際の、使われ方に、近い分布にする（乱数の種を固定。再現できる）:
- 作成日: 過去 約 3.4 年に、分散（約 1 割は、保持期間の 3 年を、過ぎている）。**古いもの（10 日より前）は、ほぼ、クローズ済み**（自動クローズが、働いた後の姿）。
  新しいもの（10 日以内）は、新規・対応中・解決済みが、多い
- 解決・クローズの日時は、作成日以降
- コメント: 問い合わせ 1 件あたり 1 件。監査ログ: 問い合わせ 1 件あたり 2 件
- 件名・本文: キーワード（検索の確認用）を、含む

使い方: python scripts/db_seed.py --database-url postgresql+psycopg://… --tickets 1000000
既存のデータは、消す（測定用のデータベースで、使う）。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

KEYWORDS = ["プリンタ", "パスワード", "VPN", "ライセンス", "会議室", "モニター", "ネットワーク", "メール"]


def seed(url: str, tickets: int, users: int = 30) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from app.db import make_engine

    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    # 表は、マイグレーションの「基準」（0001）で、作る（索引・制約は、まだ、ない）。続きの適用は、呼び出し側が、決める
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config(str(ROOT / "alembic.ini")), "0001")
    started = time.perf_counter()
    kw = "ARRAY[" + ",".join(f"'{k}'" for k in KEYWORDS) + "]"
    with engine.begin() as conn:
        conn.execute(text("SELECT setseed(0.20261205)"))
        conn.execute(text(
            "INSERT INTO users (email, password_hash, role, active, failed_login_count, created_at) "
            "VALUES ('agent@example.com', 'x', 'agent', true, 0, now() AT TIME ZONE 'utc'), "
            "('admin@example.com', 'x', 'admin', true, 0, now() AT TIME ZONE 'utc')"))
        conn.execute(text(
            "INSERT INTO users (email, password_hash, role, active, failed_login_count, created_at) "
            "SELECT 'user' || g || '@example.com', 'x', 'requester', true, 0, now() AT TIME ZONE 'utc' "
            "FROM generate_series(0, :n - 1) g"), {"n": users})
        conn.execute(text(f"""
            INSERT INTO tickets (title, body, category, status, requester_id, assignee_id,
                                 created_at, updated_at, resolved_at, closed_at)
            SELECT kw || 'の件 ' || g,
                   kw || 'について、お問い合わせです。詳細は、次のとおりです。' || repeat('詳細な説明。', 8),
                   (ARRAY['account','device','application','other'])[1 + floor(random() * 4)::int],
                   st,
                   3 + (g % :users),
                   CASE WHEN st = 'new' THEN NULL ELSE 1 END,
                   created, created + interval '1 hour',
                   CASE WHEN st IN ('resolved', 'closed') THEN created + interval '2 days' END,
                   CASE WHEN st = 'closed' THEN created + interval '9 days' END
            FROM (
                SELECT g,
                       ({kw})[1 + floor(random() * {len(KEYWORDS)})::int] AS kw,
                       CASE WHEN age_days > 10 THEN
                              CASE WHEN r < 0.94 THEN 'closed' WHEN r < 0.99 THEN 'in_progress' ELSE 'new' END
                            ELSE
                              CASE WHEN r < 0.30 THEN 'new' WHEN r < 0.65 THEN 'in_progress'
                                   WHEN r < 0.90 THEN 'resolved' ELSE 'closed' END
                       END AS st,
                       (now() AT TIME ZONE 'utc') - age_days * interval '1 day' AS created
                FROM (SELECT g, random() AS r, random() * 1250 AS age_days FROM generate_series(1, :n) g) s
            ) t
        """), {"n": tickets, "users": users})
        conn.execute(text(
            "INSERT INTO comments (ticket_id, author_id, body, created_at) "
            "SELECT id, requester_id, 'コメントです。確認をお願いします。', created_at + interval '30 minutes' FROM tickets"))
        conn.execute(text(
            "INSERT INTO audit_logs (actor_id, action, target_type, target_id, at) "
            "SELECT requester_id, 'create_ticket', 'ticket', id, created_at FROM tickets "
            "UNION ALL SELECT 1, 'change_status', 'ticket', id, created_at + interval '1 hour' FROM tickets "
            "WHERE status <> 'new'"))
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("ANALYZE"))
    print(f"投入: 問い合わせ {tickets:,} 件（{time.perf_counter() - started:.1f} 秒）", file=sys.stderr)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--tickets", type=int, default=100000)
    args = parser.parse_args()
    seed(args.database_url, args.tickets)
