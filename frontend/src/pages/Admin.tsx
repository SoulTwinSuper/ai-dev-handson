import { useState } from "react";
import { api } from "../api";
import { ROLE_LABEL } from "../labels";
import { MAX_PAGE, formatDateTime } from "../logic";
import { ErrorNotice, useAction, useLoad } from "../ui";
import type { Role } from "../types";
import type { Session } from "../App";

// S05 管理（利用者・監査ログ）。最後の管理者は、変更できない（API が 409 を返す）
export function Admin({ session }: { session: Session }) {
  const users = useLoad(() => api.listUsers(), []);
  const [page, setPage] = useState(1);
  const logs = useLoad(() => api.listAuditLogs(page), [page]);
  const action = useAction();
  const lastPage = logs.data ? Math.min(MAX_PAGE, Math.max(1, Math.ceil(logs.data.total / logs.data.page_size))) : 1;

  return (
    <>
      <section>
        <h1>利用者</h1>
        <ErrorNotice message={users.error ?? action.error} />
        <table>
          <thead><tr><th>メール</th><th>ロール</th><th>有効</th><th></th></tr></thead>
          <tbody>
            {users.data?.map((u) => (
              <tr key={u.id}>
                <td>{u.email}{u.id === session.userId && "（自分）"}</td>
                <td>
                  <select
                    aria-label={`${u.email} のロール`}
                    value={u.role}
                    disabled={action.busy}
                    onChange={(e) => action.run(() => api.updateUser(u.id, { role: e.target.value as Role }), users.reload)}
                  >
                    {Object.entries(ROLE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </td>
                <td>{u.active ? "有効" : "無効"}</td>
                <td>
                  <button disabled={action.busy}
                    onClick={() => action.run(() => api.updateUser(u.id, { active: !u.active }), users.reload)}>
                    {u.active ? "無効にする" : "有効にする"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section>
        <h1>監査ログ（新しい順）</h1>
        <ErrorNotice message={logs.error} />
        <table>
          <thead><tr><th>日時</th><th>操作した人</th><th>操作</th><th>対象</th></tr></thead>
          <tbody>
            {logs.data?.items.map((l) => (
              <tr key={l.id}>
                <td>{formatDateTime(l.at)}</td>
                <td>{l.actor_id === null ? "システム" : `#${l.actor_id}`}</td>
                <td>{l.action}</td>
                <td>{l.target_type} #{l.target_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted">
          <button disabled={page <= 1} onClick={() => setPage(page - 1)}>前へ</button> {page} / {lastPage}{" "}
          <button disabled={page >= lastPage} onClick={() => setPage(page + 1)}>次へ</button>
        </p>
      </section>
    </>
  );
}
