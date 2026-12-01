import { FormEvent, useState } from "react";
import { ApiError, api } from "../api";
import { ErrorNotice } from "../ui";
import type { Role } from "../types";

// S01 ログイン・登録。失敗時は、どちらが誤りか示さない（REQ-AUTH-002）。429 は「しばらく、お待ちください」
export function Login({ onLoggedIn, notice }: { onLoggedIn: (token: string, role: Role) => void; notice: string | null }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [registered, setRegistered] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);

  const message = (e: unknown): string => {
    if (e instanceof ApiError && e.status === 429) return "しばらく、お待ちください。";
    if (e instanceof ApiError && e.status === 401) return "メールアドレスまたはパスワードが、正しくありません。";
    if (e instanceof ApiError && e.status === 409) return "登録できませんでした。入力を、確認してください。";
    if (e instanceof ApiError && e.status === 422) return "入力に誤りがあります。パスワードは、12 文字以上です。";
    return "通信に失敗しました。しばらくしてから、もう一度お試しください";
  };

  const submit = async (ev: FormEvent) => {
    ev.preventDefault();
    setErrorText(null);
    setRegistered(false);
    try {
      if (mode === "register") {
        await api.registerUser(email, password);
        setRegistered(true);
        setMode("login");
        return;
      }
      const t = await api.login(email, password);
      onLoggedIn(t.access_token, t.role);
    } catch (e) {
      // 文言は、この画面専用（どちらが誤りかを、示さない）
      setErrorText(message(e));
    }
  };

  return (
    <main>
      <form className="card" onSubmit={submit}>
        <h1>{mode === "login" ? "ログイン" : "新規登録"}</h1>
        {notice && <div className="info">{notice}</div>}
        {registered && <div className="info">登録しました。ログインしてください。</div>}
        <ErrorNotice message={errorText} />
        <label htmlFor="email">メールアドレス</label>
        <input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <label htmlFor="password">パスワード{mode === "register" && "（12 文字以上）"}</label>
        <input
          id="password"
          type="password"
          required
          minLength={mode === "register" ? 12 : undefined}
          maxLength={128}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <p>
          <button className="primary" type="submit">{mode === "login" ? "ログイン" : "登録"}</button>{" "}
          <button
            className="link"
            type="button"
            onClick={() => { setMode(mode === "login" ? "register" : "login"); setErrorText(null); }}
          >
            {mode === "login" ? "新規登録はこちら" : "ログインはこちら"}
          </button>
        </p>
      </form>
    </main>
  );
}
