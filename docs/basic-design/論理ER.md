# 論理 ER（論理データモデル）

**ドメインモデル（概念）から、項目・型・必須・キー・制約**を決める。**テーブル・インデックス・パーティションなどの物理は、DB 編。**

```mermaid
erDiagram
    users ||--o{ tickets : "作成する（requester_id）"
    users |o--o{ tickets : "担当する（assignee_id）"
    tickets ||--o{ comments : "持つ"
    tickets ||--o{ ai_drafts : "持つ"
    tickets ||--o{ attachments : "持つ"
    users ||--o{ comments : "書く"
    users |o--o{ ai_drafts : "承認する（approved_by）"
    users ||--o{ audit_logs : "行う"
    users {
        int id PK
        string email UK
        string password_hash
        string role
        boolean active
        int failed_login_count
        datetime locked_until
        datetime created_at
    }
    tickets {
        int id PK
        string title
        string body
        string category
        string status
        int requester_id FK
        int assignee_id FK
        datetime created_at
        datetime updated_at
        datetime resolved_at
        datetime closed_at
    }
    comments {
        int id PK
        int ticket_id FK
        int author_id FK
        string body
        datetime created_at
    }
    ai_drafts {
        int id PK
        int ticket_id FK
        string draft_text
        string final_text
        int approved_by FK
        datetime approved_at
        string similar_ticket_ids
        string warnings
        datetime created_at
    }
    attachments {
        int id PK
        int ticket_id FK
        string filename
        string content_type
        int size
        string storage_key
        int uploaded_by FK
        datetime created_at
    }
    audit_logs {
        int id PK
        int actor_id FK
        string action
        string target_type
        int target_id
        datetime at
        int seal_seq
        string seal_hash
    }
```

## 1. エンティティ → テーブル

| エンティティ | コード上の名前 | テーブル | 補足 |
|---|---|---|---|
| 利用者 | `User` | `users` | ロール・有効／無効・ログインの失敗の回数 |
| 問い合わせ | `Ticket` | `tickets` | 状態・カテゴリ |
| コメント | `Comment` | `comments` | 問い合わせの一部（集約）|
| 回答案 | `AiDraft` | `ai_drafts` | 元の案・最終文・承認（集約）|
| 監査ログ | `AuditLog` | `audit_logs` | **追記のみ** |
| 添付ファイル | `Attachment` | `attachments` | REQ-TKT-007（Could）。ファイルの実体は、保存領域（`storage_key`）|

## 2. 項目

### users

| 項目 | 論理型 | 必須 | 制約・意味 |
|---|---|---|---|
| `id` | 整数 | ○ | 主キー |
| `email` | 文字列（254）| ○ | **一意**。形式の検証 |
| `password_hash` | 文字列 | ○ | **ハッシュ**（平文は、保存しない。NFR-SEC-001）|
| `role` | 区分 | ○ | requester／agent／admin |
| `active` | 真偽 | ○ | **false は、無効化**（ログイン不可）|
| `failed_login_count` | 整数 | ○ | 連続失敗の回数（成功で、0 に戻す）|
| `locked_until` | 日時 | — | **ロックの解除時刻**（5 回連続失敗で、15 分後）|
| `created_at` | 日時 | ○ | |

### tickets

| 項目 | 論理型 | 必須 | 制約・意味 |
|---|---|---|---|
| `id` | 整数 | ○ | 主キー |
| `title` | 文字列（1〜100）| ○ | |
| `body` | 文字列（1〜5,000）| ○ | |
| `category` | 区分 | ○ | account／device／application／other |
| `status` | 区分 | ○ | new／in_progress／resolved／closed。**許される遷移だけ**（不変条件 I1）|
| `requester_id` | 整数 | ○ | 外部キー（users）。**依頼者** |
| `assignee_id` | 整数 | — | 外部キー（users）。**未割当は、空**。担当者・管理者だけ（I7）|
| `created_at` | 日時 | ○ | |
| `updated_at` | 日時 | ○ | |
| `resolved_at` | 日時 | — | **解決になった日時**。**自動クローズの起点**（解決から 7 日）。**再依頼・戻しで、空**（決定 0015）|
| `closed_at` | 日時 | — | クローズの日時。**保持期間（3 年）の起点**（I8）|

### comments

| 項目 | 論理型 | 必須 | 制約・意味 |
|---|---|---|---|
| `id` | 整数 | ○ | 主キー |
| `ticket_id` | 整数 | ○ | 外部キー（tickets）|
| `author_id` | 整数 | ○ | 外部キー（users）|
| `body` | 文字列（1〜2,000）| ○ | |
| `created_at` | 日時 | ○ | |

