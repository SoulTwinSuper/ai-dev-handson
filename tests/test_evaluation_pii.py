"""評価（REQ-AI-005）: 個人情報のマスクが、どれだけ、正しく、働くか。件数（正解率・取りこぼし・過剰）で、示す。

AI の出力・個人情報の検出のように、「正しいか、間違いか」が、1 つに決まらないものは、
評価用のデータ（tests/pii_cases.py）を作り、**指標**で、測る。指標の目標は、受入基準に、書く。
`python -m tests.test_evaluation_pii` で、結果の一覧を、表示する。
"""
from app.adapters.ai import mask_pii
from tests.pii_cases import NEGATIVE, OUT_OF_SCOPE, POSITIVE

MARKERS = {"email": "[メール]", "phone": "[電話]"}
RECALL_TARGET = 1.0  # 取りこぼしは、個人情報の流出。目標は、全件
FALSE_POSITIVE_TARGET = 0  # 負例は、マスクしない（回答案の質を、守る）


def evaluate() -> dict:
    missed = [t for t, kind in POSITIVE if MARKERS[kind] not in mask_pii(t)[0]]
    over = [t for t in NEGATIVE if mask_pii(t)[1]]
    return {
        "positive": len(POSITIVE), "missed": missed,
        "recall": 1 - len(missed) / len(POSITIVE),
        "negative": len(NEGATIVE), "over_masked": over,
    }


def test_every_positive_case_is_masked_with_the_right_marker():
    result = evaluate()
    assert result["recall"] >= RECALL_TARGET, f"取りこぼし: {result['missed']}"


def test_original_values_do_not_remain_after_masking():
    for text, _ in POSITIVE:
        masked, _flag = mask_pii(text)
        assert "@" not in masked and "＠" not in masked
        digits = "".join(ch for ch in masked if ch.isdigit())
        assert len(digits) < 6, f"電話番号の数字が、残っている: {masked}"


def test_no_negative_case_is_masked():
    assert len(evaluate()["over_masked"]) <= FALSE_POSITIVE_TARGET, evaluate()["over_masked"]


def test_out_of_scope_items_are_documented_as_not_masked():
    """氏名・住所・郵便番号・カード番号は、要件の範囲外（決定 0032）。**対象を広げる時は、要件から、直す。**"""
    for text in OUT_OF_SCOPE:
        assert mask_pii(text) == (text, False)


if __name__ == "__main__":
    r = evaluate()
    print(f"正例 {r['positive']} 件のうち、取りこぼし {len(r['missed'])} 件（再現率 {r['recall']:.0%}）")
    for t in r["missed"]:
        print("  取りこぼし:", t)
    print(f"負例 {r['negative']} 件のうち、過剰なマスク {len(r['over_masked'])} 件")
    for t in r["over_masked"]:
        print("  過剰:", t)
