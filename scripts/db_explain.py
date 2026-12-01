"""主な問い合わせ（クエリ）の、実行計画と、実行時間を、測る（EXPLAIN ANALYZE）。

アプリの、実際の処理（サービス層）を、呼び、**実際に、発行された SQL**を、捕まえて、実行計画を、取る
（SQL を、別に、書き写さない。アプリが、変わっても、同じ処理を、測れる）。
結果: 計画の種類（全件走査か・索引を使ったか）、実行時間（ms）、読んだ行数。

使い方: python scripts/db_explain.py --database-url postgresql+psycopg://…   （データは、scripts/db_seed.py で入れる）
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import event, select, text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def plan_summary(node: dict) -> tuple[list[str], int]:
    """計画の木から、(使った走査の種類, 読んだ行数の合計) を、取り出す。"""
    kinds, rows = [], 0
    stack = [node]
    while stack:
        n = stack.pop()
        t = n["Node Type"]
        if "Scan" in t:
            kinds.append(t + (f"（{n['Index Name']}）" if "Index Name" in n else ""))
            rows += int(n.get("Actual Rows", 0)) * int(n.get("Actual Loops", 1)) + int(n.get("Rows Removed by Filter", 0))
        stack.extend(n.get("Plans", []))
    return kinds, rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    from app.db import make_engine, make_session_factory
    from app.models import Category, Ticket, TicketStatus, User
    from app.services import ai_service, report_service, retention_service, ticket_service

    engine = make_engine(args.database_url)
    factory = make_session_factory(engine)
    captured: list[tuple[str, object]] = []

    @event.listens_for(engine, "before_cursor_execute")
    def capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            captured.append((statement, parameters))

    now = datetime.now(UTC)
    with factory() as db:
        staff = db.scalar(select(User).where(User.email == "agent@example.com"))
        admin = db.scalar(select(User).where(User.email == "admin@example.com"))
        member = db.scalar(select(User).where(User.email == "user0@example.com"))
        total = db.scalar(select(text("count(*)")).select_from(Ticket))
        some = db.scalar(select(Ticket).where(Ticket.status == "in_progress").limit(1))
        scenarios = [
            ("一覧（20 件・担当者）", lambda: ticket_service.list_tickets(db, staff)),
            ("一覧（20 件・依頼者）", lambda: ticket_service.list_tickets(db, member)),
            ("検索（キーワード）", lambda: ticket_service.list_tickets(db, staff, q="プリンタ")),
            ("絞り込み（状態・カテゴリ・期間）", lambda: ticket_service.list_tickets(
                db, staff, status=TicketStatus.NEW, category=Category.DEVICE, created_from=date.today() - timedelta(days=365))),
            ("一覧（深いページ: 5,000 ページ目）", lambda: ticket_service.list_tickets(db, staff, page=5000)),
            ("類似の解決済み（回答案）", lambda: ai_service._similar_tickets(db, some)),
            ("自動クローズの対象", lambda: db.execute(select(Ticket.id).where(
                Ticket.status == "resolved", Ticket.resolved_at <= now - timedelta(days=7))).all()),
            ("保持期間を過ぎたもの（NFR-DATA-001）", lambda: retention_service.retention_candidates(db, now, limit=100)),
            ("監査ログの一覧", lambda: report_service.list_audit_logs(db, admin, 1)),
            ("件数の集計（期間）", lambda: report_service.ticket_counts(db, admin, date.today() - timedelta(days=365), date.today())),
            ("問い合わせのコメント", lambda: some.comments),
        ]
        results = []
        for name, run in scenarios:
            captured.clear()
            run()
            statements = list(captured)
            worst = ("", 0.0, [], 0)
            for statement, parameters in statements:
                with engine.connect() as conn:
                    plan = conn.exec_driver_sql("EXPLAIN (ANALYZE, FORMAT JSON) " + statement, parameters).scalar()
                    root = plan[0] if isinstance(plan, list) else json.loads(plan)[0]
                    kinds, rows = plan_summary(root["Plan"])
                    ms = float(root["Execution Time"])
                    if ms >= worst[1]:
                        worst = (statement, ms, kinds, rows)
            total_ms = 0.0
            for statement, parameters in statements:
                with engine.connect() as conn:
                    plan = conn.exec_driver_sql("EXPLAIN (ANALYZE, FORMAT JSON) " + statement, parameters).scalar()
                    root = plan[0] if isinstance(plan, list) else json.loads(plan)[0]
                    total_ms += float(root["Execution Time"])
            results.append({"name": name, "queries": len(statements), "ms": round(total_ms, 1),
                            "scan": sorted(set(worst[2])), "rows": worst[3]})
    if args.json:
        print(json.dumps({"tickets": total, "results": results}, ensure_ascii=False))
        return 0
    print(f"問い合わせ {total:,} 件")
    print("| 処理 | SQL の数 | 実行時間の合計 | 最も重い SQL の、走査 | 読んだ行数 |\n|---|---|---|---|---|")
    for r in results:
        print(f"| {r['name']} | {r['queries']} | {r['ms']} ms | {'、'.join(r['scan']) or '-'} | {r['rows']:,} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
