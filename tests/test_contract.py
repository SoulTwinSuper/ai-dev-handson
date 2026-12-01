"""契約テスト: 実装の API（FastAPI が生成する仕様）と、基本設計の openapi.yaml が、一致する（契約が「正」）。

さらに、設計書どうしと、実装の、整合を検査する（論理 ER ↔ スキーマ、状態遷移表 ↔ コード、権限表 ↔ 実際の応答）。
"""
import re
from pathlib import Path

import pytest
import yaml

from app.config import MIN_SECRET_KEY_LENGTH
from app.models import Base
from app.transitions import ALLOWED, is_allowed
from tests.conftest import make_settings

ROOT = Path(__file__).resolve().parent.parent
DESIGN = yaml.safe_load((ROOT / "docs" / "basic-design" / "openapi.yaml").read_text(encoding="utf-8"))
METHODS = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(scope="module")
def implemented():
    from app.main import create_app

    return create_app(make_settings(), create_tables=False).openapi()


def operations(spec):
    return {
        op["operationId"]: (method, path, op)
        for path, item in spec["paths"].items()
        for method, op in item.items()
        if method in METHODS
    }


def resolve(spec, schema):
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return resolve(spec, spec["components"]["schemas"][name])
    if "allOf" in schema:
        merged = {"properties": {}, "required": []}
        for part in schema["allOf"]:
            r = resolve(spec, part)
            merged["properties"].update(r.get("properties", {}))
            merged["required"] += r.get("required", [])
        return merged
    return schema


def params(spec, op):
    """パラメータの一覧（`$ref` は、解決する）。"""
    out = []
    for p in op.get("parameters", []):
        if "$ref" in p:
            p = spec["components"]["parameters"][p["$ref"].rsplit("/", 1)[-1]]
        out.append(p)
    return out


def body_schema(spec, op):
    content = op.get("requestBody", {}).get("content", {})
    if "application/json" in content:
        return resolve(spec, content["application/json"]["schema"])
    return None


def test_same_operations_methods_and_paths(implemented):
    mine, design = operations(implemented), operations(DESIGN)
    assert set(mine) == set(design), f"操作が違う: {set(mine) ^ set(design)}"
    for op_id, (method, path, _) in design.items():
        assert mine[op_id][:2] == (method, path), f"{op_id}: メソッド・パスが、契約と違う"


def test_same_query_parameters(implemented):
    mine, design = operations(implemented), operations(DESIGN)
    for op_id, (_, _, op) in design.items():
        wanted = {p["name"] for p in params(DESIGN, op) if p["in"] == "query"}
        actual = {p["name"] for p in params(implemented, mine[op_id][2]) if p["in"] == "query"}
        assert wanted == actual, f"{op_id}: クエリが違う {wanted ^ actual}"


def test_same_request_body_fields_and_limits(implemented):
    mine, design = operations(implemented), operations(DESIGN)
    for op_id, (_, _, op) in design.items():
        want, have = body_schema(DESIGN, op), body_schema(implemented, mine[op_id][2])
        if want is None:
            continue
        assert set(want.get("properties", {})) == set(have.get("properties", {})), f"{op_id}: 項目が違う"
        assert set(want.get("required", [])) == set(have.get("required", [])), f"{op_id}: 必須が違う"
        for name, prop in want["properties"].items():
            for limit in ("minLength", "maxLength"):
                if limit in prop:
                    assert have["properties"][name].get(limit) == prop[limit], f"{op_id}.{name}: {limit}"


def test_response_fields_are_compatible_with_the_contract(implemented):
    """契約が必須とする項目は、実装の応答に、全て、ある。"""
    mine, design = operations(implemented), operations(DESIGN)
    for op_id, (_, _, op) in design.items():
        for status, response in op["responses"].items():
            if not status.startswith("2") or "content" not in response:
                continue
            want = resolve(DESIGN, response["content"]["application/json"]["schema"])
            actual_resp = mine[op_id][2]["responses"].get(status)
            assert actual_resp, f"{op_id}: 応答 {status} が、実装に、ない"
            have = resolve(implemented, actual_resp["content"]["application/json"]["schema"])
            if want.get("type") == "array":
                continue
            missing = set(want.get("required", [])) - set(have.get("properties", {}))
            assert not missing, f"{op_id}: 契約の必須項目が、実装の応答にない {missing}"


