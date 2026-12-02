"""AI の回答案の、運用の評価（運用・保守編 第 6 章。要件 NFR-AI-001。決定 0057）。

**採用率**（作成した回答案のうち、承認された割合）・**編集量**（回答案と、最終文の、違いの大きさ）・**警告の率**・**承認までの時間**を、
データベースから、数える。**本文は、出力しない**（件数と割合だけ。個人情報を、含まない）。
限界: **「質」そのものでは、ない。** 採用率が、高くても、人が、確認せずに、承認している
かもしれない（編集量・承認までの時間と、見る）。
人による採点（回帰の評価）は、別の、仕組み（docs/ops/AIの運用評価.md）。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AiDraft, Ticket


@dataclass
class AiMetrics:
    drafts: int = 0
    approved: int = 0
    with_warnings: int = 0
    unchanged: int = 0  # 回答案を、そのまま、承認（編集量 0）
    edit_ratio_sum: float = 0.0
    seconds_sum: float = 0.0
    by_category: dict[str, tuple[int, int]] = None  # type: ignore[assignment]  # category → (件数, 承認)

    @property
    def approval_rate(self) -> float | None:
        return self.approved / self.drafts if self.drafts else None

    @property
    def warning_rate(self) -> float | None:
        return self.with_warnings / self.drafts if self.drafts else None

    @property
    def unchanged_rate(self) -> float | None:
        return self.unchanged / self.approved if self.approved else None

    @property
    def mean_edit_ratio(self) -> float | None:
        return self.edit_ratio_sum / self.approved if self.approved else None

    @property
    def mean_minutes_to_approve(self) -> float | None:
        return self.seconds_sum / self.approved / 60 if self.approved else None


def edit_ratio(draft_text: str, final_text: str) -> float:
    """0 ＝ 同じ。1 ＝ 全く、違う（difflib の、類似度の、補数）。"""
    return 1.0 - SequenceMatcher(None, draft_text, final_text).ratio()


def compute(db: Session, since: datetime | None = None) -> AiMetrics:
    metrics = AiMetrics(by_category={})
    query = select(AiDraft, Ticket.category).join(Ticket, Ticket.id == AiDraft.ticket_id)
    if since:
        query = query.where(AiDraft.created_at >= since)
    for draft, category in db.execute(query):
        metrics.drafts += 1
        total, approved = metrics.by_category.get(category, (0, 0))
        if draft.warnings:
            metrics.with_warnings += 1
        if draft.approved_at is not None and draft.final_text is not None:
            metrics.approved += 1
            ratio = edit_ratio(draft.draft_text, draft.final_text)
            metrics.edit_ratio_sum += ratio
            if ratio == 0:
                metrics.unchanged += 1
            metrics.seconds_sum += (draft.approved_at - draft.created_at).total_seconds()
            approved += 1
        metrics.by_category[category] = (total + 1, approved)
    return metrics


def render(m: AiMetrics) -> str:
    def pct(value: float | None) -> str:
        return "—" if value is None else f"{value:.0%}"

    lines = [
        f"回答案: 作成 {m.drafts} 件・承認 {m.approved} 件（採用率 {pct(m.approval_rate)}）",
        f"警告つき: {m.with_warnings} 件（{pct(m.warning_rate)}）",
        f"承認のうち、そのまま（編集なし）: {m.unchanged} 件（{pct(m.unchanged_rate)}）",
        "平均の編集量: "
        + ("—" if m.mean_edit_ratio is None else f"{m.mean_edit_ratio:.0%}（0% ＝ 同じ・100% ＝ 全く違う）"),
        "平均の、承認までの時間: "
        + ("—" if m.mean_minutes_to_approve is None else f"{m.mean_minutes_to_approve:.1f} 分"),
    ]
    for category, (total, approved) in sorted(m.by_category.items()):
        lines.append(f"  {category}: 作成 {total}・承認 {approved}")
    lines.append(
        "注意: 採用率は、質ではない。『そのまま』の率が、高く、承認までが、極端に、短い時は、"
        "確認が、形だけに、なっていないかを、見る"
    )
    return "\n".join(lines)
