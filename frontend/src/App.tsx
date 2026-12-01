import { useEffect, useState } from "react";
import { setToken, setUnauthorizedHandler } from "./api";
import { isStaff, userIdFromToken } from "./logic";
import { ROLE_LABEL } from "./labels";
import type { Role } from "./types";
import { Admin } from "./pages/Admin";
import { Login } from "./pages/Login";
import { NewTicket } from "./pages/NewTicket";
import { Reports } from "./pages/Reports";
import { TicketDetailPage } from "./pages/TicketDetail";
import { TicketList } from "./pages/TicketList";

export interface Session {
  token: string;
  role: Role;
  userId: number | null;
}

// 画面遷移（画面設計 2）。URL は使わず、状態で持つ（小さな画面数のため）
export type View =
  | { name: "list" }
  | { name: "new" }
  | { name: "detail"; id: number }
  | { name: "admin" }
  | { name: "reports" };

const STORAGE_KEY = "helpdesk.session";

function restore(): Session | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}

export function App() {
  const [session, setSession] = useState<Session | null>(() => {
    const s = restore();
    if (s) setToken(s.token);
    return s;
  });
  const [view, setView] = useState<View>({ name: "list" });
  const [notice, setNotice] = useState<string | null>(null);

  const logout = (message?: string) => {
    setToken(null);
    sessionStorage.removeItem(STORAGE_KEY);
    setSession(null);
    setView({ name: "list" });
    setNotice(message ?? null);
  };

  useEffect(() => {
    // 401（期限切れ）を受けたら、S01 へ戻す
    setUnauthorizedHandler(() => logout("ログインの期限が切れました。もう一度、ログインしてください"));
  }, []);

  if (!session) {
    return (
      <Login
        notice={notice}
        onLoggedIn={(token, role) => {
          setToken(token);
          const s: Session = { token, role, userId: userIdFromToken(token) };
          sessionStorage.setItem(STORAGE_KEY, JSON.stringify(s));
          setSession(s);
          setNotice(null);
          setView({ name: "list" });
        }}
      />
    );
  }

  return (
    <>
      <header>
        <h1>社内ヘルプデスク</h1>
        <button className="link" onClick={() => setView({ name: "list" })}>問い合わせ一覧</button>
        {session.role === "requester" && (
          <button className="link" onClick={() => setView({ name: "new" })}>新規作成</button>
        )}
        {session.role === "admin" && (
          <>
            <button className="link" onClick={() => setView({ name: "admin" })}>管理</button>
            <button className="link" onClick={() => setView({ name: "reports" })}>集計</button>
          </>
        )}
        <span className="who">{ROLE_LABEL[session.role]}</span>
        <button className="link" onClick={() => logout()}>ログアウト</button>
      </header>
      <main>
        {view.name === "list" && (
          <TicketList session={session} open={(id) => setView({ name: "detail", id })} />
        )}
        {view.name === "new" && (
          <NewTicket opened={(id) => setView({ name: "detail", id })} back={() => setView({ name: "list" })} />
        )}
        {view.name === "detail" && (
          <TicketDetailPage session={session} id={view.id} back={() => setView({ name: "list" })} />
        )}
        {view.name === "admin" && session.role === "admin" && <Admin session={session} />}
        {view.name === "reports" && session.role === "admin" && <Reports />}
        {!isStaff(session.role) && (view.name === "admin" || view.name === "reports") && (
          <div className="error">この画面を、見る権限が、ありません。</div>
        )}
      </main>
    </>
  );
}
