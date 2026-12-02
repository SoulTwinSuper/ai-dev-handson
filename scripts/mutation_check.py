"""わざと誤りを入れて、テストが、落ちるか（検出されるか）を、確かめる（ミューテーション検査）。

テストが「通る」ことは、「守れている」ことの、証拠にならない（偽陽性）。
そこで、コードに、典型的な誤り（権限の抜け・境界のずれ・規則の削除など）を、1 つずつ、入れて、
テストが、落ちる（= 検出する）ことを、確かめる。落ちなければ、そのテストには、穴がある。

- 作業用のコピーで行う（元のコードは、変えない）。
- 誤りの、種類ごとに、検出率を、出す。
- PostgreSQL が必要な誤り（行のロックの削除）は、TEST_DATABASE_URL がある時だけ、実行する。

使い方: python scripts/mutation_check.py [--only 名前の一部]
標準ライブラリだけで動く（テストの実行に、pytest が必要）。
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COPY = ("app", "tests", "docs", "scripts", ".github", ".claude", "pyproject.toml", "requirements.txt", ".env.example",
        "CLAUDE.md", "README.md", "docker-compose.yml", "docker-compose.production.yml", "alembic.ini", "migrations", "deploy", ".gitignore", ".gitattributes", "LICENSE", "Dockerfile", ".dockerignore", ".security-scan-allow", "requirements.lock", "frontend")


@dataclass(frozen=True)
class Mutation:
    kind: str  # 誤りの種類
    name: str
    file: str
    before: str
    after: str
    needs_postgres: bool = False
    # 同時に入れる、他のファイルの変更（file, before, after）。before は、全ての箇所を、置き換える
    also: tuple[tuple[str, str, str], ...] = ()


# 検出できなくても、テストの穴では、ない種類（検出できない、想定の限界・振る舞いが、変わらない、等価な誤り）
EXEMPT = ("限界", "権限（等価）")

MUTATIONS = [
    # 権限・認証
    # 権限の確認は、2 つの層（入口の依存・業務の処理）で、行う（多層防御。決定 0033）。片方だけ外しても、振る舞いは、変わらない
    Mutation("権限", "ロールの確認を、両方の層で、外す", "app/deps.py", "if user.role not in roles:", "if False:", also=(
        ("app/services/ai_service.py", "if not is_staff(user):", "if False:"),
        ("app/services/ticket_service.py", "if not is_staff(user):", "if False:"),
        ("app/services/ticket_service.py", "if user.role != Role.REQUESTER.value:", "if False:"),
        ("app/services/report_service.py", "if actor.role != Role.ADMIN.value:", "if False:"),
        ("app/services/user_service.py", "if actor.role != Role.ADMIN.value:", "if False:"),
    )),
    Mutation("権限", "ロールの確認を、業務の処理だけ、外す", "app/services/ai_service.py", "if not is_staff(user):", "if False:", also=(
        ("app/services/ticket_service.py", "if not is_staff(user):", "if False:"),
        ("app/services/ticket_service.py", "if user.role != Role.REQUESTER.value:", "if False:"),
        ("app/services/report_service.py", "if actor.role != Role.ADMIN.value:", "if False:"),
        ("app/services/user_service.py", "if actor.role != Role.ADMIN.value:", "if False:"),
    )),
    Mutation("権限（等価）", "ロールの確認を、入口の依存だけ、外す", "app/deps.py", "if user.role not in roles:", "if False:"),
    Mutation("権限", "無効化した利用者を、通す", "app/deps.py", "if user is None or not user.active:", "if user is None:"),
    Mutation("権限", "他人の問い合わせが、見える", "app/services/ticket_service.py",
             "(not is_staff(user) and ticket.requester_id != user.id)", "False"),
    Mutation("権限", "メールの大文字小文字を、区別する", "app/services/auth_service.py",
             "return email.strip().lower()", "return email.strip()"),
    # 状態遷移
    Mutation("状態遷移", "クローズ済みへの書き込みを、許す", "app/transitions.py",
             "    if current == CLOSED:\n        raise Conflict", "    if False:\n        raise Conflict"),
    Mutation("状態遷移", "表にない遷移（新規 → 解決済み）を、許す", "app/transitions.py",
             "    Transition(NEW, IN_PROGRESS, \"changeTicketStatus\"),",
             "    Transition(NEW, IN_PROGRESS, \"changeTicketStatus\"),\n    Transition(NEW, RESOLVED, \"changeTicketStatus\"),"),
    # 競合
    Mutation("競合", "状態の条件付き更新の、条件を外す", "app/services/ticket_service.py",
             ".where(Ticket.id == ticket.id, Ticket.status == expected)", ".where(Ticket.id == ticket.id)"),
    Mutation("競合", "承認の条件付き更新の、条件を外す", "app/services/ai_service.py",
             ".where(AiDraft.id == draft.id, AiDraft.approved_at.is_(None))", ".where(AiDraft.id == draft.id)"),
    Mutation("競合", "最後の管理者の行のロックを外す", "app/services/user_service.py",
             ".with_for_update()", "", needs_postgres=True),
    # 境界値
    Mutation("境界値", "パスワードの下限を、11 文字に", "app/security.py", "PASSWORD_MIN_LENGTH = 12", "PASSWORD_MIN_LENGTH = 11"),
    Mutation("境界値", "パスワードの上限を、129 文字に", "app/security.py", "PASSWORD_MAX_LENGTH = 128", "PASSWORD_MAX_LENGTH = 129"),
    Mutation("境界値", "1 ページを、21 件に", "app/services/ticket_service.py", "PAGE_SIZE = 20", "PAGE_SIZE = 21"),
    Mutation("境界値", "ロックの回数を、6 回に", "app/context.py", "MAX_FAILED_LOGINS = 5", "MAX_FAILED_LOGINS = 6"),
    Mutation("境界値", "自動クローズを、6 日に", "app/jobs.py", "AUTO_CLOSE_DAYS = 7", "AUTO_CLOSE_DAYS = 6"),
    Mutation("境界値", "日本時間を、UTC として扱う", "app/services/ticket_service.py",
             "JST = timezone(timedelta(hours=9))", "JST = timezone(timedelta(hours=0))"),
    Mutation("境界値", "AI の出力を、切り詰めない", "app/adapters/ai.py", "return cleaned[:MAX_DRAFT_LENGTH]", "return cleaned"),
    # 出してはいけないもの
    Mutation("情報の漏れ", "ログの伏せ字を、外す", "app/logging_setup.py",
             "return {k: (\"[removed]\" if k.lower() in FORBIDDEN_FIELDS else v) for k, v in fields.items()}",
             "return dict(fields)"),
    Mutation("情報の漏れ", "AI に、マスク前の文を、渡す", "app/adapters/ai.py",
             "masked = _PHONE.sub(\"[電話]\", masked)", "masked = masked"),
    # 記録・通知
    Mutation("記録・通知", "承認の監査ログを、残さない", "app/services/ai_service.py",
             "    audit.record(db, user, \"approve_draft\", \"ai_draft\", draft.id)\n", ""),
    Mutation("記録・通知", "解決の通知を、送らない", "app/services/ticket_service.py",
             "    if target == RESOLVED and requester:", "    if False and requester:"),
    # セキュリティ（セキュリティ編 第 11 章）。「守っているはず」の仕組みを、壊して、テストが、気づくか
    Mutation("認証", "トークンの、必須の項目（期限など）の検査を、外す", "app/security.py",
             'options={"require": ["exp", "iat", "sub"]}', "options={}"),
    Mutation("認証", "トークンの、鍵の目印の、選択を、外す（全ての鍵で、試す）", "app/security.py",
             "candidates = [k for k in keys if kid is None or key_id(k) == kid]", "candidates = list(keys)"),
    Mutation("認証", "トークンの、署名の方式を、固定しない", "app/security.py",
             "algorithms=[ALGORITHM]", 'algorithms=["HS256", "HS512", "none"]'),
    Mutation("認証", "トークンの、利用者の形式の検査を、外す", "app/security.py",
             "        if not subject.isascii() or not subject.isdigit():\n            raise Unauthorized()\n", ""),
    Mutation("弱い値", "署名の鍵の、サンプルの値の検査を、外す", "app/weak_values.py",
             "    if any(word in lowered for word in PLACEHOLDER_WORDS):", "    if False:"),
    Mutation("弱い値", "署名の鍵の、繰り返しの検査を、外す", "app/weak_values.py",
             '    if _is_repetition(value):\n        return "繰り返しの文字列です"\n', ""),
    Mutation("弱い値", "パスワードの、よく使われる値の検査を、外す", "app/weak_values.py",
             "    if lowered in COMMON_PASSWORDS or core in COMMON_PASSWORDS:", "    if False:"),
    Mutation("弱い値", "パスワードの、メールアドレスを含む検査を、外す", "app/weak_values.py",
             '        if lowered == email.lower() or (len(local) >= 4 and local in lowered):', "        if False:"),
    Mutation("弱い値", "管理者の作成で、パスワードの強さを、検査しない", "app/cli.py",
             "    if reason := password_weakness(password, email):", "    if False:"),
    Mutation("AI の出力", "根拠にない URL の、警告を、外す", "app/ai_screen.py",
             "        if url.rstrip(\".,、。\") not in source_text:", "        if False:"),
    Mutation("AI の出力", "画像の埋め込みの、警告を、外す", "app/ai_screen.py",
             "    if _MARKDOWN_IMAGE.search(visible):", "    if False:"),
    Mutation("AI の出力", "新しい連絡先の、警告を、外す", "app/ai_screen.py",
             "        if any(m not in source_text for m in pattern.findall(visible)):", "        if False:"),
    Mutation("AI の出力", "隠し文字を、AI に、渡す前に、取り除かない", "app/ai_screen.py",
             "    return strip_hidden(text)\n\n\ndef screen_output", "    return text\n\n\ndef screen_output"),
    Mutation("AI の出力", "警告の確認なしで、送れる", "app/services/ai_service.py",
             "    if final_warnings and not acknowledged_warnings:", "    if False:"),
    Mutation("AI の出力", "見えない文字を、確認があれば、送れる", "app/services/ai_service.py",
             "    if HIDDEN_CHARS.search(final_text):", "    if False:"),
    Mutation("AI の出力", "回答案の警告を、保存しない", "app/services/ai_service.py",
             '        warnings=",".join(warnings),\n        similar_ticket_ids', '        warnings="",\n        similar_ticket_ids'),
    Mutation("監査の封印", "封印の、ハッシュの検証を、外す", "app/services/audit_seal.py",
             "        if not hmac.compare_digest(digest, str(row.seal_hash)):", "        if False:"),
    Mutation("監査の封印", "通し番号の欠けの検査を、外す", "app/services/audit_seal.py",
             "        if row.seal_seq != expected_seq:", "        if False:"),
    Mutation("監査の封印", "記録した先頭との、突き合わせを、外す", "app/services/audit_seal.py",
             "        if result.head_seq < expect_head[0]:", "        if False:"),
    Mutation("監査の封印", "封印に、行の内容（操作）を、含めない", "app/services/audit_seal.py",
             'row.action, row.target_type', '"", row.target_type'),
    Mutation("DB の権限", "監査ログに、更新と削除の権限を、与える", "app/db_roles.py",
             '"audit_logs": "SELECT, INSERT",', '"audit_logs": "SELECT, INSERT, UPDATE, DELETE",'),
    Mutation("DB の権限", "問い合わせに、削除の権限を、与える", "app/db_roles.py",
             '"tickets": "SELECT, INSERT, UPDATE",', '"tickets": "SELECT, INSERT, UPDATE, DELETE",', needs_postgres=True),
    Mutation("DB の権限", "既存の権限を、いったん外す処理を、やめる", "app/db_roles.py",
             "conn.execute(text(f\"REVOKE ALL ON TABLE {_quote_ident(table)} FROM {role}\"))", "pass",
             needs_postgres=True),
    Mutation("DB の権限", "アプリ用のロールを、強い属性で作る", "app/db_roles.py",
             "NOSUPERUSER NOCREATEDB NOCREATEROLE", "SUPERUSER", needs_postgres=True,
             also=(("app/db_roles.py", "NOSUPERUSER NOCREATEDB NOCREATEROLE", "SUPERUSER"),)),
    Mutation("個人情報", "匿名化で、無効化を、しない（ログインできてしまう）", "app/services/privacy_service.py",
             "    user.active = False", "    user.active = True"),
    Mutation("個人情報", "最後の管理者の、保護を、外す", "app/services/privacy_service.py",
             "        if not others:", "        if False:"),
    Mutation("個人情報", "確認だけの実行で、変更してしまう", "app/services/privacy_service.py",
             "    if not execute:\n        return report", "    if False:\n        return report"),
    Mutation("個人情報", "内容を伏せる時に、添付のファイルを、消さない", "app/services/privacy_service.py",
             "            (Path(attachment_dir) / attachment.storage_key).unlink(missing_ok=True)\n", ""),
    Mutation("公開面", "API の文書を、既定で、公開する", "app/config.py",
             "    api_docs_enabled: bool = False", "    api_docs_enabled: bool = True"),
    Mutation("公開面", "API の応答に、キャッシュの禁止を、付けない", "app/main.py",
             '                response.headers["Cache-Control"] = "no-store"', "                pass"),
    Mutation("公開面", "登録の回数制限を、外す", "deploy/nginx/edge.conf",
             "        limit_req zone=register burst=5 nodelay;\n", ""),
    Mutation("供給網", "イメージの、ハッシュの検査を、外す", "Dockerfile",
             "pip install --no-cache-dir --require-hashes -r requirements.lock", "pip install --no-cache-dir -r requirements.lock"),
    Mutation("供給網", "バックアップの置き場所の、無視を、外す", ".gitignore", "\nbackups/\n", "\n"),
    Mutation("供給網", "認証情報の検査の、規則を、1 つ外す", "scripts/security_scan.py",
             '    "aws-access-key": re.compile(r"\\b(?:AKIA|ASIA)[0-9A-Z]{16}\\b"),\n', ""),
    # 検出できないはずの誤り（テストの限界を、知るため）
    Mutation("限界（想定）", "存在しないメールの、時間の差を、なくす", "app/services/auth_service.py",
             "        verify_password(password, _DUMMY_HASH)  # 時間の差で、利用者の有無を、探られない\n", ""),
]


def run_tests(workdir: Path, postgres: bool) -> tuple[bool, str]:
    """戻り値: (テストが、全て、通ったか＝誤りを、検出できなかったか, 最初に落ちたテストの名前)。"""
    env = dict(os.environ)
    if not postgres:
        env.pop("TEST_DATABASE_URL", None)
    cmd = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
           "--ignore=tests/test_integration_adapters.py"]  # 遅い（実際の通信）ため、除く
    result = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    first_failure = next((line[7:] for line in result.stdout.splitlines() if line.startswith("FAILED ")), "")
    return result.returncode == 0, first_failure.split(" - ")[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="誤りの名前の一部（カンマ区切りで、複数）。一致する物だけ、実行する")
    parser.add_argument("--kind", default="", help="誤りの種類（カンマ区切り）。指定した種類だけ、実行する")
    args = parser.parse_args()
    has_pg = bool(os.environ.get("TEST_DATABASE_URL"))
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        for name in COPY:
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, work / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules", "dist"))
            elif src.exists():
                shutil.copy2(src, work / name)
        # git に関する検査（追跡しているファイル・無視の設定）が、動くよう、作業用のコピーを、git のリポジトリにする
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        subprocess.run(["git", "add", "-A"], cwd=work, check=True, capture_output=True)
        # 対照（誤りを入れない状態）が、全て、通ることを、先に確かめる。通らなければ、「検出」は、全て、無意味
        baseline_ok, failed = run_tests(work, postgres=has_pg)
        if not baseline_ok:
            print(f"対照の実行が、失敗した（誤りを入れていないのに、落ちる）: {failed}")
            print("作業用のコピーが、不完全な可能性がある")
            return 2
        print("対照（誤りなし）: 全て成功。ここから、誤りを入れる", flush=True)
        for m in MUTATIONS:
            if args.only and not any(part in m.name for part in args.only.split(",")):
                continue
            if args.kind and m.kind not in args.kind.split(","):
                continue
            if m.needs_postgres and not has_pg:
                results.append((m, "skip"))
                continue
            edits = [(m.file, m.before, m.after, 1), *[(f, b, a, -1) for f, b, a in m.also]]
            originals = {}
            missing = False
            for file, before, _after, _count in edits:
                path = work / file
                originals.setdefault(file, path.read_bytes().decode("utf-8"))
                if before not in originals[file]:
                    missing = True
            if missing:
                results.append((m, "error"))
                print(f"[設定の誤り] {m.name}: 変更前の文字列が、見つからない")
                continue
            for file, before, after, count in edits:
                path = work / file
                path.write_bytes(path.read_bytes().decode("utf-8").replace(before, after, count).encode("utf-8"))
            survived, failed = run_tests(work, postgres=m.needs_postgres)
            for file, original in originals.items():
                (work / file).write_bytes(original.encode("utf-8"))
            status = "survived" if survived else "killed"
            results.append((m, status))
            by = "" if survived else f" ← {failed}"
            print(f"{'検出できない' if survived else '検出'} | {m.kind} | {m.name}{by}", flush=True)
    print()
    kinds: dict[str, list[str]] = {}
    for m, status in results:
        if status in ("killed", "survived"):
            kinds.setdefault(m.kind, []).append(status)
    print("| 誤りの種類 | 入れた数 | 検出 | 検出率 |\n|---|---|---|---|")
    total = killed = 0
    for kind, statuses in kinds.items():
        k = statuses.count("killed")
        print(f"| {kind} | {len(statuses)} | {k} | {k / len(statuses):.0%} |")
        if not kind.startswith(EXEMPT):
            total += len(statuses)
            killed += k
    print(f"| **合計（想定の限界・等価な誤りを除く）** | {total} | {killed} | {killed / total:.0%} |" if total else "")
    survivors = [m.name for m, s in results if s == "survived" and not m.kind.startswith(EXEMPT)]
    if survivors:
        print("\n検出できなかった誤り（テストに、穴がある）:", *survivors, sep="\n  - ")
    return 1 if survivors else 0


if __name__ == "__main__":
    raise SystemExit(main())
