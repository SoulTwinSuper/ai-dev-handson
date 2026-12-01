"""受け入れテスト: 業務フロー（To-Be。docs/concept/業務フロー_to-be.md）を、利用者の目で、端から端まで、通す。

単体の検査（要件ごと）と違い、ここでは「1 つの業務が、最初から最後まで、つながって動くか」を、確かめる。
各シナリオは、業務フローの図の経路と、例外の流れに、対応する。
"""
from datetime import timedelta

from app.jobs import auto_close


def api(env, user):
    h = env.headers(user)
    return lambda method, path, **kw: getattr(env.client, method)(path, headers=h, **kw)


def test_scenario_normal_flow_from_request_to_automatic_close(env, requester, agent, admin):
    """REQ-TKT-001・REQ-NTF-002・REQ-TKT-004・REQ-AI-001・REQ-AI-002・REQ-AI-003・REQ-NTF-001・REQ-TKT-008:
    作成 → 受付（担当者へ通知）→ 着手 → 回答案 → 編集 → 承認して返信 → 解決（依頼者へ通知）→ 7 日後に自動クローズ。"""
    req, ag, adm = api(env, requester), api(env, agent), api(env, admin)
    env.mail.sent.clear()

    t = req("post", "/api/tickets", json={
        "title": "VPN に、つながりません", "body": "昨日から、つながりません", "category": "account"}).json()
    assert t["status"] == "new"
    assert sorted(m.to for m in env.mail.sent) == sorted([agent["email"], admin["email"]])  # 担当者へ通知

    assert ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}).status_code == 200
    draft = ag("post", f"/api/tickets/{t['id']}/ai-drafts").json()
    assert req("get", f"/api/tickets/{t['id']}").json()["comments"] == []  # 承認まで、依頼者には、何も見えない

    edited = draft["draft_text"] + "（担当者が、手順を、追記しました）"
    env.mail.sent.clear()
    approved = ag("post", f"/api/ai-drafts/{draft['id']}/approve", json={"final_text": edited})
    assert approved.status_code == 200
    assert approved.json()["draft_text"] == draft["draft_text"] and approved.json()["final_text"] == edited

    seen = req("get", f"/api/tickets/{t['id']}").json()
    assert seen["status"] == "resolved" and [c["body"] for c in seen["comments"]] == [edited]
    assert [m.to for m in env.mail.sent] == [requester["email"]]  # 依頼者へ通知

    env.clock.advance(days=7)
    assert auto_close(env.ctx) == 1
    assert req("get", f"/api/tickets/{t['id']}").json()["status"] == "closed"

    actions = [i["action"] for i in adm("get", "/api/audit-logs").json()["items"]]
    for expected in ("create_ticket", "change_status", "approve_draft", "system_auto_close"):
        assert expected in actions  # 誰が・いつ・何をしたか、残っている


def test_scenario_requester_says_not_yet_and_the_ticket_returns_to_work(env, requester, agent):
    """REQ-TKT-006・REQ-NTF-001: 解決後に、依頼者が「まだ」と、コメント。
    → 対応中に戻り、担当者に通知。自動クローズされない。"""
    req, ag = api(env, requester), api(env, agent)
    t = env.create_ticket(requester)
    ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "in_progress"})
    ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "resolved"})
    env.mail.sent.clear()
    env.clock.advance(days=3)
    assert req("post", f"/api/tickets/{t['id']}/comments", json={"body": "まだ、直っていません"}).status_code == 201
    assert req("get", f"/api/tickets/{t['id']}").json()["status"] == "in_progress"
    assert [m.to for m in env.mail.sent] == [agent["email"]]
    env.clock.advance(days=30)
    assert auto_close(env.ctx) == 0  # 再依頼後は、閉じない
    ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "resolved"})
    assert req("get", f"/api/tickets/{t['id']}").json()["status"] == "resolved"  # もう一度、解決できる


def test_scenario_ai_is_down_and_the_agent_answers_by_hand(env, requester, agent):
    """例外の流れ（AI が応答しない）: エラーを表示し、担当者が自分で書いて、業務は、止まらない。"""
    req, ag = api(env, requester), api(env, agent)
    t = env.create_ticket(requester)
    ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "in_progress"})
    env.ai.fail = True
    r = ag("post", f"/api/tickets/{t['id']}/ai-drafts")
    assert r.status_code == 502 and "ご自身で" in r.json()["error"]["message"]
    assert ag("post", f"/api/tickets/{t['id']}/comments", json={"body": "再起動してください"}).status_code == 201
    assert ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "resolved"}).status_code == 200
    seen = req("get", f"/api/tickets/{t['id']}").json()
    assert seen["status"] == "resolved" and seen["comments"][-1]["body"] == "再起動してください"


def test_scenario_mail_is_down_and_the_work_continues(env, requester, agent):
    """例外の流れ（通知メールが、送れない）: 失敗は、記録され、問い合わせは、そのまま進む。"""
    ag = api(env, agent)
    env.mail.fail_times = 999
    t = env.create_ticket(requester)  # 通知は、全て失敗する
    assert ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}).status_code == 200
    assert ag("patch", f"/api/tickets/{t['id']}/status", json={"status": "resolved"}).status_code == 200
    assert env.mail.sent == []


def test_scenario_requesters_cannot_see_each_others_tickets_and_staff_see_everything(env, requester, agent):
    """REQ-AUTH-003: 依頼者は、自分の問い合わせだけ。担当者は、全て。"""
    other = env.create_user("requester", "other")
    mine = env.create_ticket(requester, title="私の件")
    theirs = env.create_ticket(other, title="他の人の件")
    titles = [i["title"] for i in api(env, requester)("get", "/api/tickets").json()["items"]]
    assert titles == ["私の件"]
    assert api(env, requester)("get", f"/api/tickets/{theirs['id']}").status_code == 404  # 存在も、教えない
    staff_titles = {i["title"] for i in api(env, agent)("get", "/api/tickets").json()["items"]}
    assert staff_titles == {"私の件", "他の人の件"} and mine["id"] != theirs["id"]


def test_scenario_search_finds_a_resolved_ticket_by_keyword_and_period(env, requester, agent):
    """REQ-SRCH-001・REQ-SRCH-002: 過去の問い合わせを、キーワードと期間で、探せる。"""
    ag = api(env, agent)
    env.create_ticket(requester, title="プリンタの紙詰まり", body="3 階の複合機")
    env.clock.advance(days=40)
    env.create_ticket(requester, title="パスワードを忘れた", body="ログインできない")
    found = ag("get", "/api/tickets?q=プリンタ").json()
    assert [i["title"] for i in found["items"]] == ["プリンタの紙詰まり"]
    recent = ag("get", f"/api/tickets?created_from={(env.clock.current - timedelta(days=1)).date()}").json()
    assert [i["title"] for i in recent["items"]] == ["パスワードを忘れた"]
