"""AI サービス（IF-002。連携仕様書）。アダプタの裏（決定 0009）。モックと本物を、設定で切り替える。

個人情報は、マスクしてから、渡す（REQ-AI-005）。AI の出力は、そのまま、信じない（長さ・空の検証）。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.errors import UpstreamFailed

AI_TIMEOUT_SECONDS = 30
MAX_DRAFT_LENGTH = 2000

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# 区切り: ハイフン類・空白・括弧。国際形式（+81）、先頭が 0 の番号（固定・携帯・フリーダイヤル）
_SEP = r"[-‐‑–−ー\s()]*"
_PHONE = re.compile(rf"(?<![\d+])(?:\+81{_SEP}\d{{1,4}}|0\d{{1,4}}){_SEP}\d{{1,4}}{_SEP}\d{{3,4}}(?!\d)")


def mask_pii(text: str) -> tuple[str, bool]:
    """メールアドレス・電話番号の形式を、置き換える（決定 0032）。戻り値: (マスク後の文, マスクしたか)。

    全角の文字（＠・数字・ハイフン）は、半角に直してから、探す（NFKC）。氏名・住所・郵便番号・カード番号は、対象外。
    """
    normalized = unicodedata.normalize("NFKC", text)
    masked = _EMAIL.sub("[メール]", normalized)
    masked = _PHONE.sub("[電話]", masked)
    return (masked, True) if masked != normalized else (text, False)


@dataclass(frozen=True)
class AiRequest:
    ticket_text: str  # マスク後
    similar_answers: list[str] = field(default_factory=list)  # マスク後（最大 3 件）


class AiAdapterError(Exception):
    pass


class AiAdapter(Protocol):
    def generate(self, request: AiRequest) -> str: ...


class MockAiAdapter:
    """固定の回答を返す（API キーなしで、全巻の実習が動く）。失敗・遅延を、再現できる（テスト用）。"""

    def __init__(self, fail: bool = False, text: str | None = None):
        self.fail = fail
        self.text = text
        self.requests: list[AiRequest] = []

    def generate(self, request: AiRequest) -> str:
        self.requests.append(request)
        if self.fail:
            raise AiAdapterError("mock failure")
        if self.text is not None:
            return self.text
        return (
            "お問い合わせありがとうございます。内容を確認しました。"
            "担当者が、確認のうえ、改めて、ご連絡します。（これは、モックの回答案です）"
        )


class HttpAiAdapter:
    def __init__(self, url: str, api_key: str, client: httpx.Client | None = None):
        self.url, self.api_key = url, api_key
        self.client = client or httpx.Client(timeout=AI_TIMEOUT_SECONDS)

    def generate(self, request: AiRequest) -> str:
        try:
            response = self.client.post(
                self.url,
                json={"ticket_text": request.ticket_text, "similar_answers": request.similar_answers},
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            response.raise_for_status()
            return str(response.json()["draft_text"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise AiAdapterError(type(exc).__name__) from exc


def validate_output(text: str) -> str:
    """AI の出力を、検証する（空は、失敗。長すぎるものは、切り詰め）。"""
    cleaned = (text or "").strip()
    if not cleaned:
        raise UpstreamFailed("AI サービスの応答が、空でした")
    return cleaned[:MAX_DRAFT_LENGTH]
