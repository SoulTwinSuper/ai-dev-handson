# ai-dev-handson — 「AIを使用したシステム開発の技法」の実習システム

Zenn 本シリーズ「AIを使用したシステム開発の技法」で、**巻ごとに育てていく、動くシステム**です。題材は、**社内ヘルプデスク**（問い合わせの受付・対応と、AI の回答案）。

> **このリポジトリについて:** Zenn 本シリーズ「AIを使用したシステム開発の技法」の**実習用の見本**です（第 1 巻『概念』: https://zenn.dev/link/books/ai-dev-gijutsu-concept ）。**このリポジトリへの Issue・プルリクエストは、受け付けていません。** ご意見・ご質問は、Zenn の本のコメント欄へお願いします。コードは MIT ライセンスで、自由に使えます（フォークは自由です）。

> **状態: v1.2（運用・保守編）。** **ログから数える監視**（エラー率・応答時間・**沈黙**の検知）、**使える状態の確認**（`/health/ready`）、**データベースの健康診断**（読み取りだけ）、**失敗の通知**（systemd の `OnFailure=`・バックアップの鮮度）、**復旧の通しの訓練**（確認環境で RTO 85 秒）、**保守の終了の一覧と毎週の確認**、**AI の運用の評価**（採用率は質ではない）、**SLO と停止の予算**が、加わりました（`docs/ops/`）。**確認していないこと**は、`docs/ops/確認環境での確認結果.md` に書きました。
>
> 前の状態（v1.1・セキュリティ編）: **脅威モデル**を書き、**攻撃の側から、テスト**しました。トークン・パスワード・署名の鍵の検査、**AI の入出力の制御**、**DB の権限の分離**、**監査ログの封印**、**依存の固定と脆弱性の検査**、**個人情報の削除の請求への対応**が、加わりました（`docs/security/`）。決定は 0044〜0053、問題は 021〜033 に記録しています。
>
> 前の状態（v1.0・DB 編）:  データベースの**物理設計**（制約・索引）、**マイグレーション**（Alembic）、**接続と時間の上限**、**バックアップと復元**（7 世代・検査・暗号化・遠隔地への複製）、**保持期間の一覧**が加わりました。**100 万件で測り**、索引を決め、**構造の変更中も書き込みが止まらないこと**と、**復元の所要時間**を確かめました（`docs/db/`）。決定は 0038〜0043 に記録しています。

## 動かす

**方法 1: Docker Compose（推奨）**

```bash
cp .env.example .env        # POSTGRES_PASSWORD を変える
docker compose up --build
curl http://127.0.0.1:8000/health
```

**方法 2: Python と Node.js で（DB は、SQLite。手元の確認用）**

```bash
python -m venv .venv
.venv/Scripts/activate      # Windows。Linux/Mac は source .venv/bin/activate
pip install -r requirements-dev.txt
ruff check . && pytest -q                      # 検査とテスト（PostgreSQL 向けの競合テストは、TEST_DATABASE_URL がある時だけ）

export DATABASE_URL=sqlite:///dev.db SECRET_KEY=（32 文字以上の、ランダムな文字列）
python -m app.cli create-admin --email admin@example.com   # 最初の管理者（パスワードは、対話で入力）
uvicorn app.main:create_app --factory --reload

cd frontend && npm ci && npm run dev           # 画面（http://127.0.0.1:5173）。/api は、API へ中継
npm test                                       # 画面のテスト（状態の選択肢を、状態遷移表と照合）
cd frontend && npm run build && cd ..
E2E=1 pytest -q -m e2e                         # ブラウザの操作確認（playwright install chromium が必要）
PERF=1 pytest -q -m perf                       # 性能（10,000 件・同時 30 人）
python scripts/mutation_check.py               # わざと誤りを入れて、テストが落ちるか確かめる

# 確認環境・本番（Docker が必要）
cp .env.example .env && chmod 600 .env           # POSTGRES_PASSWORD・SECRET_KEY を、ランダムな値に
scripts/gen_selfsigned_cert.sh localhost         # 確認環境用の証明書（本番は、正式な証明書）
scripts/deploy.sh v09-infra                      # 反映（失敗したら、自動で、前の状態に戻る）。smoke.sh で動作の確認
```

`AI_MODE` の既定は `mock`（**API キーなしで動く。費用は、かからない**）、`MAIL_MODE` の既定は `log`（メールを、送らず、ログに出す）です。

## 構成

