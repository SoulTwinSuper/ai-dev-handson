// 画面の文言（用語集に従う。画面設計 4）
import type { Category, Role, TicketStatus } from "./types";

export const STATUS_LABEL: Record<TicketStatus, string> = {
  new: "新規",
  in_progress: "対応中",
  resolved: "解決済み",
  closed: "クローズ",
};
export const CATEGORY_LABEL: Record<Category, string> = {
  account: "アカウント",
  device: "PC・周辺機器",
  application: "申請",
  other: "その他",
};
export const ROLE_LABEL: Record<Role, string> = {
  requester: "依頼者",
  agent: "担当者",
  admin: "管理者",
};
