"""REQ-AI-001〜005・REQ-NTF-001・REQ-NTF-002 の、受入基準。"""
import pytest

from app.adapters.ai import AiRequest, MockAiAdapter, mask_pii


def in_progress_ticket(env, requester, agent, **kwargs):
    t = env.create_ticket(requester, **kwargs)
    env.client.patch(
        f"/api/tickets/{t['id']}/status", json={"status": "in_progress"}, headers=env.headers(agent)
    )
    return t


def create_draft(env, user, ticket_id):
    return env.client.post(f"/api/tickets/{ticket_id}/ai-drafts", headers=env.headers(user))


def approve(env, user, draft_id, text="承認する、最終の文です"):
    return env.client.post(
        f"/api/ai-drafts/{draft_id}/approve", json={"final_text": text}, headers=env.headers(user)
    )


# --- REQ-AI-001 回答案の作成 ---
def test_create_draft_is_unapproved_and_invisible_to_requester(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    r = create_draft(env, agent, t["id"])
    assert r.status_code == 201
    draft = r.json()
    assert draft["draft_text"] and draft["final_text"] is None and draft["approved_by"] is None
    detail = env.client.get(f"/api/tickets/{t['id']}", headers=env.headers(requester)).json()
    assert "ai_drafts" not in detail
    assert [c["body"] for c in detail["comments"]] == []  # 回答案は、依頼者の画面・コメントに、現れない


def test_requester_cannot_create_draft_403(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    assert create_draft(env, requester, t["id"]).status_code == 403


def test_create_draft_for_unknown_ticket_is_404(env, agent):
    assert create_draft(env, agent, 99999).status_code == 404


def test_ai_failure_is_502_and_nothing_is_saved(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    env.ai.fail = True
    r = create_draft(env, agent, t["id"])
    assert r.status_code == 502 and r.json()["error"]["code"] == "upstream_error"
    detail = env.client.get(f"/api/tickets/{t['id']}", headers=env.headers(agent)).json()
    assert detail["ai_drafts"] == [] and detail["status"] == "in_progress"  # 問い合わせは、変更されない
    env.ai.fail = False
    assert create_draft(env, agent, t["id"]).status_code == 201  # 担当者が、もう一度、押せる


@pytest.mark.parametrize("output", ["", "   \n "])
def test_empty_ai_output_is_treated_as_failure(env, requester, agent, output):
    t = in_progress_ticket(env, requester, agent)
    env.ai.text = output
    assert create_draft(env, agent, t["id"]).status_code == 502


def test_overlong_ai_output_is_truncated_to_2000_chars(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    env.ai.text = "あ" * 5000
    assert len(create_draft(env, agent, t["id"]).json()["draft_text"]) == 2000


# --- REQ-AI-005 個人情報のマスク ---
def test_mask_pii_replaces_emails_and_phone_numbers():
    text, masked = mask_pii("連絡先は taro@example.com か 03-1234-5678、090-1234-5678、09012345678 です")
    assert masked and "@" not in text and "1234" not in text
    assert text.count("[メール]") == 1 and text.count("[電話]") == 3
    assert mask_pii("個人情報は、ありません") == ("個人情報は、ありません", False)


def test_ai_receives_only_masked_text(env, requester, agent):
    t = in_progress_ticket(
        env, requester, agent, title="連絡先", body="taro@example.com / 03-1234-5678 に、連絡ください"
    )
    create_draft(env, agent, t["id"])
    request: AiRequest = env.ai.requests[-1]
    assert "taro@example.com" not in request.ticket_text and "03-1234-5678" not in request.ticket_text
    assert "[メール]" in request.ticket_text and "[電話]" in request.ticket_text


# --- REQ-AI-004 過去の回答例の参照 ---
def test_up_to_three_similar_resolved_tickets_are_referenced(env, requester, agent):
    solved = []
    for i in range(4):
        env.clock.advance(minutes=1)
        t = in_progress_ticket(env, requester, agent, title=f"過去の問い合わせ {i}", category="account")
        env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "resolved"}, headers=env.headers(agent))
        solved.append(t["id"])
    env.create_ticket(requester, title="別カテゴリ", category="device")
    current = in_progress_ticket(env, requester, agent, title="今の問い合わせ", category="account")
    draft = create_draft(env, agent, current["id"]).json()
    assert len(draft["similar_ticket_ids"]) == 3
    assert set(draft["similar_ticket_ids"]) <= set(solved) and current["id"] not in draft["similar_ticket_ids"]
    assert len(env.ai.requests[-1].similar_answers) == 3


def test_no_similar_ticket_gives_an_empty_list(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    assert create_draft(env, agent, t["id"]).json()["similar_ticket_ids"] == []


# --- REQ-AI-002・REQ-AI-003 承認 ---
def test_approval_adds_final_text_as_comment_and_resolves(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    draft = create_draft(env, agent, t["id"]).json()
    edited = "確認しました。再起動を、お試しください。"
    r = approve(env, agent, draft["id"], edited)
    assert r.status_code == 200
    body = r.json()
    assert body["final_text"] == edited and body["approved_by"] == agent["id"] and body["approved_at"]
    assert body["draft_text"] == draft["draft_text"]  # 元の案は、変更されない（I4）
    detail = env.client.get(f"/api/tickets/{t['id']}", headers=env.headers(requester)).json()
    assert detail["status"] == "resolved" and [c["body"] for c in detail["comments"]] == [edited]


def test_nothing_reaches_the_requester_without_approval(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    env.mail.sent.clear()  # 作成時の、担当者への通知は、除く
    create_draft(env, agent, t["id"])
    detail = env.client.get(f"/api/tickets/{t['id']}", headers=env.headers(requester)).json()
    assert detail["comments"] == [] and detail["status"] == "in_progress"
    assert env.mail.sent == []  # 承認するまで、依頼者には、何も届かない


def test_second_approval_is_409_and_does_not_change_anything(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    draft = create_draft(env, agent, t["id"]).json()
    assert approve(env, agent, draft["id"], "1 回目").status_code == 200
    other = env.create_user("agent", "second")
    r = approve(env, other, draft["id"], "2 回目")
    assert r.status_code == 409
    detail = env.client.get(f"/api/tickets/{t['id']}", headers=env.headers(agent)).json()
    assert [c["body"] for c in detail["comments"]] == ["1 回目"]
    assert detail["ai_drafts"][0]["final_text"] == "1 回目" and detail["ai_drafts"][0]["approved_by"] == agent["id"]


def test_approval_requires_in_progress_state(env, requester, agent):
    t = env.create_ticket(requester)  # 新規
    draft = create_draft(env, agent, t["id"]).json()
    assert approve(env, agent, draft["id"]).status_code == 409
    detail = env.client.get(f"/api/tickets/{t['id']}", headers=env.headers(agent)).json()
    assert detail["status"] == "new" and detail["ai_drafts"][0]["final_text"] is None  # 巻き戻っている


def test_approval_rejects_empty_or_too_long_text_and_unknown_draft(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    draft = create_draft(env, agent, t["id"]).json()
    assert approve(env, agent, draft["id"], "").status_code == 422
    assert approve(env, agent, draft["id"], "x" * 2001).status_code == 422
    assert approve(env, agent, 99999).status_code == 404


def test_requester_cannot_approve_403(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    draft = create_draft(env, agent, t["id"]).json()
    assert approve(env, requester, draft["id"]).status_code == 403


def test_approval_is_audited_with_the_actor(env, requester, agent, admin):
    t = in_progress_ticket(env, requester, agent)
    draft = create_draft(env, agent, t["id"]).json()
    approve(env, agent, draft["id"])
    logs = env.client.get("/api/audit-logs", headers=env.headers(admin)).json()["items"]
    assert any(i["action"] == "approve_draft" and i["actor_id"] == agent["id"] for i in logs)


# --- REQ-AI-003 回答案と最終文の記録（採用率の測定）---
def test_unedited_approval_can_be_told_from_edited(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    draft = create_draft(env, agent, t["id"]).json()
    approved = approve(env, agent, draft["id"], draft["draft_text"]).json()
    assert approved["final_text"] == approved["draft_text"]


# --- REQ-NTF-001・REQ-NTF-002 通知（コミット後・失敗しても本体は成功）---
def test_notification_after_resolution_goes_to_requester(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    env.mail.sent.clear()
    env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "resolved"}, headers=env.headers(agent))
    assert [m.to for m in env.mail.sent] == [requester["email"]]
    assert "本文" not in env.mail.sent[0].body and str(t["id"]) in env.mail.sent[0].subject


def test_new_ticket_notifies_all_active_staff(env, requester, agent, admin):
    env.mail.sent.clear()
    env.create_ticket(requester)
    assert sorted(m.to for m in env.mail.sent) == sorted([agent["email"], admin["email"]])


def test_mail_failure_does_not_fail_the_operation_and_is_retried_3_times(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    env.mail.sent.clear()
    env.mail.attempts = 0
    env.mail.fail_times = 99  # 送れない
    r = env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "resolved"}, headers=env.headers(agent))
    assert r.status_code == 200 and r.json()["status"] == "resolved"  # 本体は、成功
    assert env.mail.attempts == 4  # 最初の 1 回 + 再試行 3 回
    assert env.mail.sent == []


def test_mail_succeeds_on_a_later_retry(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    env.mail.sent.clear()
    env.mail.fail_times = 2
    env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "resolved"}, headers=env.headers(agent))
    assert len(env.mail.sent) == 1


def test_no_mail_is_sent_when_the_operation_is_rejected(env, requester, agent):
    t = env.create_ticket(requester)
    env.mail.sent.clear()
    r = env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "resolved"}, headers=env.headers(agent))
    assert r.status_code == 409 and env.mail.sent == []  # 取り消された処理の、通知を、送らない


def test_reopen_notifies_the_assignee(env, requester, agent):
    t = in_progress_ticket(env, requester, agent)
    env.client.patch(f"/api/tickets/{t['id']}/status", json={"status": "resolved"}, headers=env.headers(agent))
    env.mail.sent.clear()
    env.client.post(f"/api/tickets/{t['id']}/comments", json={"body": "まだです"}, headers=env.headers(requester))
    assert [m.to for m in env.mail.sent] == [agent["email"]]


def test_mock_adapter_is_the_default_and_needs_no_api_key():
    assert MockAiAdapter().generate(AiRequest(ticket_text="x"))