| パス | 内容 |
|---|---|
| `app/` | アプリケーション（FastAPI。routers／services／adapters／models）|
| `frontend/` | **画面**（React＋TypeScript＋Vite）|
| `tests/` | テスト（pytest。契約・競合・結合・受け入れ・評価・E2E・性能・追跡表／テスト仕様書の検査）|
| `docker-compose.production.yml`・`deploy/` | **確認環境・本番向けの構成**（開発用に重ねる）・入口（nginx）の設定・証明書の置き場所 |
| `migrations/`・`alembic.ini` | **データベースの構造の変更**（Alembic。PostgreSQL 専用）|
| `docs/db/` | **物理設計・マイグレーション手順・バックアップと復元の設計・保持と削除・性能と索引の測定結果** |
| `docs/infra/` | **インフラ構成・デプロイ手順書・障害対応の初動・運用チェックリスト・確認環境での確認結果** |
| `docs/test/` | **テスト方針・テスト仕様書（自動生成）・動作確認書・性能試験結果・評価結果・ミューテーション結果・カバレッジ** |
| `docs/` | 巻ごとの成果物（要件、設計、手順書）。巻が進むと増える。**`docs/records/`** は、記録（実装問題、決定、日誌）|
| `CLAUDE.md` | **AI への規則（指示ファイル）** |
| `.claude/settings.json` | **AI ツールの権限**（拒否・確認・許可）|
| `.github/pull_request_template.md` | PR のひな形 |
| `scripts/check_publish.sh` | **公開前の機密検査**（全履歴を含む）|
| `docs/detail-design/` | **詳細設計**（シーケンス図、状態遷移表、処理詳細、エラー処理設計、ログ設計、連携仕様書、競合とトランザクション）|
| `docs/basic-design/` | **基本設計**（API 設計 openapi.yaml、画面設計、論理 ER、権限表、エラー設計、機能一覧）|
| `docs/concept/` | **概念設計**（用語集、コンテキスト図、業務フロー、ドメインモデル、アーキテクチャ方針）|
| `docs/requirements/` | **要件定義書**（ID・優先度・受入基準）、追跡表、ヒアリング記録、曖昧さの検出 |
| `scripts/gen_traceability.py` | 要件の ID から、追跡表を作る |
| `docker-compose.yml` | 開発用の構成。**ポートは 127.0.0.1 だけに公開**（理由は、ファイル内のコメント）|
| `.github/workflows/ci.yml` | CI（lint、型、テスト＋カバレッジ、PostgreSQL での競合テスト、ブラウザの操作確認、画面の型検査・テスト、Docker のビルド確認。ミューテーション検査は、手動のワークフロー）|

## 巻とタグ

各巻の終わりの状態に、タグを付けます。**読者は、巻のタグから始められます。**

| タグ | 巻 | 状態 |
|---|---|---|
| `v01-concept` | 1. 概念 | 骨格（`/health`、CI、Compose）|
| `v02-kiso` | 2. 基礎編 | 記録の仕組み（`docs/records/`）、指示ファイル、PR と CI の運用 |
| `v03-requirements` | 3. 要件定義編 | 要件定義書（`docs/requirements/`）|
| `v04-concept-design` | 4. 概念設計編 | 用語集、ドメインモデル、決定の記録 |
| `v05-basic-design` | 5. 基本設計編 | API 設計（OpenAPI）、画面遷移、論理 ER、権限表 |
| `v06-detail-design` | 6. 詳細設計編 | シーケンス図、状態遷移、エラー設計 |
| `v07-coding` | 7. コーディング編 | **実装**（16 の操作、画面、契約テスト、競合テスト）。**設計の穴の記録**|
| `v08-test` | 8. テスト編 | **テスト方針・仕様書・結果**（`docs/test/`）、結合・受け入れ・評価・E2E・性能・ミューテーション検査 |
| `v09-infra` | 9. インフラ構築編 | **確認環境・本番の構成**（`docker-compose.production.yml`・nginx・HTTPS）、**反映・巻き戻し・動作の確認・外形監視・バックアップ**（`scripts/`）、`docs/infra/` |
| `v11-sec` | 11. セキュリティ編 | **脅威モデル**（`docs/security/`）、**トークン・パスワード・署名の鍵の、検査**、**AI の入出力の制御**、**DB の権限の分離**、**監査ログの封印**、**依存の固定と検査**、**個人情報の削除の請求への対応**、**攻撃のテスト**（`tests/test_security_attacks.py`）|
| `v10-db` | 10. DB 編 | **物理設計**（制約・索引）、**マイグレーション**（`migrations/`）、**バックアップと復元**、保持期間、**100 万件での測定**（`docs/db/`）|
| `v11-security` | 11. セキュリティ編 | 脅威モデル、対策、チェックリスト |
| `v12-ops` | 12. 運用・保守編 | **ログからの監視**（`scripts/ops_report.py`・閾値 `ops/thresholds.json`）、**使える状態の確認**（`/health/ready`）、**DB の健康診断**、**失敗の通知**（systemd）、**復旧の訓練**（RTO/RPO）、**保守の終了の一覧**、**AI の運用の評価**（`docs/ops/`）|

（巻の公開に合わせて、タグを追加します。）

## ライセンス

**MIT**（`LICENSE`）。コードは、自由に使えます。Zenn 本の本文は、別の扱いです。

## 注意

- **認証情報を、コードに書かない。** `.env` を使い、`.env` は git に入れません。
- 本リポジトリの AI 機能は、**API キーなしで動くモック**を用意します（コーディング編 `v07-coding` 以降）。読者に、費用を求めません。
