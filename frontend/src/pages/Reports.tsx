import { FormEvent, useState } from "react";
import { api } from "../api";
import { CATEGORY_LABEL, STATUS_LABEL } from "../labels";
import { ErrorNotice, useAction } from "../ui";
import type { TicketCounts } from "../types";

// S06 集計（期間を指定して、状態別・カテゴリ別の件数）。日付は、日本時間の日付（決定 0025）
export function Reports() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [counts, setCounts] = useState<TicketCounts | null>(null);
  const action = useAction();

  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    void action.run(async () => setCounts(await api.getTicketCounts(from, to)));
  };

  return (
    <section>
      <h1>集計</h1>
      <form className="row" onSubmit={submit}>
        <div><label htmlFor="from">期間（から）</label>
          <input id="from" type="date" required value={from} onChange={(e) => setFrom(e.target.value)} /></div>
        <div><label htmlFor="to">期間（まで）</label>
          <input id="to" type="date" required value={to} onChange={(e) => setTo(e.target.value)} /></div>
        <div><button className="primary" type="submit" disabled={action.busy}>集計する</button></div>
      </form>
      <ErrorNotice message={action.error} />
      {counts && (
        <div className="row">
          <table>
            <thead><tr><th>状態</th><th>件数</th></tr></thead>
            <tbody>
              {Object.entries(counts.by_status).map(([k, v]) => (
                <tr key={k}><td>{STATUS_LABEL[k as keyof typeof STATUS_LABEL] ?? k}</td><td>{v}</td></tr>
              ))}
            </tbody>
          </table>
          <table>
            <thead><tr><th>カテゴリ</th><th>件数</th></tr></thead>
            <tbody>
              {Object.entries(counts.by_category).map(([k, v]) => (
                <tr key={k}><td>{CATEGORY_LABEL[k as keyof typeof CATEGORY_LABEL] ?? k}</td><td>{v}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
