from pathlib import Path

ROOT = Path(__file__).resolve().parent
NL = chr(10)
DATE = "2026-12-03"
ISS = ROOT / "docs" / "records" / "issues"

issues = {
    "034-host-python-is-older-than-the-app": (
        "034", "機器の標準の Python（3.10）で、運用の報告が、動かなかった（`datetime.UTC` は、3.11 以降）",
        "確認環境（仮想マシン）で、初めて、運用の報告（`scripts/ops_report.py`）を、実行した時（`ImportError: cannot import name 'UTC' from 'datetime'`）",
        "運用の報告は、アプリの、コンテナの外（機器）で、動かす。**機器（Ubuntu 22.04）の、標準の Python は 3.10**。アプリ（コンテナの中）は 3.12。**手元（Python 3.12）では、全てのテストが、通っていた**ため、気づかなかった。`datetime.UTC` は、3.11 で、追加された名前",
        "**「動く場所」が、2 つある**（コンテナの中 3.12・機器の上 3.10）のに、**運用の道具の、動く場所を、確かめていなかった**。テストは、手元の、Python で、動く",
        "`timezone.utc` に、変更。**機器で、直接、動かす、スクリプトは、3.10 の文法・標準ライブラリで、動く**ことを、テスト（`ast.parse(feature_version=(3, 10))`・`datetime.UTC` の、不使用）。確認環境で、実際に、動くことを、確認",
        "**運用の道具が、動く場所**（機器・CI・コンテナ）と、その場所の、**言語の版**を、調べる。**手元で、動くことは、機器で、動くことの、証拠では、ない。** **機器の標準の版は、保守の終了（EOL）の、対象でもある**（Ubuntu 22.04 の、Python 3.10）",
        "`scripts/ops_report.py`・`tests/test_ops_scripts.py`",
    ),
    "035-server-own-lines-made-a-false-format-alarm": (
        "035", "監視の報告が、サーバー自身の行（アクセスログ・スタックトレース）を、「ログの形式の乱れ」と、誤って、警告した",
        "確認環境の、実際の、アプリのログ（`docker compose logs`）を、運用の報告に、通した時。**平常時**は、「読めない行 40/97（41%）」。**障害を、起こした後**は、「130/173（75%）」",
        "アプリの、ログは、構造化ログ（JSON）。**ところが、実機の、標準出力には、uvicorn（サーバー）自身の、文章の行**（`INFO:     Started server process`・`INFO:     … \"POST /api/auth/login …\" 401`）**が、混ざる**。**想定外のエラーの後は、スタックトレースが、数十行、続く**。報告は、これらを、「読めない行」として、数え、**「形式の変更・混入」の、誤った警告**を、出した。**手元の、テストの、ログ（アプリの、イベントだけ）では、起きなかった**",
        "**テストの、ログの入力が、実際の、出力より、きれいだった。** 実際の、出力は、**アプリが、出すものだけでなく、サーバー・基盤の行**を、含む",
        "①サーバー自身の行（`INFO:`・`WARNING:`・`ERROR:`）は、読めない行に、数えない。**`ERROR`・`CRITICAL` は、別に、数え、重大**。②**その後に続く、スタックトレース**を、**1 つの異常の一部**として、読めない行に、数えない。③**アクセスログ**（`--no-access-log`）を、止める（アプリが、`http.request` を、構造化して、出す。重複）。**実機の、ログの形**を、テストの入力に",
        "**監視の道具も、実際のデータで、検査する。** **きれいな、テストの入力は、実際の、入力の、代わりに、ならない。** **誤った警告は、本物の警告を、埋もれさせる**（警告の、疲れ。#025 と、同じ教訓）。**「形式の乱れ」の検知は、既知の、乱れ（サーバーの行・トレース）を、除いて、残りを、見る**",
        "`scripts/ops_report.py`・`Dockerfile`・`tests/test_ops_report.py`",
    ),
    "036-docker-kill-is-a-manual-stop-and-skips-the-restart-policy": (
        "036", "「落ちたら、再起動する」の、確認で、`docker kill` を使ったら、`restart: always` でも、戻らなかった",
        "確認環境で、**再起動の方針（`restart: always`）の、確認**として、api と db を、`docker kill` した時。**どちらも、戻らず**（再起動の回数 0・Exited (137)）、**サービスは、停止したまま**",
        "**`docker kill`（と `docker stop`）は、「手動の停止」**として、扱われ、**再起動の方針は、デーモンが、再起動するまで、効かない**（Docker の仕様）。**障害（プロセスの異常終了・OOM）を、再現していなかった**。（過去の実例 #118: 機器の再起動で、停止の信号を、受けた、画面が、戻らなかった。**方針が、なかった**ため）",
        "**確認の方法が、確認したい、事象（異常終了）と、違った。** 「戻る」ことを、確かめたつもりが、「手動で、止めたら、戻らない」ことを、確かめていた",
        "**異常終了の、再現**: 機器から、コンテナの、プロセスを、強制終了（`kill -9 <ホストの PID>`。PID は `docker inspect -f '{{.State.Pid}}'`）。**手動の停止では、ない**ため、方針が、働く。**手順書（`障害対応.md`・`定期保守.md`）に、「`docker stop`・`docker kill` は、再起動の確認に、使わない」**と、記載。確認環境で、方針が、働く（api・db が、戻る）ことを、**再確認**",
        "**「戻る」ことの、確認は、確認したい事象を、そのまま、再現する**（異常終了）。**似た操作（手動の停止）は、別の仕様**。**確認の結果が、期待と、違った時は、「システムの、誤り」と「確認の、誤り」を、切り分ける**",
        "`docs/ops/障害対応.md`・`docs/ops/定期保守.md`",
    ),
    "037-health-stayed-200-while-the-database-was-down": (
        "037", "データベースが、落ちても、`/health` は、200 のまま。外形監視が、データベースの停止を、見逃した",
        "確認環境で、データベースの、コンテナを、強制終了（異常終了の再現）して、`/health` を、見た時。**データベースが、再起動中でも、`/health` は、直ちに、200**",
        "`/health` は、**アプリの、プロセスが、生きているか**だけを、返す（データベースに、接続しない）。**外形監視（稼働率の測定）・動作の確認は、`/health` を、見ていた**。データベースが、落ちると、**利用者は、何も、できない**のに、**外形監視は、「正常」**と、判定する。**稼働率が、実際より、高く、測れる**",
        "**「生きている」（liveness）と「使える」（readiness）は、別。** 1 つの `/health` に、両方を、期待していた。**コンテナの、死活確認は、livenessで、よい**（データベースの、一時的な、停止で、アプリを、再起動し続けない）。**外部の、監視は、readiness**（利用者が、使える状態か）が、必要",
        "`GET /health/ready` を、新設（データベースへの、接続まで。使えない時は、**503**。内部の、詳細は、返さない）。**外形監視（`uptime.yml`）・動作の確認（`smoke.sh`）・運用の報告（`health.not_ready` の、ログ）が、これを、見る**。コンテナの、死活確認は、`/health` のまま。接続の確立に、5 秒の、上限（応答しない相手で、固まらない）。契約（OpenAPI・権限表・エラー設計）を、先に、更新。テスト: 正常・データベースが、落ちた時の 503・内部の詳細が、出ない・監視が、readiness を、見る",
        "**監視の、対象は、「利用者が、使えるか」。** **プロセスの、生存は、その、一部**。**異常終了を、実際に、再現すると、監視の、穴が、見つかる**（正常な、状態の、確認だけでは、見つからない）。**稼働率の、測定が、実際より、高く、出る**ことが、最も、危険（目標を、守れていると、誤解する）",
        "`app/main.py`・`docs/basic-design/openapi.yaml`・`.github/workflows/uptime.yml`・`scripts/smoke.sh`・`scripts/ops_report.py`・`tests/test_health.py`",
    ),
}

for slug, (num, title, found, symptom, cause, fix, lesson, files) in issues.items():
    body = [
        f"## #{num} {title}", "",
        f"- **発生日**: {DATE}",
        "- **フェーズ**: 運用・保守（v1.2）",
        f"- **見つけた方法**: {found}",
        f"- **症状**: {symptom}",
        f"- **根本原因**: {cause}",
        f"- **対処**: {fix}",
        f"- **教訓**: {lesson}",
        f"- **ファイル**: {files}", "",
    ]
    (ISS / f"{slug}.md").write_text(NL.join(body), encoding="utf-8", newline=NL)

readme = ROOT / "docs" / "records" / "README.md"
text = readme.read_text(encoding="utf-8")
anchor = [line for line in text.splitlines() if line.startswith("| [033]")][0]
rows = "".join(f"| [{num}](issues/{slug}.md) | {title} | {DATE} |" + NL for slug, (num, title, *_r) in issues.items())
text = text.replace(anchor + NL, anchor + NL + rows, 1)
readme.write_text(text, encoding="utf-8", newline=NL)
print("ok", len(issues))
