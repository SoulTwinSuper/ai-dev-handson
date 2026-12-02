// API の呼び出し（operationId ごとに、1 つ）。エラーは、共通の形式（エラー設計）
import type {
  AiDraft, ApiErrorBody, AuditLog, Category, Page, Role, Ticket, TicketCounts, TicketDetail, TicketStatus, User,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, public body: ApiErrorBody | null) {
    super(body?.message ?? `HTTP ${status}`);
  }
}

let token: string | null = null;
let onUnauthorized: () => void = () => {};
export const setToken = (t: string | null) => { token = t; };
export const setUnauthorizedHandler = (f: () => void) => { onUnauthorized = f; };

async function call<T>(method: string, path: string, body?: unknown, form?: FormData): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const payload = form ?? (body === undefined ? undefined : JSON.stringify(body));
  const res = await fetch(path, { method, headers, body: payload });
  if (!res.ok) {
    let parsed: ApiErrorBody | null = null;
    try {
      parsed = (await res.json()).error;
    } catch {
      parsed = null;
    }
    // ログイン済みの 401（期限切れ）は、S01 へ戻す。ログイン自体の 401 は、画面で示す
    if (res.status === 401 && token) onUnauthorized();
    throw new ApiError(res.status, parsed);
  }
  return (await res.json()) as T;
}

const qs = (params: Record<string, string | number | undefined>): string => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export interface TicketQuery {
  q?: string;
  status?: string;
  category?: string;
  created_from?: string;
  created_to?: string;
  page?: number;
}

export const api = {
  login: (email: string, password: string) =>
    call<{ access_token: string; role: Role; expires_in: number }>("POST", "/api/auth/login", { email, password }),
  registerUser: (email: string, password: string) => call<User>("POST", "/api/auth/register", { email, password }),
  listTickets: (q: TicketQuery) => call<Page<Ticket>>("GET", `/api/tickets${qs({ ...q })}`),
  createTicket: (b: { title: string; body: string; category: Category }) => call<Ticket>("POST", "/api/tickets", b),
  getTicket: (id: number) => call<TicketDetail>("GET", `/api/tickets/${id}`),
  changeTicketStatus: (id: number, status: TicketStatus) =>
    call<Ticket>("PATCH", `/api/tickets/${id}/status`, { status }),
  assignTicket: (id: number, assignee_id: number) =>
    call<Ticket>("PUT", `/api/tickets/${id}/assignee`, { assignee_id }),
  addComment: (id: number, body: string) => call<unknown>("POST", `/api/tickets/${id}/comments`, { body }),
  uploadAttachment: (id: number, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return call<unknown>("POST", `/api/tickets/${id}/attachments`, undefined, form);
  },
  createAiDraft: (id: number) => call<AiDraft>("POST", `/api/tickets/${id}/ai-drafts`),
  approveAiDraft: (draftId: number, final_text: string, acknowledged_warnings = false) =>
    call<AiDraft>("POST", `/api/ai-drafts/${draftId}/approve`, { final_text, acknowledged_warnings }),
  listUsers: () => call<User[]>("GET", "/api/users"),
  updateUser: (id: number, b: { role?: Role; active?: boolean }) => call<User>("PATCH", `/api/users/${id}`, b),
  listAuditLogs: (page = 1) => call<Page<AuditLog>>("GET", `/api/audit-logs${qs({ page })}`),
  getTicketCounts: (created_from: string, created_to: string) =>
    call<TicketCounts>("GET", `/api/reports/ticket-counts${qs({ created_from, created_to })}`),
};

/** 利用者に見せるエラーの文。内部の情報は出さず、相関 ID だけを、問い合わせ用に添える */
export function describeError(e: unknown): string {
  if (!(e instanceof ApiError)) return "通信に失敗しました。しばらくしてから、もう一度お試しください";
  const cid = e.body?.correlation_id ? `（相関 ID: ${e.body.correlation_id}）` : "";
  const detail = e.body?.message ?? "";
  switch (e.status) {
    case 401: return `認証に失敗しました。${cid}`;
    case 403:
    case 404: return `見つからないか、権限がありません。${cid}`;
    case 409: return `操作できない状態です。画面を更新して確認してください。${detail}${cid}`;
    case 422: return `入力に誤りがあります。${detail}${cid}`;
    case 429: return "しばらく、お待ちください。";
    case 502: return `外部のサービスが応答しませんでした。もう一度お試しください。${cid}`;
    default: return `エラーが発生しました。${cid}`;
  }
}
