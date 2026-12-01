"""REQ-TKT-001〜008・REQ-SRCH-001・REQ-SRCH-002 と、状態遷移表（決定 0015・0016・0022）の、受入基準。"""
import pytest

from tests.conftest import PASSWORD  # noqa: F401


def status_of(env, user, ticket_id):
    return env.client.get(f"/api/tickets/{ticket_id}", headers=env.headers(user)).json()


def set_status(env, staff, ticket_id, status):
    return env.client.patch(
        f"/api/tickets/{ticket_id}/status", json={"status": status}, headers=env.headers(staff)
    )


# --- REQ-TKT-001 問い合わせの作成 ---
def test_create_ticket_starts_as_new(env, requester):
    t = env.create_ticket(requester)
    assert t["status"] == "new" and t["requester_id"] == requester["id"] and t["assignee_id"] is None


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "", "body": "b", "category": "device"},
        {"title": "t", "body": "", "category": "device"},
        {"title": "t" * 101, "body": "b", "category": "device"},
        {"title": "t", "body": "b" * 5001, "category": "device"},
        {"title": "t", "body": "b", "category": "unknown"},
        {"title": "t", "body": "b"},
    ],
)
def test_create_ticket_rejects_invalid_input_with_422(env, requester, payload):
    r = env.client.post("/api/tickets", json=payload, headers=env.headers(requester))
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_create_ticket_boundaries_are_accepted(env, requester):
    env.create_ticket(requester, title="t" * 100, body="b" * 5000)


def test_only_requester_can_create_ticket(env, agent):
    r = env.client.post(
        "/api/tickets", json={"title": "t", "body": "b", "category": "other"}, headers=env.headers(agent)
    )
    assert r.status_code == 403


def test_creating_ticket_writes_audit_log(env, requester, admin):
    t = env.create_ticket(requester)
    logs = env.client.get("/api/audit-logs", headers=env.headers(admin)).json()["items"]
    assert any(i["action"] == "create_ticket" and i["target_id"] == t["id"] for i in logs)


# --- REQ-TKT-002・REQ-TKT-003 一覧と詳細（REQ-AUTH-003: 他人の問い合わせは、404）---
def test_requester_sees_only_own_tickets(env, requester):
    other = env.create_user("requester", "other")
    mine = env.create_ticket(requester)
    env.create_ticket(other, title="他人の問い合わせ")
    r = env.client.get("/api/tickets", headers=env.headers(requester)).json()
    assert [t["id"] for t in r["items"]] == [mine["id"]] and r["total"] == 1


def test_staff_sees_all_tickets(env, requester, agent):
    other = env.create_user("requester", "other")
    env.create_ticket(requester)
    env.create_ticket(other)
    assert env.client.get("/api/tickets", headers=env.headers(agent)).json()["total"] == 2


def test_list_is_paged_by_20_newest_first(env, requester):
    for i in range(25):
        env.clock.advance(seconds=1)
        env.create_ticket(requester, title=f"問い合わせ {i}")
    headers = env.headers(requester)
    p1 = env.client.get("/api/tickets", headers=headers).json()
    p2 = env.client.get("/api/tickets?page=2", headers=headers).json()
    assert p1["page_size"] == 20 and len(p1["items"]) == 20 and len(p2["items"]) == 5 and p1["total"] == 25
    assert p1["items"][0]["title"] == "問い合わせ 24"  # 新しい順
    assert env.client.get("/api/tickets?page=0", headers=headers).status_code == 422


def test_requester_gets_404_for_others_ticket_and_does_not_learn_it_exists(env, requester):
    other = env.create_user("requester", "other")
    t = env.create_ticket(other)
    mine = env.client.get(f"/api/tickets/{t['id']}", headers=env.headers(requester))
    missing = env.client.get("/api/tickets/99999", headers=env.headers(requester))
    assert mine.status_code == missing.status_code == 404
    assert mine.json()["error"]["message"] == missing.json()["error"]["message"]


