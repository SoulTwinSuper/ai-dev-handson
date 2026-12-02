# docs/records — 記録（開発の道具）

AI は、会話をまたいで忘れます。**記録が、文脈をつなぎます。** 書くタイミングを決めて、**ひな形**（`templates/`）で、短く、すぐ書きます。

| 記録 | 置き場 | 書くタイミング | ひな形 |
|---|---|---|---|
| 実装問題の履歴 | `issues/` | **問題を、解決するたび** | `templates/issue.md` |
| 決定の記録（ADR）| `decisions/` | 設計・技術を選んだ時 | `templates/decision.md` |
| 日誌 | `journal/` | 開始・終了・話題の切替 | `templates/journal.md` |
| 会話の要約 | `conversations/` | 話題が変わった時 | `templates/conversation.md` |
| 反映の履歴 | `deploys/` | 反映するたび | `templates/deploy.md` |

## 規則

- **AI が下書きを作り、人が確認して確定**する。
- **認証情報・IP・個人情報を、書かない。** 書く前に、`scripts/check_publish.sh` で検査する。
- **事実／推測／未確認を、書き分ける。** 確認日を書く。
- **誤りは、消さずに、訂正の経緯を残す。**
- 繰り返す教訓は、`CLAUDE.md`（指示ファイル）に入れる。

## 索引

### 実装問題（`issues/`）

