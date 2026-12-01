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
        "CLAUDE.md", "README.md", "docker-compose.yml", "docker-compose.production.yml", "alembic.ini", "migrations", "deploy", ".gitignore", ".gitattributes", "LICENSE", "Dockerfile")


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
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    has_pg = bool(os.environ.get("TEST_DATABASE_URL"))
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        for name in COPY:
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, work / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            elif src.exists():
                shutil.copy2(src, work / name)
        # 対照（誤りを入れない状態）が、全て、通ることを、先に確かめる。通らなければ、「検出」は、全て、無意味
        baseline_ok, failed = run_tests(work, postgres=has_pg)
        if not baseline_ok:
            print(f"対照の実行が、失敗した（誤りを入れていないのに、落ちる）: {failed}")
            print("作業用のコピーが、不完全な可能性がある")
            return 2
        print("対照（誤りなし）: 全て成功。ここから、誤りを入れる", flush=True)
        for m in MUTATIONS:
            if args.only and args.only not in m.name:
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
