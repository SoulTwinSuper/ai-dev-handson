import { FormEvent, useState } from "react";
import { api } from "../api";
import { CATEGORY_LABEL } from "../labels";
import { validateTicketForm } from "../logic";
import { ErrorNotice, useAction } from "../ui";
import type { Category } from "../types";

// S04 問い合わせの新規作成（依頼者）
export function NewTicket({ opened, back }: { opened: (id: number) => void; back: () => void }) {
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [category, setCategory] = useState<Category>("account");
  const [formError, setFormError] = useState<string | null>(null);
  const action = useAction();

  const submit = async (ev: FormEvent) => {
    ev.preventDefault();
    const problem = validateTicketForm(title, body);
    setFormError(problem);
    if (problem) return;
    let createdId = 0;
    await action.run(async () => { createdId = (await api.createTicket({ title, body, category })).id; });
    if (createdId) opened(createdId);
  };

  return (
    <form className="card" onSubmit={submit}>
      <h1>問い合わせの新規作成</h1>
      <ErrorNotice message={formError ?? action.error} />
      <label htmlFor="title">件名（1〜100 文字）</label>
      <input id="title" value={title} maxLength={100} onChange={(e) => setTitle(e.target.value)} />
      <label htmlFor="body">本文（1〜5,000 文字）</label>
      <textarea id="body" rows={8} value={body} maxLength={5000} onChange={(e) => setBody(e.target.value)} />
      <label htmlFor="category">カテゴリ</label>
      <select id="category" value={category} onChange={(e) => setCategory(e.target.value as Category)}>
        {Object.entries(CATEGORY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
      <p>
        <button className="primary" type="submit" disabled={action.busy}>作成する</button>{" "}
        <button type="button" onClick={back}>戻る</button>
      </p>
    </form>
  );
}
