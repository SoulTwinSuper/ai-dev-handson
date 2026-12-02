// 画面の、小さな、判断。業務ルールではなく、表示のため。権限・遷移の判断は、API（決定 0007・0030）
import type { Role, TicketStatus, WarningCode } from "./types";

/** ページ送りの上限（API と同じ。決定 0041）。10,000 件を超える時は、絞り込む */
export const MAX_PAGE = 500;

/** 状態の変更で、選択肢に出す次の状態。状態遷移表（changeTicketStatus）と、同じ。テストで、文書と照合する */
export const NEXT_STATUS: Record<TicketStatus, TicketStatus[]> = {
  new: ["in_progress"],
  in_progress: ["resolved"],
  resolved: ["closed", "in_progress"],
  closed: [],
};

/** トークンの sub（利用者 ID）。表示にだけ使う（署名は、検証しない。判断は、API）。読めない時は null */
export function userIdFromToken(token: string): number | null {
  try {
    const part = token.split(".")[1];
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/"));
    const id = Number(JSON.parse(json).sub);
    return Number.isInteger(id) ? id : null;
  } catch {
    return null;
  }
}

/** 担当者の表示（決定 0029）。表示名は、ない */
export function assigneeLabel(assigneeId: number | null, myId: number | null): string {
  if (assigneeId === null) return "未割当";
  if (assigneeId === myId) return "自分";
  return `担当者 #${assigneeId}`;
}

export const isStaff = (role: Role): boolean => role === "agent" || role === "admin";

/** 画面の入力の、事前の確認（API の検証と、同じ上限。最終の判断は、API）。問題なければ null */
export function validateTicketForm(title: string, body: string): string | null {
  if (title.trim().length < 1 || title.length > 100) return "件名は、1〜100 文字で、入力してください";
  if (body.trim().length < 1 || body.length > 5000) return "本文は、1〜5,000 文字で、入力してください";
  return null;
}

/** JST（日本時間）の、表示用の、日時 */
export function formatDateTime(iso: string): string {
  const hasZone = iso.endsWith("Z") || /[+-]\d\d:\d\d$/.test(iso);
  return new Date(hasZone ? iso : `${iso}Z`).toLocaleString("ja-JP", { timeZone: "Asia/Tokyo", hour12: false });
}

/** 回答案の警告の、表示の文（決定 0047）。コードは、API の enum と、同じ */
export const WARNING_LABELS: Record<WarningCode, string> = {
  external_url: "根拠にない、外部の URL が、含まれています",
  markdown_image: "画像の埋め込みが、含まれています（表示した時に、外部へ、自動で、取りに行きます）",
  contact_info: "根拠にない、メールアドレス・電話番号が、含まれています",
  instruction_echo: "命令文の写しが、含まれています（問い合わせの、命令に、従った可能性）",
  hidden_characters: "見えない文字が、含まれていました（取り除きました）",
};