def test_detail_has_comments_oldest_first_and_hides_drafts_from_requester(env, requester, agent):
    t = env.create_ticket(requester)
    env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": "1 件目"}, headers=env.headers(requester))
    env.clock.advance(seconds=1)
    env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": "2 件目"}, headers=env.headers(agent))
    env.client.post(f"/api/tickets/{t['id']}/ai-drafts", headers=env.headers(agent))
    mine = status_of(env, requester, t["id"])
    assert [c["body"] for c in mine["comments"]] == ["1 件目", "2 件目"]
    assert "ai_drafts" not in mine  # 回答案は、依頼者に、見えない（I3）
    staff = status_of(env, agent, t["id"])
    assert len(staff["ai_drafts"]) == 1


def test_get_unknown_ticket_is_404(env, agent):
    assert env.client.get("/api/tickets/99999", headers=env.headers(agent)).status_code == 404


# --- REQ-TKT-004 状態の変更（状態遷移表）---
def test_allowed_transitions_follow_the_table(env, requester, agent):
    t = env.create_ticket(requester)
    assert set_status(env, agent, t["id"], "in_progress").json()["assignee_id"] == agent["id"]  # 着手
    r = set_status(env, agent, t["id"], "resolved")
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    assert set_status(env, agent, t["id"], "in_progress").status_code == 200  # 戻し
    set_status(env, agent, t["id"], "resolved")
    assert set_status(env, agent, t["id"], "closed").json()["status"] == "closed"


@pytest.mark.parametrize(
    "path,target",
    [
        ([], "resolved"),
        ([], "closed"),
        (["in_progress"], "new"),
        (["in_progress"], "closed"),
        (["in_progress", "resolved"], "new"),
        (["in_progress"], "in_progress"),
    ],
)
def test_forbidden_transitions_are_409_and_state_is_unchanged(env, requester, agent, path, target):
    t = env.create_ticket(requester)
    for step in path:
        assert set_status(env, agent, t["id"], step).status_code == 200
    before = status_of(env, agent, t["id"])["status"]
    r = set_status(env, agent, t["id"], target)
    assert r.status_code == 409 and r.json()["error"]["code"] == "conflict"
    assert status_of(env, agent, t["id"])["status"] == before


def test_requester_cannot_change_status_403(env, requester):
    t = env.create_ticket(requester)
    assert set_status(env, requester, t["id"], "in_progress").status_code == 403


def test_unknown_status_value_is_422(env, requester, agent):
    t = env.create_ticket(requester)
    assert set_status(env, agent, t["id"], "done").status_code == 422


def test_status_change_is_audited(env, requester, agent, admin):
    t = env.create_ticket(requester)
    set_status(env, agent, t["id"], "in_progress")
    logs = env.client.get("/api/audit-logs", headers=env.headers(admin)).json()["items"]
    assert any(i["action"] == "change_status" and i["actor_id"] == agent["id"] for i in logs)


# --- REQ-TKT-005 担当者の割当 ---
def test_assign_sets_assignee_and_moves_new_to_in_progress(env, requester, agent):
    t = env.create_ticket(requester)
    r = env.client.put(
        f"/api/tickets/{t['id']}/assignee", json={"assignee_id": agent["id"]}, headers=env.headers(agent)
    )
    assert r.status_code == 200 and r.json()["assignee_id"] == agent["id"] and r.json()["status"] == "in_progress"


def test_assign_rejects_requester_as_assignee_with_422(env, requester, agent):
    t = env.create_ticket(requester)
    r = env.client.put(
        f"/api/tickets/{t['id']}/assignee", json={"assignee_id": requester["id"]}, headers=env.headers(agent)
    )
    assert r.status_code == 422


# --- REQ-TKT-006 コメントと、再依頼（決定 0016）---
def test_comment_records_author_and_time(env, requester):
    t = env.create_ticket(requester)
    r = env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": "追記です"}, headers=env.headers(requester))
    assert r.status_code == 201 and r.json()["author_id"] == requester["id"] and r.json()["created_at"]


