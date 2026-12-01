"""基本設計の「型」を、自動で確かめる（v0.5）。
API 設計（OpenAPI）、権限表、論理 ER、機能一覧、エラー設計の、整合。"""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
BD = ROOT / "docs" / "basic-design"
REQ = ROOT / "docs" / "requirements" / "要件定義書.md"
CONCEPT = ROOT / "docs" / "concept"

ID_PATTERN = re.compile(r"\b(?:REQ|NFR)-[A-Z]+-\d{3}\b|\bIF-\d{3}\b")
ROLES = {"requester", "agent", "admin"}
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def spec():
    return yaml.safe_load((BD / "openapi.yaml").read_text(encoding="utf-8"))


def operations():
    """(operationId, method, path, operation) の一覧。"""
    out = []
    for path, item in spec()["paths"].items():
        for method, op in item.items():
            if method in HTTP_METHODS:
                out.append((op.get("operationId"), method, path, op))
    return out


def requirement_ids():
    return set(ID_PATTERN.findall(REQ.read_text(encoding="utf-8")))


def functional_requirements():
    text = REQ.read_text(encoding="utf-8")
    return re.findall(r"^#### (REQ-[A-Z]+-\d{3}) ", text, re.M)


def test_openapi_is_valid_structure():
    s = spec()
    assert s["openapi"].startswith("3.")
    assert s["paths"]
    assert s["components"]["schemas"]["Error"]


def test_every_operation_has_unique_id():
    ids = [o[0] for o in operations()]
    assert all(ids), "operationId がない操作がある"
    assert len(ids) == len(set(ids))


def test_every_operation_declares_requirements_and_roles():
    known = requirement_ids()
    for op_id, _, _, op in operations():
        reqs = op.get("x-requirements")
        assert reqs, f"{op_id}: x-requirements がない"
        for r in reqs:
            assert r in known, f"{op_id}: 存在しない要件 ID {r}"
        roles = op.get("x-roles")
        assert roles, f"{op_id}: x-roles がない"
        for r in roles:
            assert r in ROLES | {"public"}, f"{op_id}: 不明なロール {r}"


def test_protected_operations_define_401():
    for op_id, _, _, op in operations():
        if "public" not in op["x-roles"]:
            assert "401" in op["responses"], f"{op_id}: 401 がない"


def test_role_restricted_operations_define_403():
    for op_id, _, _, op in operations():
        roles = set(op["x-roles"])
        if "public" not in roles and roles != ROLES:
            assert "403" in op["responses"], f"{op_id}: 403 がない"


def test_all_functional_requirements_are_realized():
    """全ての機能要件が、API（x-requirements）か、機能一覧の、どちらかに、ある。"""
    in_api = set()
    for _, _, _, op in operations():
        in_api |= set(op["x-requirements"])
    inventory = (BD / "機能一覧.md").read_text(encoding="utf-8")
    in_inventory = set(ID_PATTERN.findall(inventory))
    missing = [r for r in functional_requirements() if r not in in_api | in_inventory]
    assert not missing, f"実現方法が決まっていない機能要件: {missing}"


def test_permission_table_matches_openapi_roles():
    """権限表の○・自分・— と、openapi の x-roles が、一致する。"""
    table = {}
    for line in (BD / "権限表.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0].startswith("`") and cells[0].endswith("`"):
            table[cells[0].strip("`")] = cells[1:4]
    ops = {o[0]: o[3] for o in operations()}
    assert set(table) == set(ops), "権限表と openapi の操作が、一致しない"
    for op_id, (req, agent, admin) in table.items():
        allowed = set()
        if req in ("○", "自分"):
            allowed.add("requester")
        if agent == "○":
            allowed.add("agent")
        if admin == "○":
            allowed.add("admin")
        roles = set(ops[op_id]["x-roles"])
        if roles == {"public"}:
            assert (req, agent, admin) == ("—", "—", "—"), f"{op_id}: 権限表が、public と違う"
        else:
            assert allowed == roles, f"{op_id}: 権限表 {allowed} と x-roles {roles} が違う"


def test_error_codes_are_documented():
    """エラー設計に、書かれた応答コードの一覧が、openapi の使う応答コードを、含む。"""
    doc = (BD / "エラー設計.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| \*\*(\d{3})\*\*", doc, re.M))
    used = set()
    for _, _, _, op in operations():
        used |= {c for c in op["responses"] if c.startswith(("4", "5"))}
    assert used <= documented, f"エラー設計にない応答コード: {sorted(used - documented)}"


def test_logical_er_covers_domain_entities():
    """ドメインモデルのエンティティ（コード上の名前）が、論理 ER の、テーブルに、ある。"""
    domain = (CONCEPT / "ドメインモデル.md").read_text(encoding="utf-8")
    er = (BD / "論理ER.md").read_text(encoding="utf-8")
    names = re.findall(r"^\| \*\*[^|]+\*\* \| `([A-Z][A-Za-z]+)` \|", domain, re.M)
    names = [n for n in names if n not in ("Role", "TicketStatus", "Category")]
    assert names
    for n in names:
        assert f"`{n}`" in er, f"論理 ER にない: {n}"


def test_logical_er_tables_have_field_sections():
    er = (BD / "論理ER.md").read_text(encoding="utf-8")
    tables = re.findall(r"^\| [^|]+ \| `[A-Z][A-Za-z]+` \| `([a-z_]+)` \|", er, re.M)
    assert tables
    for t in tables:
        assert f"### {t}" in er, f"項目の節がない: {t}"


def test_screens_reference_existing_operations():
    ops = {o[0] for o in operations()}
    text = (BD / "画面設計.md").read_text(encoding="utf-8")
    for op_id in set(re.findall(r"`([a-z][A-Za-z]+)`", text)):
        if op_id.islower() or op_id in ops:
            continue
        # operationId らしい名前（camelCase）は、openapi に、実在する
        if re.fullmatch(r"[a-z]+[A-Z][A-Za-z]*", op_id):
            assert op_id in ops, f"画面設計が参照する、存在しない操作: {op_id}"


def test_paths_use_glossary_names():
    """パスは、複数形の名詞（用語集のコード上の名前に対応）で、動詞を含まない。"""
    for _, _, path, _ in operations():
        for seg in path.strip("/").split("/"):
            if seg.startswith("{"):
                continue
            verb = re.match(r"(get|create|update|delete|add)[-_A-Z]?", seg)
            assert not verb, f"動詞のパス: {path}"