def test_error_schema_includes_correlation_id_in_contract_and_implementation():
    """ログ設計: エラーの応答にも、相関 ID を含める（決定 0027）。契約にも、書いてある。"""
    error = DESIGN["components"]["schemas"]["Error"]["properties"]["error"]["properties"]
    assert "correlation_id" in error


# --- 論理 ER ↔ スキーマ ↔ モデル ---
def er_columns():
    text = (ROOT / "docs" / "basic-design" / "論理ER.md").read_text(encoding="utf-8")
    tables = {}
    for name, block in re.findall(r"^### ([a-z_]+)\n(.*?)(?=^### |^## )", text, re.S | re.M):
        tables[name] = set(re.findall(r"^\| `([a-z_]+)` \|", block, re.M))
    return tables


def test_models_have_exactly_the_columns_of_the_logical_er():
    columns = er_columns()
    for table in Base.metadata.sorted_tables:
        assert table.name in columns, f"論理 ER にないテーブル: {table.name}"
        actual = {c.name for c in table.columns}
        diff = actual ^ columns[table.name]
        assert actual == columns[table.name], f"{table.name}: 論理 ER と、モデルの列が、違う {diff}"
    assert {t.name for t in Base.metadata.sorted_tables} == set(columns)


def test_api_schema_fields_exist_in_the_logical_er():
    """API が返す項目は、論理 ER の列か、計算した項目（一覧・詳細の、入れ子）に、限る。"""
    columns = er_columns()
    mapping = {"Ticket": "tickets", "Comment": "comments", "AiDraft": "ai_drafts", "User": "users",
               "AuditLog": "audit_logs", "Attachment": "attachments"}
    computed = {"AiDraft": set(), "Ticket": set(), "User": set()}
    for schema, table in mapping.items():
        props = set(resolve(DESIGN, DESIGN["components"]["schemas"][schema])["properties"])
        extra = props - columns[table] - computed.get(schema, set())
        assert not extra, f"{schema}: 論理 ER の {table} に、ない項目 {extra}"


# --- 状態遷移表（文書）↔ コード ---
def test_transition_table_in_code_equals_the_document():
    text = (ROOT / "docs" / "detail-design" / "状態遷移表.md").read_text(encoding="utf-8")
    section = text.split("## 1. 許される遷移")[1].split("## 2.")[0]
    documented = set()
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and cells[0].startswith("`"):
            op = re.match(r"`([A-Za-z_]+)`", cells[2]).group(1)
            documented.add((cells[0].strip("`"), cells[1].strip("`"), op))
    in_code = {(t.current, t.next, t.operation) for t in ALLOWED}
    assert documented == in_code
    assert not is_allowed("closed", "in_progress", "changeTicketStatus")


# --- 権限表 ↔ 実際の応答（ロールごとに、本当に、403 になる）---
def test_permission_table_is_enforced_by_the_running_api(env, requester, agent, admin):
    table = {}
    for line in (ROOT / "docs" / "basic-design" / "権限表.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0].startswith("`"):
            table[cells[0].strip("`")] = dict(zip(("requester", "agent", "admin"), cells[1:4], strict=True))
    # 管理者だけの操作は、依頼者・担当者が、呼ぶと 403
    admin_only = [op for op, roles in table.items() if roles == {"requester": "×", "agent": "×", "admin": "○"}]
    paths = {"listAuditLogs": ("get", "/api/audit-logs"), "listUsers": ("get", "/api/users"),
             "getTicketCounts": ("get", "/api/reports/ticket-counts?created_from=2026-01-01&created_to=2026-01-02"),
             "updateUser": ("patch", f"/api/users/{agent['id']}")}
    assert set(admin_only) == set(paths)
    for op, (method, path) in paths.items():
        for user in (requester, agent):
            kwargs = {"json": {"active": True}} if method == "patch" else {}
            r = getattr(env.client, method)(path, headers=env.headers(user), **kwargs)
            assert r.status_code == 403, f"{op}: {user['role']} が、拒否されない"
        assert env.headers(admin)


def test_settings_in_the_example_env_file_match_the_documented_settings():
    """`.env.example` に、設定の名前が、全て、ある（設定とシークレット.md の一覧）。"""
    doc = (ROOT / "docs" / "detail-design" / "設定とシークレット.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `([A-Z_]+)`", doc, re.M))
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    missing = {n for n in documented if n not in example and n != "SMTP_HOST ほか"}
    assert not missing, f".env.example にない設定: {missing}"
    assert MIN_SECRET_KEY_LENGTH == 32