@pytest.mark.parametrize("body", ["", "x" * 2001])
def test_comment_rejects_empty_and_too_long_with_422(env, requester, body):
    t = env.create_ticket(requester)
    r = env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": body}, headers=env.headers(requester))
    assert r.status_code == 422


def test_requester_cannot_comment_on_others_ticket(env, requester):
    other = env.create_user("requester", "other")
    t = env.create_ticket(other)
    r = env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": "x"}, headers=env.headers(requester))
    assert r.status_code == 404


def test_requester_comment_on_resolved_ticket_reopens_it(env, requester, agent):
    t = env.create_ticket(requester)
    set_status(env, agent, t["id"], "in_progress")
    set_status(env, agent, t["id"], "resolved")
    r = env.client.post(
        f"/api/tickets/{t['id']}/comments", json={"body": "まだ、直っていません"}, headers=env.headers(requester)
    )
    assert r.status_code == 201
    after = status_of(env, agent, t["id"])
    assert after["status"] == "in_progress"
    env.mail.sent.clear()


def test_agent_comment_on_resolved_ticket_does_not_reopen(env, requester, agent):
    t = env.create_ticket(requester)
    set_status(env, agent, t["id"], "in_progress")
    set_status(env, agent, t["id"], "resolved")
    env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": "補足"}, headers=env.headers(agent))
    assert status_of(env, agent, t["id"])["status"] == "resolved"


