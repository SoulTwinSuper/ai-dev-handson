import { useEffect, useState } from "react";
import { api } from "../api";
import { CATEGORY_LABEL, STATUS_LABEL } from "../labels";
import { NEXT_STATUS, WARNING_LABELS, assigneeLabel, formatDateTime, isStaff } from "../logic";
import { ErrorNotice, useAction, useLoad } from "../ui";
import type { AiDraft, TicketStatus, User } from "../types";
import type { Session } from "../App";

// S03 問い合わせの詳細（コメント・回答案）。ボタンは、ロールで隠す。ただし、権限の判断は、API
export function TicketDetailPage({ session, id, back }: { session: Session; id: number; back: () => void }) {
  const { data: t, error, reload } = useLoad(() => api.getTicket(id), [id]);
  const staff = isStaff(session.role);
  const comment = useAction();
  const status = useAction();
  const assign = useAction();
  const upload = useAction();
  const [commentText, setCommentText] = useState("");
  const [users, setUsers] = useState<User[]>([]);

  useEffect(() => {
    // 管理者だけが、利用者の一覧を取れる（決定 0029）。担当者の選択肢に使う
    if (session.role === "admin") api.listUsers().then(setUsers).catch(() => setUsers([]));
  }, [session.role]);

  if (error) {
    return (<><ErrorNotice message={error} /><button onClick={back}>一覧へ戻る</button></>);
  }
  if (!t) return <p className="muted">読み込み中…</p>;

  const staffUsers = users.filter((u) => u.active && isStaff(u.role));

  return (
    <>
      <p><button className="link" onClick={back}>← 一覧へ戻る</button></p>
      <section>
        <h1>{t.title}</h1>
        <p>
          <span className="badge">{STATUS_LABEL[t.status]}</span>　{CATEGORY_LABEL[t.category]}　担当者:{" "}
          {assigneeLabel(t.assignee_id, session.userId)}
        </p>
        <pre className="body">{t.body}</pre>
        <p className="muted">作成: {formatDateTime(t.created_at)}</p>
      </section>

      {staff && (
        <section>
          <h2>状態・担当者</h2>
          <ErrorNotice message={status.error ?? assign.error} />
          <div className="row">
            <div>
              <label htmlFor="next">状態の変更</label>
              <select
                id="next"
                value=""
                disabled={NEXT_STATUS[t.status].length === 0 || status.busy}
                onChange={(e) => e.target.value && status.run(
                  () => api.changeTicketStatus(t.id, e.target.value as TicketStatus), reload)}
              >
                <option value="">{NEXT_STATUS[t.status].length === 0 ? "変更できません" : "選んでください"}</option>
                {NEXT_STATUS[t.status].map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
              </select>
            </div>
            <div>
              <label htmlFor="assignee">担当者</label>
              <button
                disabled={assign.busy || t.status === "closed" || session.userId === null}
                onClick={() => session.userId !== null && assign.run(() => api.assignTicket(t.id, session.userId!), reload)}
              >
                自分を担当にする
              </button>
              {session.role === "admin" && (
                <select
                  id="assignee"
                  value=""
                  disabled={assign.busy || t.status === "closed"}
                  onChange={(e) => e.target.value && assign.run(() => api.assignTicket(t.id, Number(e.target.value)), reload)}
                >
                  <option value="">担当者を選ぶ</option>
                  {staffUsers.map((u) => <option key={u.id} value={u.id}>{u.email}</option>)}
                </select>
              )}
            </div>
          </div>
        </section>
      )}

      <section>
        <h2>コメント</h2>
        {t.comments.length === 0 && <p className="muted">コメントは、まだ、ありません。</p>}
        {t.comments.map((c) => (
          <div className="comment" key={c.id}>
            {c.body}
            <div className="muted">{formatDateTime(c.created_at)}</div>
          </div>
        ))}
        <ErrorNotice message={comment.error} />
        {t.status === "resolved" && (
          <div className="info">コメントを書くと、再依頼になります。</div>
        )}
        {t.status !== "closed" && (
          <>
            <label htmlFor="comment">コメント（1〜2,000 文字）</label>
            <textarea id="comment" rows={3} maxLength={2000} value={commentText}
              onChange={(e) => setCommentText(e.target.value)} />
            <p>
              <button className="primary" disabled={comment.busy || commentText.trim() === ""}
                onClick={() => comment.run(() => api.addComment(t.id, commentText),
                  async () => { setCommentText(""); await reload(); })}>
                コメントする
              </button>
            </p>
          </>
        )}
        {t.status === "closed" && <p className="muted">クローズ済みの問い合わせには、書き込めません。</p>}
        {t.status !== "closed" && (
          <p>
            <label htmlFor="file">添付（png・jpg・pdf、5MB 以下）</label>
            <input id="file" type="file" accept=".png,.jpg,.jpeg,.pdf" disabled={upload.busy}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void upload.run(() => api.uploadAttachment(t.id, f), reload);
                e.target.value = "";
              }} />
            <ErrorNotice message={upload.error} />
          </p>
        )}
      </section>

      {staff && <DraftSection ticketId={t.id} status={t.status} drafts={t.ai_drafts ?? []} reload={reload} />}
    </>
  );
}