| 番号 | 要約 | 日付 |
|---|---|---|
| [001](issues/001-commit-author-email.md) | コミットの作者情報に、個人のメールアドレスが入っていた | 2026-11-29 |
| [002](issues/002-port-conflict.md) | 確認環境で、既定のポートが、別のシステムと重なった | 2026-11-29 |
| [003](issues/003-pytest-cannot-import-app.md) | CI で、pytest が、アプリのモジュールを見つけられなかった | 2026-12-01 |
| [004](issues/004-bcrypt-72-byte-limit.md) | 日本語の長いパスワードで、登録が、500 エラーになった | 2026-12-05 |
| [005](issues/005-error-log-lost-correlation-id.md) | エラーの時だけ、ログの相関 ID が、「-」になった | 2026-12-05 |
| [006](issues/006-requirement-id-ranges-hide-tests.md) | 要件 ID の略記が、追跡表から、テストを、隠した | 2026-12-05 |
| [007](issues/007-concurrency-test-could-not-fail.md) | 競合のテストが、ロックを外しても、通っていた | 2026-12-05 |
| [008](issues/008-edge-cannot-read-the-private-key.md) | 確認環境で、edge が、秘密鍵を読めず、起動を繰り返した | 2026-12-05 |
| [009](issues/009-first-deploy-failure-was-rolled-back-to-itself.md) | 初回の反映の失敗で、同じものを、作り直した | 2026-12-05 |
| [010](issues/010-deploy-script-rewrote-itself.md) | 反映の途中で、スクリプト自身が、書き換わる | 2026-12-05 |
| [011](issues/011-attachment-directory-not-writable-in-container.md) | コンテナの中で、添付ファイルを、保存できない | 2026-12-05 |
| [012](issues/012-smoke-test-false-positive-from-neighbor-system.md) | 動作の確認が、同居の別システムの、ポートで、誤って失敗した | 2026-12-05 |
| [013](issues/013-nginx-kept-the-old-ip-after-recreate.md) | 接続先を作り直すと、nginx が古い IP を覚え続け、502 になった | 2026-12-05 |
| [014](issues/014-mounted-config-change-does-not-recreate-the-container.md) | 設定ファイルを直して反映しても、nginx が古い設定のまま動いた | 2026-12-05 |
| [015](issues/015-single-file-bind-mount-keeps-the-old-file.md) | 設定ファイルを 1 つだけマウントしたため、古い内容が見え続けた | 2026-12-05 |
| [016](issues/016-alembic-ini-encoding.md) | マイグレーションの設定ファイルに日本語を書いたら、Windows で読めなかった | 2026-12-05 |
| [017](issues/017-backup-script-direct-mode-wrong-format.md) | バックアップのスクリプトが、形式の指定の誤りで、自分で失敗を報告した | 2026-12-05 |
| [018](issues/018-deadlock-during-online-migration.md) | 書き込みを止めない構造の変更でも、まれに書き込みが 1 件失敗した | 2026-12-05 |
| [019](issues/019-restrictive-umask-made-image-files-unreadable.md) | サーバーの umask が厳しいと、コンテナの中で、アプリが読めない | 2026-12-05 |
| [020](issues/020-new-deploy-steps-do-not-apply-to-the-deploy-that-brings-them.md) | 新しい反映の手順は、それを持ち込む反映には効かない | 2026-12-05 |
| [021](issues/021-token-without-expiry-was-accepted.md) | 期限（exp）のない、署名の正しい、トークンが、受け付けられた | 2026-12-02 |
| [022](issues/022-sample-env-values-could-sign-tokens.md) | `.env.example` を、そのまま、コピーしても、起動し、署名の鍵が、公開された値になった | 2026-12-02 |
| [023](issues/023-weak-passwords-were-accepted.md) | 推測されやすい、パスワードが、登録できた（管理者の、作成も） | 2026-12-02 |
| [024](issues/024-backups-and-keys-could-be-committed.md) | データベースのバックアップ・鍵・添付が、誤って、コミットできる状態だった | 2026-12-02 |
| [025](issues/025-the-secret-scanner-had-holes-and-noise.md) | 認証情報の、検査道具を、検査したら、見逃し 1 件・誤検出 1 件・テストデータの誤り 1 件、と、多数の、ノイズが、見つかった | 2026-12-02 |
| [026](issues/026-frontend-dev-dependencies-had-critical-vulnerabilities.md) | 画面の、開発用の依存に、重大な脆弱性が、6 件（critical 2・high 1）あった | 2026-12-02 |
| [027](issues/027-sealing-audit-logs-on-write-would-deadlock.md) | 監査ログの、封印を、書き込みの時に、行う設計は、デッドロックを、起こす（設計の段階で、気づいた） | 2026-12-02 |
| [028](issues/028-failed-precheck-left-code-ahead-of-containers.md) | 反映が、事前の確認で失敗すると、コードだけが、新しい版に、進んだ状態が、残った | 2026-12-02 |
| [029](issues/029-development-setting-leaked-into-production.md) | 開発用の compose の「API の文書を、公開する」設定が、重ねて使う、本番にも、漏れた | 2026-12-02 |
| [030](issues/030-smoke-script-pipefail-with-grep-q.md) | 動作の確認（smoke）の、スクリプト自身が、誤って、「拒否されていない」と、判定した | 2026-12-02 |
| [031](issues/031-two-deploys-at-once-broke-the-rollback.md) | 同時に、2 つの反映を、実行すると、巻き戻しが、失敗した | 2026-12-02 |
| [032](issues/032-weak-secret-in-env-took-the-service-down-and-rollback-could-not-help.md) | 弱い署名の鍵を、`.env` に書いて反映すると、起動に失敗し、巻き戻しても、戻らなかった | 2026-12-02 |
| [033](issues/033-new-key-check-broke-the-scripts-that-start-the-app.md) | 新しい鍵の検査で、アプリを起動する、E2E・性能試験の、補助が、起動できなくなった（CI で落ちる所だった） | 2026-12-02 |
| [034](issues/034-host-python-is-older-than-the-app.md) | 機器の標準の Python（3.10）で、運用の報告が、動かなかった（`datetime.UTC` は、3.11 以降） | 2026-12-02 |
| [035](issues/035-server-own-lines-made-a-false-format-alarm.md) | 監視の報告が、サーバー自身の行（アクセスログ・スタックトレース）を、「ログの形式の乱れ」と、誤って、警告した | 2026-12-02 |
| [036](issues/036-docker-kill-is-a-manual-stop-and-skips-the-restart-policy.md) | 「落ちたら、再起動する」の、確認で、`docker kill` を使ったら、`restart: always` でも、戻らなかった | 2026-12-02 |
| [037](issues/037-health-stayed-200-while-the-database-was-down.md) | データベースが、落ちても、`/health` は、200 のまま。外形監視が、データベースの停止を、見逃した | 2026-12-02 |
| [038](issues/038-failed-backup-left-an-empty-file-that-pushed-out-good-generations.md) | 失敗したバックアップが、空のファイルを残し、世代に数えられて、正常な古い世代を、押し出す所だった | 2026-12-02 |
| [039](issues/039-restore-into-fresh-server-failed-because-roles-are-not-in-the-dump.md) | 新しいサーバーへの復元が、失敗した（ロールが、ダンプに、無く、GRANT が、全て、エラー） | 2026-12-02 |

### 決定の記録（`decisions/`）