### ai_drafts

| 項目 | 論理型 | 必須 | 制約・意味 |
|---|---|---|---|
| `id` | 整数 | ○ | 主キー |
| `ticket_id` | 整数 | ○ | 外部キー（tickets）|
| `draft_text` | 文字列 | ○ | **AI が作った、元の案**（承認後も、**変更不可**。I4）|
| `final_text` | 文字列（〜2,000）| — | **承認時の、最終文**。承認前は、空 |
| `approved_by` | 整数 | — | 外部キー（users）。**承認前は、空**（I3）|
| `approved_at` | 日時 | — | 承認の日時 |
| `similar_ticket_ids` | 文字列 | ○ | **根拠にした、類似の問い合わせの ID**（最大 3 件。カンマ区切り。**既定は、空**）（決定 0028）|
| `warnings` | 文字列 | ○ | **出力の検査の警告**（コードを、カンマ区切り。**既定は、空 ＝ 警告なし**。external_url・markdown_image・contact_info・instruction_echo・hidden_characters）（決定 0047）|
| `created_at` | 日時 | ○ | |

### attachments

| 項目 | 論理型 | 必須 | 制約・意味 |
|---|---|---|---|
| `id` | 整数 | ○ | 主キー |
| `ticket_id` | 整数 | ○ | 外部キー（tickets）|
| `filename` | 文字列 | ○ | 元のファイル名 |
| `content_type` | 区分 | ○ | image/png、image/jpeg、application/pdf |
| `size` | 整数 | ○ | **5MB（5,242,880 バイト）以下** |
| `storage_key` | 文字列 | ○ | 保存領域での、場所 |
| `uploaded_by` | 整数 | ○ | 外部キー（users）|
| `created_at` | 日時 | ○ | |

### audit_logs

| 項目 | 論理型 | 必須 | 制約・意味 |
|---|---|---|---|
| `id` | 整数 | ○ | 主キー |
| `actor_id` | 整数 | — | 外部キー（users）。**誰が**。**空 ＝ システムの実行**（自動クローズ。決定 0017）|
| `action` | 文字列 | ○ | **何を**（create_ticket、change_status、assign、approve_draft、change_role、anonymize_user など）|
| `target_type` | 文字列 | ○ | 対象の種類 |
| `target_id` | 整数 | ○ | 対象の ID |
| `at` | 日時 | ○ | **いつ** |
| `seal_seq` | 整数 | — | **封印の通し番号**（改ざんの検知。封印の前は、空。**一意**）（決定 0048）|
| `seal_hash` | 文字列（64）| — | **封印のハッシュ**（鍵つき。前の行の、ハッシュに、つなぐ）。封印の前は、空 |

> **機密を、含めない**（パスワード・トークン。REQ-AUD-001）。**追記のみ**（更新・削除の経路を、作らない。I6）。

## 3. 不変条件を、どこで守るか

| 不変条件 | 守る場所 | 理由 |
|---|---|---|
| I1 状態の遷移 | **サービス層**（遷移表）＋ 区分の制約 | 業務ルール |
| I2 自分の問い合わせだけ | **サービス層（認可）** | 業務ルール |
| I3 承認前は、見えない・返信されない | **サービス層**＋ `approved_by` が、空の間は、コメントを作らない | 業務ルール |
| I4 承認後の、元の案は、変更不可 | **サービス層**（更新の経路が、ない）＋ 物理設計で、制約を検討 | 整合 |
| I5 最後の管理者 | **サービス層**（トランザクション内で、数える）| 競合に注意（DB 編）|
| I6 監査ログは、追記のみ | **更新・削除の、経路を、作らない** | 改ざんの防止 |
| メールの一意 | **DB の一意制約** | **確実に、守る**（アプリの確認だけでは、競合で破れる）|
| 外部キー | **DB の外部キー制約** | 参照の整合 |

> **DB の制約で、守れるものは、DB で守る**（アプリの不具合でも、破れない）。**業務ルールは、サービス層**。詳しくは、『DB 編』。

## 4. 検索・性能の、設計上の注意（物理は、DB 編）

| 要件 | 設計上の注意 |
|---|---|
| REQ-SRCH-001（全文検索）| `title`・`body` が、**検索の対象**（決定 0008）|
| REQ-SRCH-002（絞り込み）| `status`・`category`・`created_at` が、**絞り込みの対象** |
| NFR-PERF-001（1 万件で 1 秒）| **一覧は、ページ単位**（1 ページ 20 件）。**集計は、期間で絞る** |
| NFR-DATA-001（保持 3 年）| `closed_at` が、**削除対象の判定**の起点 |
