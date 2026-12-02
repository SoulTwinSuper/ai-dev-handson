"""AI の回答案の、運用の評価（運用・保守編 第 6 章。要件 NFR-AI-001。決定 0057）の検査。本文は、出力しない。"""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.cli import main as cli_main
from app.models import AiDraft
from app.services import ai_metrics


def add_draft(env, ticket_id, text="お問い合わせありがとうございます。確認します。", final=None, minutes=None, warnings="", age_days=0):
    created = env.clock() - timedelta(days=age_days)
    with env.ctx.session_factory() as db:
        draft = AiDraft(ticket_id=ticket_id, draft_text=text, warnings=warnings, created_at=created)
        if final is not None:
            draft.final_text = final
            draft.approved_by = 1
            draft.approved_at = created + timedelta(minutes=minutes or 1)
        db.add(draft)
        db.commit()


def test_empty_database_has_no_rates(env):
    with env.ctx.session_factory() as db:
        m = ai_metrics.compute(db)
    assert m.drafts == 0 and m.approval_rate is None and m.mean_edit_ratio is None
    assert "採用率 —" in ai_metrics.render(m)


def test_rates_edit_amount_and_time(env, requester):
    t = env.create_ticket(requester)["id"]
    same = "お問い合わせありがとうございます。確認します。"
    add_draft(env, t, final=same, minutes=2)  # そのまま
    add_draft(env, t, final="全く、別の、文章に、書き直しました。担当者から、改めて、ご連絡します", minutes=10)  # 大きく編集
    add_draft(env, t, warnings="external_url")  # 未承認・警告つき
    add_draft(env, t)  # 未承認
    with env.ctx.session_factory() as db:
        m = ai_metrics.compute(db)
    assert (m.drafts, m.approved, m.with_warnings, m.unchanged) == (4, 2, 1, 1)
    assert m.approval_rate == 0.5 and m.warning_rate == 0.25 and m.unchanged_rate == 0.5
    assert 0.3 < m.mean_edit_ratio < 0.9  # 0（同じ）と、大きな編集の、平均
    assert m.mean_minutes_to_approve == pytest.approx(6.0)  # (2 分 + 10 分) / 2
    assert m.by_category["device"] == (4, 2)


def test_since_window_excludes_old_drafts(env, requester):
    t = env.create_ticket(requester)["id"]
    add_draft(env, t, final="a", minutes=1, age_days=40)
    add_draft(env, t, final="b", minutes=1, age_days=1)
    with env.ctx.session_factory() as db:
        assert ai_metrics.compute(db).drafts == 2
        assert ai_metrics.compute(db, env.clock() - timedelta(days=30)).drafts == 1


def test_edit_ratio_bounds():
    assert ai_metrics.edit_ratio("同じ文", "同じ文") == 0
    assert ai_metrics.edit_ratio("abc", "xyz") == 1.0


def test_report_never_contains_text(env, requester):
    t = env.create_ticket(requester, body="連絡は 090-1234-5678 まで")["id"]
    add_draft(env, t, text="山田太郎様、090-1234-5678 に、お電話します", final="山田様、折り返します", minutes=3)
    with env.ctx.session_factory() as db:
        out = ai_metrics.render(ai_metrics.compute(db))
    assert "山田" not in out and "090" not in out  # 件数と割合だけ


@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'm.db'}")
    monkeypatch.setenv("SECRET_KEY", "f3a9c1e07b5d42a8916c0de4b7a35f21e8d6c9b0")


def test_cli_prints_metrics_and_validates_period(cli_env, capsys):
    assert cli_main(["ai-metrics"]) == 0
    assert "回答案: 作成 0 件" in capsys.readouterr().out
    assert cli_main(["ai-metrics", "--since", "30d"]) == 0
    assert cli_main(["ai-metrics", "--since", "thirty"]) == 2
