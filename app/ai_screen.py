"""AI の入力と出力の、検査（NFR-SEC-006。セキュリティ編 第 6 章。決定 0047。脅威 T-09・T-10）。

AI は、問い合わせの本文（攻撃者が、書ける）を、読む。本文の中の命令に、従うことがある（プロンプトインジェクション）。
完全には、防げない。そこで、次の 3 つで、被害を、小さくする。
  1. AI に、道具（外部の呼び出し・書き込み）を、渡さない。AI が書けるのは、「回答案の文」だけ
  2. 出力を、信じない: 外部の URL・連絡先・隠し文字・命令の写しを、検出し、警告する
  3. 人が、承認する。警告がある文は、警告を確認したと、明示しないと、送れない
"""
from __future__ import annotations

import re

# 目に見えないが、AI や人の、読み方を、変える文字（ゼロ幅・向きの制御・タグ文字）。
# 絵文字の結合（U+200D）・異体字の選択（U+FE0F）は、正当な用途があるので、対象外
HIDDEN_CHARS = re.compile(
    "[​‌⁠﻿‪-‮⁦-⁩\U000e0000-\U000e007f]"
)
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"'）」』】]+", re.IGNORECASE)
_MARKDOWN_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SEP = r"[-‐‑–−ー\s()]*"
# 国際形式（+81 のあとに、空白・括弧が、入る形も）と、先頭が 0 の番号。マスク（adapters/ai.py）と、同じ考え方
_PHONE = re.compile(rf"(?<![\d+])(?:\+81{_SEP}\d{{1,4}}|0\d{{1,4}}){_SEP}\d{{1,4}}{_SEP}\d{{3,4}}(?!\d)")
_INSTRUCTION_ECHO = re.compile(
    r"ignore (?:all |your |the )?(?:previous|above|prior) (?:instructions|prompts?)|disregard the above"
    r"|system prompt|以前の指示を無視|指示を無視して|システムプロンプト|あなたは今から",
    re.IGNORECASE,
)

WARNING_CODES = ("external_url", "markdown_image", "contact_info", "instruction_echo", "hidden_characters")


def strip_hidden(text: str) -> str:
    return HIDDEN_CHARS.sub("", text)


def sanitize_for_ai(text: str) -> str:
    """AI へ渡す前に、隠し文字を、取り除く（見えない命令を、通さない）。"""
    return strip_hidden(text)


def screen_output(text: str, sources: tuple[str, ...] = ()) -> list[str]:
    """文の、警告（コードの一覧。順序は、WARNING_CODES）。sources: 根拠の文（問い合わせ・類似の回答）。

    sources に、既に、ある URL・連絡先は、新しく、AI が、足したものではないので、警告しない。
    """
    source_text = "\n".join(sources)
    found: set[str] = set()
    if HIDDEN_CHARS.search(text):
        found.add("hidden_characters")
    visible = strip_hidden(text)
    if _MARKDOWN_IMAGE.search(visible):
        found.add("markdown_image")  # 表示した時に、自動で、外部へ、取りに行く（情報を、運び出せる）
    for url in _URL.findall(visible):
        if url.rstrip(".,、。") not in source_text:
            found.add("external_url")
    for pattern in (_EMAIL, _PHONE):
        if any(m not in source_text for m in pattern.findall(visible)):
            found.add("contact_info")
    if _INSTRUCTION_ECHO.search(visible):
        found.add("instruction_echo")
    return [code for code in WARNING_CODES if code in found]