def test_closed_ticket_rejects_all_writes_but_can_be_read(env, requester, agent):
    t = env.create_ticket(requester)
    for s in ("in_progress", "resolved", "closed"):
        set_status(env, agent, t["id"], s)
    tid = t["id"]
    headers = env.headers(requester)
    assert env.client.post(f"/api/tickets/{tid}/comments", json={"body": "x"}, headers=headers).status_code == 409
    staff = env.headers(agent)
    assert env.client.put(
        f"/api/tickets/{tid}/assignee", json={"assignee_id": agent["id"]}, headers=staff
    ).status_code == 409
    assert set_status(env, agent, tid, "in_progress").status_code == 409
    files = {"file": ("a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 10, "image/png")}
    assert env.client.post(f"/api/tickets/{tid}/attachments", files=files, headers=headers).status_code == 409
    assert env.client.get(f"/api/tickets/{tid}", headers=env.headers(requester)).status_code == 200


# --- REQ-TKT-007 添付 ---
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


def test_attachment_accepts_png_jpeg_pdf(env, requester, tmp_path):
    env.ctx.settings = env.ctx.settings.__class__(**{**env.ctx.settings.__dict__, "attachment_dir": str(tmp_path)})
    t = env.create_ticket(requester)
    for name, ctype, data in [
        ("a.png", "image/png", PNG),
        ("b.jpg", "image/jpeg", b"\xff\xd8\xff" + b"0" * 50),
        ("c.pdf", "application/pdf", b"%PDF-1.4" + b"0" * 50),
    ]:
        r = env.client.post(
            f"/api/tickets/{t['id']}/attachments", files={"file": (name, data, ctype)}, headers=env.headers(requester)
        )
        assert r.status_code == 201 and r.json()["filename"] == name and r.json()["size"] == len(data)
    assert len(list(tmp_path.iterdir())) == 3


@pytest.mark.parametrize(
    "name,ctype,data",
    [
        ("a.exe", "application/octet-stream", b"MZ" + b"0" * 10),
        ("a.png", "image/png", b"not a png at all"),  # 申告と、内容が、一致しない
        ("big.png", "image/png", PNG + b"0" * (5 * 1024 * 1024)),  # 5MB 超
    ],
)
def test_attachment_rejects_wrong_type_content_and_size_with_422(env, requester, tmp_path, name, ctype, data):
    env.ctx.settings = env.ctx.settings.__class__(**{**env.ctx.settings.__dict__, "attachment_dir": str(tmp_path)})
    t = env.create_ticket(requester)
    r = env.client.post(
        f"/api/tickets/{t['id']}/attachments", files={"file": (name, data, ctype)}, headers=env.headers(requester)
    )
    assert r.status_code == 422
    assert list(tmp_path.iterdir()) == []


def test_attachment_filename_cannot_escape_the_directory(env, requester, tmp_path):
    env.ctx.settings = env.ctx.settings.__class__(**{**env.ctx.settings.__dict__, "attachment_dir": str(tmp_path)})
    t = env.create_ticket(requester)
    r = env.client.post(
        f"/api/tickets/{t['id']}/attachments", files={"file": ("../../evil.png", PNG, "image/png")},
        headers=env.headers(requester),
    )
    assert r.status_code == 201 and r.json()["filename"] == "evil.png"
    assert all(p.parent == tmp_path for p in tmp_path.iterdir())


# --- REQ-SRCH-001・REQ-SRCH-002 検索と絞り込み ---
def test_search_matches_title_or_body_partially_and_only_own_for_requester(env, requester, agent):
    other = env.create_user("requester", "other")
    env.create_ticket(requester, title="VPN に、つながりません", body="自宅から")
    env.create_ticket(requester, title="印刷", body="プリンタの VPN 設定")
    env.create_ticket(other, title="VPN の、申請")
    env.create_ticket(requester, title="別件", body="なし")
    mine = env.client.get("/api/tickets?q=VPN", headers=env.headers(requester)).json()
    assert mine["total"] == 2
    assert env.client.get("/api/tickets?q=VPN", headers=env.headers(agent)).json()["total"] == 3


def test_search_treats_wildcards_literally(env, requester):
    env.create_ticket(requester, title="100% 完了")
    env.create_ticket(requester, title="100 件")
    assert env.client.get("/api/tickets?q=%25", headers=env.headers(requester)).json()["total"] == 1


def test_filter_by_status_category_and_unknown_status_is_422(env, requester, agent):
    a = env.create_ticket(requester, category="account")
    env.create_ticket(requester, category="device")
    set_status(env, agent, a["id"], "in_progress")
    headers = env.headers(agent)
    assert env.client.get("/api/tickets?status=in_progress", headers=headers).json()["total"] == 1
    assert env.client.get("/api/tickets?category=device", headers=headers).json()["total"] == 1
    assert env.client.get("/api/tickets", headers=headers).json()["total"] == 2
    assert env.client.get("/api/tickets?status=done", headers=headers).status_code == 422


def test_period_filter_uses_japan_time_dates_inclusive(env, requester, agent):
    """日付は、日本時間（決定 0025）。UTC の 2026-03-14 15:00 は、日本時間の 03-15 0 時。"""
    from datetime import UTC, datetime

    cases = {
        "前日 23:59": datetime(2026, 3, 14, 14, 59, tzinfo=UTC),   # 日本時間 3/14 23:59
        "当日 0:00": datetime(2026, 3, 14, 15, 0, tzinfo=UTC),     # 日本時間 3/15 00:00
        "当日 23:59": datetime(2026, 3, 15, 14, 59, tzinfo=UTC),   # 日本時間 3/15 23:59
        "翌日 0:00": datetime(2026, 3, 15, 15, 0, tzinfo=UTC),     # 日本時間 3/16 00:00
    }
    for title, moment in cases.items():
        env.clock.current = moment
        env.create_ticket(requester, title=title)
    r = env.client.get(
        "/api/tickets?created_from=2026-03-15&created_to=2026-03-15", headers=env.headers(agent)
    ).json()
    assert sorted(t["title"] for t in r["items"]) == ["当日 0:00", "当日 23:59"]


def test_page_number_is_limited_to_500(env, requester, agent):
    """決定 0041: 深いページは、読み飛ばしで、遅くなる。500 ページ（10,000 件）まで。超えると、422。"""
    headers = env.headers(agent)
    assert env.client.get("/api/tickets?page=500", headers=headers).status_code == 200
    r = env.client.get("/api/tickets?page=501", headers=headers)
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_audit_log_page_number_is_limited_to_500(env, admin):
    headers = env.headers(admin)
    assert env.client.get("/api/audit-logs?page=500", headers=headers).status_code == 200
    assert env.client.get("/api/audit-logs?page=501", headers=headers).status_code == 422
