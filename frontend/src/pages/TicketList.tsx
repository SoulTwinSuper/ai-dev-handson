import { useState } from "react";
import { api } from "../api";
import { CATEGORY_LABEL, STATUS_LABEL } from "../labels";
import { MAX_PAGE, assigneeLabel, formatDateTime } from "../logic";
import { ErrorNotice, useLoad } from "../ui";
import type { Session } from "../App";

// S02 問い合わせの一覧・検索。1 ページ 20 件、新しい順（API が決める）
export function TicketList({ session, open }: { session: Session; open: (id: number) => void }) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [page, setPage] = useState(1);
  const [applied, setApplied] = useState({ q: "", status: "", category: "", from: "", to: "" });

  const { data, error, loading } = useLoad(
    () => api.listTickets({ q: applied.q, status: applied.status, category: applied.category,
      created_from: applied.from, created_to: applied.to, page }),
    [applied, page],
  );
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const lastPage = Math.min(pages, MAX_PAGE); // 500 ページ（10,000 件）まで（決定 0041）

  return (
    <>
      <section>
        <form
          className="row"
          onSubmit={(e) => { e.preventDefault(); setPage(1); setApplied({ q, status, category, from, to }); }}
        >
          <div><label htmlFor="q">キーワード</label>
            <input id="q" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} /></div>
          <div><label htmlFor="status">状態</label>
            <select id="status" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">すべて</option>
              {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></div>
          <div><label htmlFor="category">カテゴリ</label>
            <select id="category" value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">すべて</option>
              {Object.entries(CATEGORY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select></div>
          <div><label htmlFor="from">作成日（から）</label>
            <input id="from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
          <div><label htmlFor="to">作成日（まで）</label>
            <input id="to" type="date" value={to} onChange={(e) => setTo(e.target.value)} /></div>
          <div><button className="primary" type="submit">検索</button></div>
        </form>
      </section>
      <ErrorNotice message={error} />
      <section>
        {loading && <p className="muted">読み込み中…</p>}
        {data && data.items.length === 0 && <p>該当する問い合わせは、ありません。</p>}
        {data && data.items.length > 0 && (
          <table>
            <thead>
              <tr><th>件名</th><th>状態</th><th>カテゴリ</th><th>作成日時</th><th>担当者</th></tr>
            </thead>
            <tbody>
              {data.items.map((t) => (
                <tr key={t.id}>
                  <td><button className="link" onClick={() => open(t.id)}>{t.title}</button></td>
                  <td><span className="badge">{STATUS_LABEL[t.status]}</span></td>
                  <td>{CATEGORY_LABEL[t.category]}</td>
                  <td>{formatDateTime(t.created_at)}</td>
                  <td>{assigneeLabel(t.assignee_id, session.userId)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && (
          <p className="muted">
            全 {data.total} 件{pages > MAX_PAGE && "（10,000 件を超えるため、絞り込んでください）"}　<button disabled={page <= 1} onClick={() => setPage(page - 1)}>前へ</button>{" "}
            {page} / {lastPage}{" "}
            <button disabled={page >= lastPage} onClick={() => setPage(page + 1)}>次へ</button>
          </p>
        )}
      </section>
    </>
  );
}
