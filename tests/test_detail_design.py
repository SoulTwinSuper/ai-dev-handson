"""詳細設計の「型」を、自動で確かめる（v0.6）。
状態遷移表、処理詳細、エラー処理設計、ログ設計、連携仕様書の、整合。"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DD = ROOT / "docs" / "detail-design"
BD = ROOT / "docs" / "basic-design"
REQ = ROOT / "docs" / "requirements" / "要件定義書.md"

STATUSES = {"new", "in_progress", "resolved", "closed"}
ALLOWED = {
    ("new", "in_progress"),
    ("in_progress", "resolved"),
    ("resolved", "closed"),
    ("resolved", "in_progress"),
}


def text(name):
    return (DD / name).read_text(encoding="utf-8")


def operation_ids():
    spec = yaml.safe_load((BD / "openapi.yaml").read_text(encoding="utf-8"))
    ids = set()
    for item in spec["paths"].values():
        for method, op in item.items():
            if method in {"get", "post", "put", "patch", "delete"}:
                ids.add(op["operationId"])
    return ids


def table_rows(markdown, header_start):
    """見出し行（header_start で始まる）の下の表の、行（セルの一覧）を返す。"""
    lines = markdown.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(header_start):
            rows = []
            for row in lines[i + 2:]:
                if not row.startswith("|"):
                    break
                rows.append([c.strip() for c in row.strip().strip("|").split("|")])
            return rows
    raise AssertionError(f"表が見つからない: {header_start}")


def test_allowed_transitions_match_domain_model():
    """状態遷移表の「許される遷移」が、ドメインモデルの 4 つと、一致する。"""
    rows = table_rows(text("状態遷移表.md"), "| 現在の状態 | 次の状態 | 操作 |")
    pairs = set()
    for cells in rows:
        cur, nxt = cells[0].strip("`"), cells[1].strip("`")
        assert cur in STATUSES and nxt in STATUSES, f"不明な状態: {cells[:2]}"
        pairs.add((cur, nxt))
    assert pairs == ALLOWED


def test_transition_operations_exist():
    ids = operation_ids() | {"auto_close"}
    rows = table_rows(text("状態遷移表.md"), "| 現在の状態 | 次の状態 | 操作 |")
    for cells in rows:
        op = re.match(r"`([A-Za-z_]+)`", cells[2]).group(1)
        assert op in ids, f"存在しない操作: {op}"


def test_closed_state_has_no_outgoing_transition():
    rows = table_rows(text("状態遷移表.md"), "| 現在の状態 | 次の状態 | 操作 |")
    assert all(cells[0].strip("`") != "closed" for cells in rows)


def test_every_operation_has_processing_spec():
    """全ての操作（operationId）が、処理詳細の一覧に、ある。"""
    body = text("処理詳細.md")
    listed = set(re.findall(r"^\| `([a-z][A-Za-z]+)` \|", body, re.M))
    assert operation_ids() <= listed, f"処理詳細にない操作: {sorted(operation_ids() - listed)}"


def test_processing_spec_references_existing_operations_only():
    body = text("処理詳細.md")
    listed = set(re.findall(r"^\| `([a-z][A-Za-z]+)` \|", body, re.M))
    assert listed <= operation_ids(), f"存在しない操作: {sorted(listed - operation_ids())}"


def test_sequence_diagrams_reference_existing_operations():
    body = text("シーケンス図.md")
    for op in re.findall(r"（`([a-z][A-Za-z]+)`）", body):
        assert op in operation_ids(), f"存在しない操作: {op}"


def test_error_handling_covers_all_documented_response_codes():
    """エラー設計の応答コードが、全て、例外の種類に、対応している。"""
    doc = (BD / "エラー設計.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| \*\*(\d{3})\*\*", doc, re.M))
    mapped = set(re.findall(r"^\|[^|]+\|\s*\*\*(\d{3})\*\*", text("エラー処理設計.md"), re.M))
    assert documented <= mapped, f"例外に対応していない応答コード: {sorted(documented - mapped)}"


def test_error_handling_forbids_swallowing_exceptions():
    assert "握り潰さない" in text("エラー処理設計.md")


def test_audit_actions_in_log_design_cover_data_model():
    """論理 ER に書いた監査ログの操作が、ログ設計の一覧に、全て、ある。"""
    er = (BD / "論理ER.md").read_text(encoding="utf-8")
    actions = set(re.findall(r"(create_ticket|change_status|assign|approve_draft|change_role)", er))
    log = text("ログ設計.md")
    for a in actions:
        assert f"`{a}`" in log, f"ログ設計にない監査の操作: {a}"
    assert "`system_auto_close`" in log


def test_log_design_never_outputs_secrets():
    """出力する項目に、機密（パスワード・トークン・メール）が、含まれない。"""
    section = text("ログ設計.md").split("## 4. 主な出来事")[1].split("## 5.")[0]
    for word in ("password", "token", "email", "secret"):
        assert word not in section.lower(), f"ログの出力項目に、機密の語: {word}"
    assert "出力しない情報" in text("ログ設計.md")


def test_log_design_has_correlation_id():
    assert "correlation_id" in text("ログ設計.md")


def test_integration_spec_covers_all_interfaces():
    req = REQ.read_text(encoding="utf-8")
    interfaces = set(re.findall(r"\*\*(IF-\d{3})\*\*", req))
    spec = text("連携仕様書.md")
    for i in interfaces:
        assert f"## {i}" in spec, f"連携仕様書にない: {i}"


def test_integration_spec_defines_timeout_and_failure_handling():
    spec = text("連携仕様書.md")
    for section in spec.split("## IF-")[1:]:
        assert "タイムアウト" in section and "失敗時" in section


def test_concurrency_design_covers_invariants():
    body = text("競合とトランザクション.md")
    for key in ("I3", "I5", "条件付き更新", "ロック", "一意制約"):
        assert key in body, f"競合の設計に、書かれていない: {key}"


def test_decisions_referenced_in_detail_design_exist():
    nums = set()
    for p in DD.glob("*.md"):
        nums |= set(re.findall(r"決定 (\d{4})", p.read_text(encoding="utf-8")))
    decisions = ROOT / "docs" / "records" / "decisions"
    for n in nums:
        assert list(decisions.glob(f"{n}-*.md")), f"決定の記録がない: {n}"
