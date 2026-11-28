# ai-dev-handson — 「AIを使用したシステム開発の技法」の実習システム

Zenn 本シリーズ「AIを使用したシステム開発の技法」で、**巻ごとに育てていく、動くシステム**です。題材は、**社内ヘルプデスク**（問い合わせの受付・対応と、AI の回答案）。

> **状態: v0.1（骨格）。** 動くのは `/health` だけです。巻が進むごとに、機能と文書が積み上がります。

## 動かす

**方法 1: Docker Compose（推奨）**

```bash
cp .env.example .env        # POSTGRES_PASSWORD を変える
docker compose up --build
curl http://127.0.0.1:8000/health
```

**方法 2: Python だけで（DB なし。v0.1 は、これで足りる）**

```bash
python -m venv .venv
.venv/Scripts/activate      # Windows。Linux/Mac は source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q
uvicorn app.main:app --reload
```

## 構成

| パス | 内容 |
|---|---|
| `app/` | アプリケーション（FastAPI）|
| `tests/` | テスト（pytest）|
| `docs/` | 巻ごとの成果物（要件、設計、手順書）。巻が進むと増える |
| `docker-compose.yml` | 開発用の構成。**ポートは 127.0.0.1 だけに公開**（理由は、ファイル内のコメント）|
| `.github/workflows/ci.yml` | CI（lint、テスト、Docker のビルド確認）|

## 巻とタグ

各巻の終わりの状態に、タグを付けます。**読者は、巻のタグから始められます。**

| タグ | 巻 | 状態 |
|---|---|---|
| `v01-concept` | 1. 概念 | 骨格（`/health`、CI、Compose）|
| `v02-kiso` | 2. 基礎編 | 記録・レビュー・CI の運用 |
| `v03-requirements` | 3. 要件定義編 | 要件定義書（`docs/requirements/`）|
| …（以降は、本が進むごとに追加）| | |

## ライセンス

**MIT**（`LICENSE`）。コードは、自由に使えます。Zenn 本の本文は、別の扱いです。

## 注意

- **認証情報を、コードに書かない。** `.env` を使い、`.env` は git に入れません。
- 本リポジトリの AI 機能は、**API キーなしで動くモック**を用意します（v0.5 以降）。読者に、費用を求めません。
