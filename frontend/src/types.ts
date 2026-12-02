// API の型（docs/basic-design/openapi.yaml の schemas）。項目名は、snake_case（決定 0012）
export type Role = "requester" | "agent" | "admin";
export type TicketStatus = "new" | "in_progress" | "resolved" | "closed";
export type Category = "account" | "device" | "application" | "other";

export interface Ticket {
  id: number;
  title: string;
  body: string;
  category: Category;
  status: TicketStatus;
  requester_id: number;
  assignee_id: number | null;
  created_at: string;
  updated_at: string;
}
export interface Comment {
  id: number;
  ticket_id: number;
  author_id: number;
  body: string;
  created_at: string;
}
export interface AiDraft {
  id: number;
  ticket_id: number;
  draft_text: string;
  final_text: string | null;
  approved_by: number | null;
  approved_at: string | null;
  similar_ticket_ids: number[];
  warnings: WarningCode[];
  created_at: string;
}
/** 出力の検査の警告（決定 0047）。AI の出力を、信じない */
export type WarningCode = "external_url" | "markdown_image" | "contact_info" | "instruction_echo" | "hidden_characters";
export interface TicketDetail extends Ticket {
  comments: Comment[];
  ai_drafts?: AiDraft[];
}
export interface Page<T> {
  items: T[];
  page: number;
  page_size: number;
  total: number;
}
export interface User {
  id: number;
  email: string;
  role: Role;
  active: boolean;
}
export interface AuditLog {
  id: number;
  actor_id: number | null;
  action: string;
  target_type: string;
  target_id: number;
  at: string;
}
export interface TicketCounts {
  by_status: Record<string, number>;
  by_category: Record<string, number>;
}
export interface ApiErrorBody {
  code: string;
  message: string;
  correlation_id: string;
}
