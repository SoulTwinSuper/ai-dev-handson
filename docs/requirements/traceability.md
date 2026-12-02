# 追跡表（要件 → 設計 → 実装 → テスト）

後の巻で、列が埋まる。

| 要件 ID | 要件名 | 優先度 | 設計 | 実装 | テスト |
|---|---|---|---|---|---|
| REQ-AUTH-001 | 利用者の登録 | Must | 概念: ドメインモデル／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: registerUser（app/routers/auth.py） | tests/test_auth.py、test_e2e_browser.py |
| REQ-AUTH-002 | ログイン | Must | 概念: ドメインモデル／基本: openapi、エラー設計、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: login（app/routers/auth.py） | tests/test_auth.py、test_e2e_browser.py |
| REQ-AUTH-003 | ロールによるアクセス制御 | Must | 概念: アーキテクチャ方針、ドメインモデル／基本: openapi、エラー設計、権限表、機能一覧 | API: listTickets、getTicket（app/routers/tickets.py） | tests/test_acceptance_scenarios.py、test_auth.py、test_e2e_browser.py、test_tickets.py |
| REQ-TKT-001 | 問い合わせの作成 | Must | 概念: ドメインモデル／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: createTicket（app/routers/tickets.py） | tests/test_acceptance_scenarios.py、test_e2e_browser.py、test_tickets.py |
| REQ-TKT-002 | 問い合わせの一覧 | Must | 概念: ドメインモデル、業務フロー_to-be／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: listTickets（app/routers/tickets.py） | tests/test_tickets.py |
| REQ-TKT-003 | 問い合わせの詳細 | Must | 概念: ドメインモデル、業務フロー_to-be／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: getTicket（app/routers/tickets.py） | tests/test_tickets.py |
| REQ-TKT-004 | 状態の変更 | Must | 概念: ドメインモデル／基本: openapi、エラー設計、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: changeTicketStatus（app/routers/tickets.py） | tests/test_acceptance_scenarios.py、test_e2e_browser.py、test_tickets.py |
| REQ-TKT-005 | 担当者の割当 | Should | 概念: ドメインモデル／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: assignTicket（app/routers/tickets.py） | tests/test_e2e_browser.py、test_tickets.py |
| REQ-TKT-006 | コメント | Must | 概念: ドメインモデル／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: addComment（app/routers/tickets.py） | tests/test_acceptance_scenarios.py、test_e2e_browser.py、test_tickets.py |
| REQ-TKT-007 | 添付ファイル | Could | 基本: openapi、権限表、機能一覧、画面設計、論理ER／詳細: 処理詳細 | API: uploadAttachment（app/routers/tickets.py） | tests/test_tickets.py |
| REQ-TKT-008 | 自動クローズ | Should | 概念: ドメインモデル／基本: 機能一覧 | コード: app/jobs.py | tests/test_acceptance_scenarios.py、test_admin.py |
| REQ-SRCH-001 | 全文検索 | Should | 基本: openapi、機能一覧、画面設計、論理ER／詳細: 処理詳細 | API: listTickets（app/routers/tickets.py） | tests/test_acceptance_scenarios.py、test_tickets.py |
| REQ-SRCH-002 | 絞り込み | Should | 基本: openapi、機能一覧、画面設計、論理ER／詳細: 処理詳細 | API: listTickets（app/routers/tickets.py） | tests/test_acceptance_scenarios.py、test_tickets.py |
| REQ-AI-001 | 回答案の作成 | Must | 概念: コンテキスト図、ドメインモデル、業務フロー_to-be／基本: openapi、エラー設計、権限表、機能一覧、画面設計／詳細: 処理詳細、連携仕様書 | API: createAiDraft（app/routers/ai_drafts.py） | tests/test_acceptance_scenarios.py、test_ai.py、test_e2e_browser.py、test_integration_adapters.py |
| REQ-AI-002 | 人の承認なしに、返信しない | Must | 概念: コンテキスト図、ドメインモデル、業務フロー_to-be／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細、連携仕様書 | API: approveAiDraft（app/routers/ai_drafts.py）／コード: app/routers/ai_drafts.py | tests/test_acceptance_scenarios.py、test_ai.py、test_e2e_browser.py |
| REQ-AI-003 | 回答案と最終文の記録 | Must | 概念: ドメインモデル、業務フロー_to-be／基本: openapi、機能一覧／詳細: 処理詳細 | API: approveAiDraft（app/routers/ai_drafts.py） | tests/test_acceptance_scenarios.py、test_ai.py |
| REQ-AI-004 | 過去の回答例の参照 | Could | 概念: ドメインモデル、業務フロー_to-be／基本: openapi、機能一覧／詳細: 処理詳細 | API: createAiDraft（app/routers/ai_drafts.py） | tests/test_ai.py |
| REQ-AI-005 | 個人情報のマスク | Should | 概念: アーキテクチャ方針、コンテキスト図／基本: openapi、機能一覧／詳細: 処理詳細、連携仕様書 | API: createAiDraft（app/routers/ai_drafts.py）／コード: app/adapters/ai.py | tests/test_ai.py、test_evaluation_pii.py、test_integration_adapters.py |
| REQ-NTF-001 | 状態変更の通知 | Should | 概念: コンテキスト図、業務フロー_to-be／基本: openapi、機能一覧／詳細: 連携仕様書 | API: approveAiDraft（app/routers/ai_drafts.py） | tests/test_acceptance_scenarios.py、test_ai.py、test_integration_adapters.py |
| REQ-NTF-002 | 新規作成の通知 | Could | 概念: 業務フロー_to-be／基本: openapi、機能一覧／詳細: 連携仕様書 | API: addComment（app/routers/tickets.py） | tests/test_acceptance_scenarios.py、test_ai.py |
| REQ-AUD-001 | 監査ログの記録 | Must | 概念: ドメインモデル、業務フロー_to-be／基本: openapi、機能一覧、論理ER | API: changeTicketStatus、assignTicket、approveAiDraft、updateUser（app/routers/admin.py、app/routers/ai_drafts.py、app/routers/tickets.py）／コード: app/services/audit.py | tests/test_admin.py |
| REQ-AUD-002 | 監査ログの閲覧 | Should | 概念: ドメインモデル／基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: listAuditLogs（app/routers/admin.py）／コード: app/services/report_service.py | tests/test_admin.py、test_e2e_browser.py |
| REQ-RPT-001 | 件数の集計 | Could | 基本: openapi、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: getTicketCounts（app/routers/admin.py）／コード: app/services/report_service.py | tests/test_admin.py、test_e2e_browser.py |
| REQ-ADM-001 | ロールの変更と無効化 | Must | 概念: ドメインモデル／基本: openapi、エラー設計、権限表、機能一覧、画面設計／詳細: 処理詳細 | API: listUsers、updateUser（app/routers/admin.py）／コード: app/deps.py | tests/test_admin.py、test_e2e_browser.py |
| NFR-PERF-001 | 一覧・検索の応答時間 | Must | 概念: アーキテクチャ方針／基本: 論理ER | 測定済み: scripts/perf_check.py・scripts/db_explain.py（開発機・確認環境・100 万件で合格。索引は docs/db/物理設計.md） | tests/test_performance.py |
| NFR-PERF-002 | 同時利用 | Should | 概念: アーキテクチャ方針 | 測定済み: scripts/perf_check.py（PostgreSQL で合格＝開発機・確認環境。SQLite は不合格＝DB の選択） | tests/test_performance.py |
| NFR-AVL-001 | 稼働 | Should | 概念: アーキテクチャ方針 | docker-compose.production.yml（restart: always・healthcheck）、.github/workflows/uptime.yml（外形監視） | tests/test_infra.py |
| NFR-USE-001 | 使いやすさ | Should | | frontend/（画面）。人による確認の様式: docs/test/動作確認書.md | 未実施（様式を用意。確認環境ができた後に、初めての利用者 5 人で実施） |
| NFR-SEC-001 | パスワードの保護 | Must | 概念: アーキテクチャ方針／基本: 論理ER／詳細: ログ設計 | コード: app/security.py | tests/test_auth.py、test_security_scan.py |
| NFR-SEC-002 | 通信の暗号化 | Must | 概念: アーキテクチャ方針 | deploy/nginx/edge.conf（TLS 1.2 以上・HTTPS へ転送・ヘッダ）、docker-compose.production.yml（公開は edge だけ） | tests/test_infra.py |
| NFR-SEC-003 | 設定と認証情報の外出し | Must | 概念: アーキテクチャ方針／詳細: 設定とシークレット、連携仕様書 | コード: app/config.py | tests/test_config.py、test_infra.py、test_security_scan.py |
| NFR-OPS-001 | ログ | Should | 概念: アーキテクチャ方針／基本: エラー設計／詳細: ログ設計 | コード: app/logging_setup.py | tests/test_logging_and_errors.py |
| NFR-OPS-002 | バックアップと復元 | Must | 概念: アーキテクチャ方針 | scripts/backup_db.sh（backup・verify・restore。7 世代・チェックサム・暗号化・遠隔地フック）、deploy/systemd/（毎日 3:00）、docs/db/バックアップと復元の設計.md | tests/test_db_operations.py、test_infra.py |
| NFR-OPS-003 | 外形監視 | Should | 概念: アーキテクチャ方針／基本: openapi、エラー設計、権限表／詳細: 処理詳細 | GET /health（app/main.py） | tests/test_health.py、test_infra.py |
| NFR-MNT-001 | 変更の安全 | Must | 概念: アーキテクチャ方針 | scripts/deploy.sh（事前確認・健全性の待ち・動作の確認・自動の巻き戻し・履歴）、.github/workflows/ci.yml | tests/test_infra.py |
| NFR-DATA-001 | データの保持 | Should | 概念: ドメインモデル／基本: 論理ER／詳細: ログ設計 | app/services/retention_service.py・app/cli.py（retention-list。一覧のみ。削除は人が承認）、docs/db/保持と削除.md、名前つきの volume | tests/test_db_operations.py、test_infra.py |
| REQ-ADM-002 | 最初の管理者の作成 | Must | 概念: ドメインモデル／基本: 機能一覧 | コード: app/cli.py | tests/test_admin.py |
| NFR-SEC-004 | 認証トークンの検証 | Must | 概念: アーキテクチャ方針 | コード: app/security.py | tests/test_security_attacks.py、test_security_controls.py |
| NFR-SEC-005 | 弱い認証情報の拒否 | Must | 概念: アーキテクチャ方針 | コード: app/weak_values.py | tests/test_security_attacks.py、test_security_controls.py |
| NFR-SEC-006 | AI の入出力の制御（プロンプトインジェクション） | Must | 概念: アーキテクチャ方針 | コード: app/ai_screen.py | tests/test_ai_injection.py |
| NFR-SEC-007 | データベースの権限の分離 | Must | 概念: アーキテクチャ方針 | コード: app/db_roles.py | tests/test_db_roles.py、test_security_controls.py |
| NFR-SEC-008 | 監査ログの改ざんの検知 | Should | 概念: アーキテクチャ方針 | コード: app/services/audit_seal.py | tests/test_audit_seal.py、test_security_controls.py |
| NFR-SEC-009 | 依存と認証情報の混入の検査 | Must | 概念: アーキテクチャ方針 | requirements.lock・Dockerfile（--require-hashes）・scripts/security_scan.py・.github/workflows/ci.yml（security ジョブ）・.github/dependabot.yml | tests/test_security_controls.py、test_security_scan.py |
| NFR-SEC-010 | 公開面の防御 | Should | 概念: アーキテクチャ方針 | コード: app/main.py | tests/test_security_attacks.py、test_security_controls.py |
| NFR-PRV-001 | 個人情報の削除の請求への対応 | Should | 概念: アーキテクチャ方針 | コード: app/services/privacy_service.py | tests/test_privacy.py |
| NFR-OPS-004 | 監視と報告 | Should | 概念: アーキテクチャ方針／基本: openapi、エラー設計、権限表／詳細: 処理詳細 | scripts/ops_report.py・scripts/db_health.sh・ops/thresholds.json | tests/test_db_health.py、test_ops_report.py、test_ops_scripts.py |
| NFR-OPS-005 | バックアップの定期実行・失敗の検知・復旧の訓練 | Must | 概念: アーキテクチャ方針 | scripts/notify.sh・scripts/backup_status.sh・scripts/restore_drill.sh・deploy/systemd/ | tests/test_ops_scripts.py |
| NFR-OPS-006 | 障害の調査 | Should | 概念: アーキテクチャ方針 | scripts/ops_report.py（--trace。相関 ID） | tests/test_ops_report.py |
| NFR-MNT-002 | 提供元の保守の終了（EOL）の把握と更新の計画 | Should | 概念: アーキテクチャ方針 | scripts/eol_check.py・ops/eol.json・.github/workflows/ops-weekly.yml | tests/test_eol_check.py |
| NFR-AI-001 | AI の運用の評価 | Should | 概念: アーキテクチャ方針 | コード: app/services/ai_metrics.py | tests/test_ai_metrics.py |