| 番号 | 決めたこと | 日付 |
|---|---|---|
| [0001](decisions/0001-license-and-publication.md) | MIT ライセンスで、公開リポジトリにする | 2026-11-29 |
| [0002](decisions/0002-bind-ports-to-loopback.md) | コンテナのポートは、127.0.0.1 だけに公開する | 2026-11-29 |
| [0003](decisions/0003-priority-moscow.md) | 要件の優先度は、Must／Should／Could の 3 段階 | 2026-12-01 |
| [0004](decisions/0004-ai-reply-needs-human-approval.md) | AI の回答案は、人の承認なしに、返信しない | 2026-12-01 |
| [0005](decisions/0005-retention-three-years.md) | 問い合わせの保持期間は、クローズから 3 年 | 2026-12-01 |
| [0006](decisions/0006-tech-stack.md) | 技術は、Python（FastAPI）・PostgreSQL・React・Docker | 2026-12-02 |
| [0007](decisions/0007-separate-frontend-and-api.md) | 画面と API を、分ける | 2026-12-02 |
| [0008](decisions/0008-fulltext-search-in-database.md) | 全文検索は、データベースの機能で行う | 2026-12-02 |
| [0009](decisions/0009-ai-behind-adapter.md) | AI の連携は、アダプタの裏に置く | 2026-12-02 |
| [0010](decisions/0010-monolith-first.md) | 単一のアプリ（モノリス）で、始める | 2026-12-02 |
| [0011](decisions/0011-token-authentication.md) | 認証は、有効期間つきのトークンにする | 2026-12-03 |
| [0012](decisions/0012-api-conventions.md) | API は、REST・JSON（snake_case）・共通のエラー形式 | 2026-12-03 |
| [0013](decisions/0013-pagination-by-page-number.md) | 一覧は、ページ番号方式（1 ページ 20 件）| 2026-12-03 |
| [0014](decisions/0014-login-lockout-429.md) | 連続したログインの失敗は、15 分のロックと 429 | 2026-12-03 |
| [0015](decisions/0015-resolved-at-column.md) | 問い合わせに、解決日時（resolved_at）を持たせる | 2026-12-04 |
| [0016](decisions/0016-reopen-by-comment.md) | 再依頼は、解決後の、依頼者のコメントで表す | 2026-12-04 |
| [0017](decisions/0017-system-actor-is-null.md) | システム実行の監査ログは、実行者を空にする | 2026-12-04 |
| [0018](decisions/0018-conditional-update-for-approval.md) | 承認の二重実行は、条件付き更新で防ぐ | 2026-12-04 |
| [0019](decisions/0019-structured-logs-with-correlation-id.md) | ログは、構造化にし、相関 ID を付け、機密を出さない | 2026-12-04 |
| [0020](decisions/0020-notification-in-background-no-persistence.md) | 通知は、コミット後にバックグラウンドで送る | 2026-12-04 |
| [0021](decisions/0021-initial-admin-by-command.md) | 最初の管理者は、運用コマンドで作る | 2026-12-05 |
| [0022](decisions/0022-closed-ticket-rejects-all-operations.md) | クローズ済みへの書き込みは、全て拒否（409）| 2026-12-05 |
| [0023](decisions/0023-failed-login-count-for-unknown-email.md) | 存在しないメールの失敗の回数は、メモリで数える | 2026-12-05 |
| [0024](decisions/0024-required-settings-fail-fast.md) | 必須の設定がない時は、起動に失敗する | 2026-12-05 |
| [0025](decisions/0025-dates-are-japan-time-in-queries.md) | 期間（日付）は、日本時間の日付として解釈 | 2026-12-05 |
| [0026](decisions/0026-password-length-and-prehash.md) | パスワードは 12〜128 文字、SHA-256 を通してから bcrypt | 2026-12-05 |
| [0027](decisions/0027-correlation-id-in-error-response.md) | エラーの応答に、相関 ID を含める | 2026-12-05 |
| [0028](decisions/0028-similar-ticket-ids-as-text.md) | 類似の問い合わせの ID は、回答案に、文字列で保存 | 2026-12-05 |
| [0029](decisions/0029-assignee-ui-without-user-list.md) | 担当者の割当は「自分を担当にする」を基本とする | 2026-12-05 |
| [0030](decisions/0030-ui-transition-options-checked-against-table.md) | 画面の状態の選択肢は、状態遷移表と、テストで照合 | 2026-12-05 |
| [0031](decisions/0031-undecodable-body-is-validation-error.md) | 本文を読めない要求は、422 とする | 2026-12-05 |
| [0032](decisions/0032-pii-masking-formats-and-scope.md) | 個人情報のマスクの書き方の範囲と、対象外 | 2026-12-05 |
| [0033](decisions/0033-role-checks-in-two-layers.md) | ロールの確認は、入口と業務の処理の、2 つの層で行う | 2026-12-05 |
| [0034](decisions/0034-edge-nginx-is-the-only-public-entrance.md) | 外部に公開するのは、入口（edge。nginx）だけ | 2026-12-05 |
| [0035](decisions/0035-deploy-by-script-with-rollback.md) | 反映は、スクリプトで行い、失敗したら、自動で、戻す | 2026-12-05 |
| [0036](decisions/0036-self-signed-certificate-for-the-staging.md) | TLS の証明書は、確認環境＝自己署名、本番＝正式 | 2026-12-05 |
| [0037](decisions/0037-external-monitor-by-scheduled-workflow.md) | 外形監視は、GitHub Actions の定期実行で行う | 2026-12-05 |
| [0038](decisions/0038-alembic-migrations-postgresql-only.md) | データベースの構造は、マイグレーション（Alembic）で管理する | 2026-12-05 |
| [0039](decisions/0039-online-safe-schema-changes.md) | 構造の変更は、書き込みを止めない方法で行う。使われない索引は消す | 2026-12-05 |
| [0040](decisions/0040-trigram-index-for-search.md) | 検索（部分一致）は、pg_trgm の GIN 索引で速くする | 2026-12-05 |
| [0041](decisions/0041-page-limit-500.md) | ページ送りは、500 ページ（10,000 件）までとする | 2026-12-05 |
| [0042](decisions/0042-connection-pool-and-timeouts.md) | データベースの接続は、数と時間の上限を設定する | 2026-12-05 |
| [0043](decisions/0043-backup-design.md) | バックアップは、日次の論理バックアップ（7 世代）とする | 2026-12-05 |
| [0044](decisions/0044-weak-password-and-key-checks.md) | パスワードと署名の鍵は、構成の規則でなく、推測されやすさで、検査する | 2026-12-02 |
| [0045](decisions/0045-api-docs-off-by-default.md) | API の文書（/docs・/openapi.json）は、既定で、公開しない | 2026-12-02 |
| [0046](decisions/0046-token-key-rotation-with-key-id.md) | トークンの署名の鍵は、鍵の目印（kid）と、前の鍵（検証だけ）で、止めずに、更新する | 2026-12-02 |
| [0047](decisions/0047-ai-output-screening-and-acknowledgement.md) | AI の出力は、信じない。警告を、残し、警告のある文は、確認の明示がなければ、送れない | 2026-12-02 |
| [0048](decisions/0048-audit-log-seal-chain.md) | 監査ログの改ざんは、封印（鍵つきのハッシュの鎖）で、検知する。書き込みの経路には、触れない | 2026-12-02 |
| [0049](decisions/0049-database-restricted-role.md) | アプリは、権限を絞った、データベースの利用者で、接続する。権限は、表ごとに、明示する | 2026-12-02 |
| [0050](decisions/0050-edge-registration-rate-limit.md) | 自己登録も、入口（edge）で、回数を、制限する。制限を超えたら、429 を、返す | 2026-12-02 |
| [0051](decisions/0051-dependency-lock-hashes-and-scans.md) | 依存は、版とハッシュを、固定し、既知の脆弱性と、認証情報の混入を、CI で、検査する | 2026-12-02 |
| [0052](decisions/0052-personal-data-erasure-by-operator.md) | 個人情報の、削除の請求は、人が、承認し、運用コマンドで、匿名化する。実行した記録は、台帳に、残す | 2026-12-02 |
| [0053](decisions/0053-multi-factor-authentication-deferred.md) | 多要素認証は、この巻では、実装しない。設計と、実装しない理由を、書く | 2026-12-02 |
| [0054](decisions/0054-log-based-monitoring.md) | 監視は、まず、ログから、数える。閾値は、ファイルに、置く | 2026-12-02 |
| [0055](decisions/0055-database-health-read-only.md) | データベースの健康診断は、読み取りだけの、スクリプトで、閾値と、比べる | 2026-12-02 |
| [0056](decisions/0056-notification-always-recorded.md) | 通知は、記録を、必ず、残し、外へは、設定があれば、送る。バックアップの、鮮度を、毎日、確認する | 2026-12-02 |
| [0057](decisions/0057-ai-operations-metrics-from-database.md) | AI の運用の評価は、データベースの、数字（採用率・編集量・警告の率・承認までの時間）で、始める。採用率を、質と、呼ばない | 2026-12-02 |
| [0058](decisions/0058-restore-drill-scripted-with-guards.md) | 復旧の、通しの訓練は、スクリプトで、行い、誤って、本番で、実行しない、歯止めを、付ける。RTO と RPO を、測る | 2026-12-02 |
| [0059](decisions/0059-end-of-life-list-and-weekly-check.md) | 使っている物の、保守の終了（EOL）を、一覧にし、毎週、確認する。半年前に、警告・3 か月前に、重大 | 2026-12-02 |
| [0060](decisions/0060-availability-objective-and-error-budget.md) | 稼働の目標（SLO）は、月 99%（約 7 時間 12 分の、停止まで）とし、測定は、外形監視の、記録から行う | 2026-12-02 |
