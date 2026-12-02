// 画面の小さな判断の検査。状態の選択肢は、状態遷移表（文書）と照合する（画面は、業務ルールを持たない。決定 0030）
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { MAX_PAGE, NEXT_STATUS, WARNING_LABELS, assigneeLabel, formatDateTime, userIdFromToken, validateTicketForm } from "../src/logic";

describe("状態の選択肢は、状態遷移表（changeTicketStatus）と一致する", () => {
  const doc = readFileSync(resolve(__dirname, "../../docs/detail-design/状態遷移表.md"), "utf-8");
  const section = doc.split("## 1. 許される遷移")[1].split("## 2.")[0];
  const fromDoc: Record<string, string[]> = { new: [], in_progress: [], resolved: [], closed: [] };
  for (const line of section.split("\n")) {
    const cells = line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
    if (cells.length >= 3 && cells[0].startsWith("`") && cells[2].startsWith("`changeTicketStatus`")) {
      fromDoc[cells[0].replace(/`/g, "")].push(cells[1].replace(/`/g, ""));
    }
  }
  it("同じ", () => {
    const normalized = Object.fromEntries(Object.entries(fromDoc).map(([k, v]) => [k, [...v].sort()]));
    const ui = Object.fromEntries(Object.entries(NEXT_STATUS).map(([k, v]) => [k, [...v].sort()]));
    expect(ui).toEqual(normalized);
  });
});

describe("トークンから、利用者 ID を読む（表示だけ）", () => {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "");
  it("sub を整数で返す", () => {
    expect(userIdFromToken(`x.${b64({ sub: "42" })}.y`)).toBe(42);
  });
  it("壊れたトークンは null", () => {
    expect(userIdFromToken("broken")).toBeNull();
    expect(userIdFromToken(`x.${b64({ sub: "abc" })}.y`)).toBeNull();
  });
});

describe("担当者の表示（決定 0029）", () => {
  it("未割当・自分・他の担当者", () => {
    expect(assigneeLabel(null, 1)).toBe("未割当");
    expect(assigneeLabel(1, 1)).toBe("自分");
    expect(assigneeLabel(7, 1)).toBe("担当者 #7");
  });
});

describe("入力の事前確認（上限は、API と同じ）", () => {
  it("正常", () => expect(validateTicketForm("件名", "本文")).toBeNull());
  it("件名が、空・長すぎ", () => {
    expect(validateTicketForm("", "本文")).not.toBeNull();
    expect(validateTicketForm("あ".repeat(101), "本文")).not.toBeNull();
    expect(validateTicketForm("あ".repeat(100), "本文")).toBeNull();
  });
  it("本文が、空・長すぎ", () => {
    expect(validateTicketForm("件名", "  ")).not.toBeNull();
    expect(validateTicketForm("件名", "あ".repeat(5001))).not.toBeNull();
  });
});

describe("日時は、日本時間で表示する", () => {
  it("UTC 0:00 は、日本時間 9:00", () => {
    expect(formatDateTime("2026-03-15T00:00:00Z")).toContain("9:00");
  });
  it("タイムゾーンの無い値は、UTC として扱う", () => {
    expect(formatDateTime("2026-03-15T00:00:00")).toContain("9:00");
  });
});

describe("ページ送りの上限は、API の設計（OpenAPI）と一致する（決定 0041）", () => {
  it("同じ", () => {
    const spec = readFileSync(resolve(__dirname, "../../docs/basic-design/openapi.yaml"), "utf-8");
    const maximums = [...spec.matchAll(/name: page[\s\S]*?maximum: (\d+)/g)].map((m) => Number(m[1]));
    expect(maximums.length).toBeGreaterThan(0);
    for (const value of maximums) expect(value).toBe(MAX_PAGE);
  });
});

describe("回答案の警告（決定 0047）", () => {
  it("警告の文言は、API の enum の、全ての値に、ある", () => {
    const spec = readFileSync(resolve(__dirname, "../../docs/basic-design/openapi.yaml"), "utf-8");
    const block = spec.slice(spec.indexOf("    AiDraft:"), spec.indexOf("    ApproveRequest:"));
    const enumLine = /enum: \[([^\]]+)\]/.exec(block);
    expect(enumLine).not.toBeNull();
    const codes = enumLine![1].split(",").map((s) => s.trim());
    expect(Object.keys(WARNING_LABELS).sort()).toEqual([...codes].sort());
  });
});
