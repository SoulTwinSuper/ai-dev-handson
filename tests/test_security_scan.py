"""認証情報の混入の検査（scripts/security_scan.py。セキュリティ編 第 9 章。脅威 T-13。NFR-SEC-003・NFR-SEC-009）の、検査。

検査道具も、検査する: 見つけるべきものを、見つけるか（再現率）。ありふれた、コード・文書を、誤って、疑わないか（過剰）。
値は、表示しないか。履歴に、残った、削除済みの値を、見つけるか。許可リストは、理由が、必要か。
検査用の、認証情報らしい文字列は、実行時に、組み立てる（このファイル自身が、検査に、引っかからないように）。
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("security_scan", ROOT / "scripts" / "security_scan.py")
scan = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
sys.modules["security_scan"] = scan  # dataclass が、モジュールを、探す
spec.loader.exec_module(scan)  # type: ignore[union-attr]

AWS = "AKIA" + "QWERTYUIOP12ABCD"
GITHUB = "ghp_" + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bD1fH3jL5"
PRIVATE = "-----BEGIN " + "RSA PRIVATE KEY-----"
RANDOM = "q8Zr2Lx9Vb3Nc7Hd6Jt4Wk1Ps5Fy0Gm7"  # 32 文字。大文字・小文字・数字が、混ざる

POSITIVE = [
    (f"aws_key = '{AWS}'", "aws-access-key"),
    (f"token: {GITHUB}", "github-token"),
    (PRIVATE, "private-key"),
    ('DB_PASSWORD = "Xk9#mP2$vL8@nQ4w"', "secret-assignment"),
    ("api_key: 8f3a9c1e07b5d42a8916c0de4b7a35f2", "secret-assignment"),
    ("DATABASE_URL=postgresql://app:Zq8Lm3Vx9Rt2@db.internal:5432/app", "url-with-password"),
    (f"client = Client('{RANDOM}')", "high-entropy"),
    ("slack = 'xoxb-" + "1234567890-abcdefghij'", "slack-token"),
]
NEGATIVE = [
    "SECRET_KEY: ${SECRET_KEY:?SECRET_KEY を .env に設定してください}",  # 環境変数の参照
    "secret_key = os.environ['SECRET_KEY']",
    "password = hash_password(password, rounds)",  # 変数の、受け渡し
    "token = request.headers.get('Authorization')",
    "scheme, _, token = header.partition(' ')",
    "POSTGRES_PASSWORD=change-me",  # サンプル
    "SECRET_KEY=replace-with-a-long-random-string-of-32-chars-or-more",
    "DATABASE_URL: postgresql://helpdesk:${POSTGRES_PASSWORD}@db:5432/helpdesk",
    "token_ttl_seconds: int = 28800",
    "see docs/records/decisions/0041-page-limit-500.md for details",  # 文書の、ファイル名
    "https://github.com/SoulTwinSuper/ai-dev-handson/tree/v10-db",
    "パスワードは、ハッシュ化して、保存する（NFR-SEC-001）",
    "from app.security import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH",
    "API_KEY_HEADER = 'x-api-key'",
]


@pytest.mark.parametrize("line,rule", POSITIVE)
def test_known_secret_shapes_are_found(line, rule):
    assert rule in scan.scan_line(line), line


@pytest.mark.parametrize("line", NEGATIVE)
def test_ordinary_code_and_documents_are_not_flagged(line):
    assert scan.scan_line(line) == [], line


def test_this_repository_has_no_secrets_in_tracked_files():
    findings = scan.scan_files(scan.load_allow())
    assert findings == [], [str(f) for f in findings]


def test_allow_list_entries_must_have_a_reason(tmp_path):
    (tmp_path / ".security-scan-allow").write_text("tests/*.py | secret-assignment |\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        scan.load_allow(tmp_path)


def test_allow_list_in_this_repository_is_small_and_explained():
    entries = [
        line for line in (ROOT / ".security-scan-allow").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert 0 < len(entries) <= 10  # 許可が、増え続けたら、検査が、形だけになる
    assert all(len(line.split("|")) == 3 and line.split("|")[2].strip() for line in entries)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "t@example.com")
    _git(tmp_path, "config", "user.name", "t")
    return tmp_path


def test_a_secret_removed_from_the_files_is_still_found_in_the_history(repo):
    """削除しても、履歴に残る。公開の前に、履歴も、検査する（残っていたら、値を、無効にする。履歴の書き換えは、補助）。"""
    (repo / "config.py").write_text(f"AWS = '{AWS}'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "add")
    (repo / "config.py").write_text("AWS = os.environ['AWS']\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "remove")
    assert scan.scan_files([], repo) == []  # 今のファイルには、ない
    found = scan.scan_history([], repo)
    assert [f.rule for f in found] == ["aws-access-key"]


def test_findings_never_contain_the_secret_value(repo, capsys):
    (repo / "config.py").write_text(f"AWS = '{AWS}'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "add")
    findings = scan.scan_files([], repo)
    assert findings and AWS not in str(findings[0])


def test_tracked_secret_files_are_reported(repo):
    (repo / ".env").write_text("A=1\n", encoding="utf-8")
    (repo / ".env.example").write_text("A=\n", encoding="utf-8")
    _git(repo, "add", "-f", ".")
    _git(repo, "commit", "-q", "-m", "add")
    assert [f.path for f in scan.scan_files([], repo) if f.rule == "tracked-secret-file"] == [".env"]


def evaluate() -> dict:
    missed = [line for line, rule in POSITIVE if rule not in scan.scan_line(line)]
    over = [line for line in NEGATIVE if scan.scan_line(line)]
    return {"positive": len(POSITIVE), "missed": missed, "negative": len(NEGATIVE), "over": over}


if __name__ == "__main__":
    r = evaluate()
    print(f"認証情報の形 {r['positive']} 件のうち、見逃し {len(r['missed'])} 件")
    print(f"ありふれた行 {r['negative']} 件のうち、過剰な検出 {len(r['over'])} 件")
