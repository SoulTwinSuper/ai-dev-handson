# ai-dev-handson — 「AIを使用したシステム開発の技法」の実習システム

Zenn 本シリーズ「AIを使用したシステム開発の技法」で、**巻ごとに育てていく、動くシステム**です。題材は、**社内ヘルプデスク**（問い合わせの受付・対応と、AI の回答案）。

> **このリポジトリについて:** Zenn 本シリーズ「AIを使用したシステム開発の技法」の**実習用の見本**です（第 1 巻『概念』: https://zenn.dev/link/books/ai-dev-gijutsu-concept ）。**このリポジトリへの Issue・プルリクエストは、受け付けていません。** ご意見・ご質問は、Zenn の本のコメント欄へお願いします。コードは MIT ライセンスで、自由に使えます（フォークは自由です）。

> **状態: v0.7（コーディング編）。** **動きます。** 認証・問い合わせ・検索・AI の回答案（モック）・通知・管理・監査ログ・集計の **16 の操作（OpenAPI どおり）**と、**画面（React、6 画面）**が入りました。**設計書（OpenAPI・論理 ER・状態遷移表・権限表）と実装は、自動テストで、結ばれています**（契約テスト）。コーディング中に見つかった設計の穴は、`docs/records/decisions/`（0021〜0031）と `issues/`（004〜006）に、記録しています。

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
```

`AI_MODE` の既定は `mock`（**API キーなしで動く。費用は、かからない**）、`MAIL_MODE` の既定は `log`（メールを、送らず、ログに出す）です。

## 構成

| パス | 内容 |
|---|---|
| `app/` | アプリケーション（FastAPI。routers／services／adapters／models）|
| `frontend/` | **画面**（React＋TypeScript＋Vite）|
| `tests/` | テスト（pytest。**契約テスト**・競合テスト・ログと握り潰しの検査・追跡表の検査）|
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
| `.github/workflows/ci.yml` | CI（lint、テスト、PostgreSQL での競合テスト、画面の型検査・テスト、Docker のビルド確認）|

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
| `v08-test` | 8. テスト編 | UT／IT、テスト仕様、CI のグリーン |
| `v09-infra` | 9. インフラ構築編 | 確認環境・本番の構成、nginx、HTTPS、外形監視 |
| `v10-db` | 10. DB 編 | 物理設計、マイグレーション、バックアップ・復元 |
| `v11-security` | 11. セキュリティ編 | 脅威モデル、対策、チェックリスト |
| `v12-ops` | 運用・保守編（予定）| 監視、障害対応、更新計画 |

（巻の公開に合わせて、タグを追加します。）

## ライセンス

**MIT**（`LICENSE`）。コードは、自由に使えます。Zenn 本の本文は、別の扱いです。

## 注意

- **認証情報を、コードに書かない。** `.env` を使い、`.env` は git に入れません。
- 本リポジトリの AI 機能は、**API キーなしで動くモック**を用意します（コーディング編 `v07-coding` 以降）。読者に、費用を求めません。