// 回答案（未送信）。依頼者には、見えない。承認するまで、何も届かない
function DraftSection({ ticketId, status, drafts, reload }: {
  ticketId: number; status: TicketStatus; drafts: AiDraft[]; reload: () => Promise<void>;
}) {
  const create = useAction();
  return (
    <section>
      <h2>回答案（未送信）</h2>
      <ErrorNotice message={create.error} />
      <p>
        <button disabled={create.busy || status === "closed"} onClick={() => create.run(() => api.createAiDraft(ticketId), reload)}>
          {create.busy ? "作成中…" : "回答案を作る"}
        </button>
      </p>
      {drafts.length === 0 && <p className="muted">回答案は、まだ、ありません。</p>}
      {drafts.map((d) => <DraftCard key={d.id} draft={d} status={status} reload={reload} />)}
    </section>
  );
}

function DraftCard({ draft, status, reload }: { draft: AiDraft; status: TicketStatus; reload: () => Promise<void> }) {
  const [text, setText] = useState(draft.draft_text);
  const approve = useAction();
  const [acknowledged, setAcknowledged] = useState(false);
  const approved = draft.approved_at !== null;
  // 警告があるか、送信で、警告を指摘された（編集で、新しい URL などを、足した）時は、確認の明示が、必要（決定 0047）
  const needsAck = draft.warnings.length > 0 || (approve.error ?? "").includes("警告");
  return (
    <div className="draft">
      <div className="muted">
        {approved ? `承認済み（${formatDateTime(draft.approved_at!)}）` : "未送信（依頼者には、見えません）"}
        {draft.similar_ticket_ids.length > 0 && ` ／ 根拠: 類似の解決済み ${draft.similar_ticket_ids.map((i) => `#${i}`).join("、")}`}
      </div>
      {approved ? (
        <pre className="body">{draft.final_text}</pre>
      ) : (
        <>
          <ErrorNotice message={approve.error} />
          {draft.warnings.length > 0 && (
            <ul className="warnings" role="alert">
              {draft.warnings.map((w) => <li key={w}>⚠ {WARNING_LABELS[w]}</li>)}
            </ul>
          )}
          <textarea rows={6} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
          {needsAck && (
            <label>
              <input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} />
              {" "}警告の内容を、確認しました（送る文に、問題がないことを、見ました）
            </label>
          )}
          <p>
            <button
              className="primary"
              disabled={approve.busy || text.trim() === "" || status !== "in_progress" || (needsAck && !acknowledged)}
              onClick={() => {
                // 承認は、戻せない。確認してから送る
                if (window.confirm("承認して返信します。送った内容は、取り消せません。よろしいですか？")) {
                  void approve.run(() => api.approveAiDraft(draft.id, text, acknowledged), reload);
                }
              }}
            >
              承認して返信
            </button>
            {status !== "in_progress" && <span className="muted">　対応中の時だけ、承認できます。</span>}
          </p>
        </>
      )}
    </div>
  );
}
