#!/usr/bin/env bash
# データベースの、バックアップと復元（設計: docs/db/バックアップと復元の設計.md。決定 0043）。
#
# 使い方:
#   scripts/backup_db.sh backup [出力先]                  バックアップ（DB ＋ 添付ファイル）を取り、検査し、古い世代を消す
#   scripts/backup_db.sh verify <ファイル>                 別の一時 DB に、復元して、中身を検査し、消す（復元の訓練。所要時間を表示）
#   scripts/backup_db.sh restore <ファイル> [DB 名]        別の DB に、復元する（既定: helpdesk_restore）。本番の DB へは、行わない
#
# 環境変数:
#   BACKUP_KEEP=7                   残す世代の数（要件 NFR-OPS-002: 日次で、7 世代）
#   BACKUP_PASSPHRASE_FILE=<ファイル> 指定すると、暗号化する（AES-256。ファイルは、権限 600。値は、ここに、書かない）
#   BACKUP_AFTER_HOOK=<コマンド>    成功の後に、実行する（別の機器への複製。例: rsync -a "$BACKUP_FILE" backup@host:/backups/）
#   BACKUP_DATABASE_URL=<接続先>    Docker を使わず、手元の pg_dump・psql で、直接、接続する（開発・CI）
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
KEEP="${BACKUP_KEEP:-7}"
cmd="${1:?使い方: backup | verify <ファイル> | restore <ファイル> [DB 名]}"

# --- データベースへの、接続の方法（Docker の db コンテナ、または、直接）---
if [ -n "${BACKUP_DATABASE_URL:-}" ]; then
  base_url="${BACKUP_DATABASE_URL%/*}"
  db_name="${BACKUP_DATABASE_URL##*/}"
  pg_dump_cmd()    { pg_dump -Fc --no-owner "$BACKUP_DATABASE_URL" "$@"; }
  psql_cmd()       { local d="$1"; shift; PGOPTIONS='-c client_min_messages=warning' psql "${base_url}/${d}" -v ON_ERROR_STOP=1 -q "$@"; }
  pg_restore_cmd() { local d="$1"; shift; pg_restore --no-owner --no-privileges -d "${base_url}/${d}" "$@"; }
  pg_list_cmd()    { pg_restore --list "$1" >/dev/null; }
else
  COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.production.yml)
  db_name=helpdesk
  pg_dump_cmd()    { "${COMPOSE[@]}" exec -T db pg_dump -U helpdesk -Fc --no-owner helpdesk "$@"; }
  psql_cmd()       { local d="$1"; shift; "${COMPOSE[@]}" exec -T db psql -U helpdesk -d "$d" -v ON_ERROR_STOP=1 -q "$@"; }
  pg_restore_cmd() { local d="$1"; shift; "${COMPOSE[@]}" exec -T db pg_restore -U helpdesk --no-owner --no-privileges -d "$d" "$@"; }
  pg_list_cmd()    { "${COMPOSE[@]}" exec -T db pg_restore --list < "$1" >/dev/null; }
fi

decrypt_to() {  # <入力> <出力>: 暗号化されていれば、復号する
  case "$1" in
    *.enc)
      [ -n "${BACKUP_PASSPHRASE_FILE:-}" ] || { echo "NG: 暗号化されている。BACKUP_PASSPHRASE_FILE を、指定する"; exit 2; }
      openssl enc -d -aes-256-cbc -pbkdf2 -in "$1" -out "$2" -pass "file:${BACKUP_PASSPHRASE_FILE}" ;;
    *) cp "$1" "$2" ;;
  esac
}

case "$cmd" in
  backup)
    dir="${2:-backups}"
    mkdir -p "$dir"
    chmod 700 "$dir"
    stamp="$(date +%Y%m%d-%H%M%S)"
    file="$dir/helpdesk-${stamp}.dump"
    # 一時の名前（.partial）に、書き、**読めることを、確認してから**、本来の名前にする。失敗しても、空のファイルを、残さない
    # （残すと、世代に、数えられ、古い、正常な、バックアップを、押し出してしまう。#038）
    part="$file.partial"
    trap 'rm -f "$part"' EXIT
    pg_dump_cmd > "$part" || { echo "NG: バックアップの、取得に、失敗（データベースに、接続できない 等）"; exit 1; }
    # 空・壊れたバックアップを、残さない（読めることを、確認する）
    if [ ! -s "$part" ] || ! pg_list_cmd "$part" 2>/dev/null; then echo "NG: バックアップが、空・または、読めない"; exit 1; fi
    mv "$part" "$file"
    # 添付ファイル（volume）も、同じ時点で、取る（DB の添付の行と、実体が、そろう）
    if [ -z "${BACKUP_DATABASE_URL:-}" ]; then
      att="$dir/attachments-${stamp}.tar.gz"
      "${COMPOSE[@]}" exec -T api tar -C /data/attachments -czf - . > "$att"
      chmod 600 "$att"
    fi
    if [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
      [ "$(stat -c '%a' "$BACKUP_PASSPHRASE_FILE" 2>/dev/null || stat -f '%Lp' "$BACKUP_PASSPHRASE_FILE")" = "600" ] || { rm -f "$file"; echo "NG: パスフレーズのファイルの権限が 600 でない"; exit 2; }
      openssl enc -aes-256-cbc -pbkdf2 -in "$file" -out "$file.enc" -pass "file:${BACKUP_PASSPHRASE_FILE}"
      rm -f "$file"; file="$file.enc"
    fi
    chmod 600 "$file"
    (cd "$dir" && sha256sum "$(basename "$file")" > "$(basename "$file").sha256")
    # 古い世代を、消す（新しい順に、KEEP 個を残す）
    ls -1t "$dir"/helpdesk-*.dump* 2>/dev/null | grep -v '\.sha256$' | tail -n +$((KEEP + 1)) | while read -r old; do
      rm -f "$old" "$old.sha256" "$dir/attachments-$(basename "$old" | sed -E 's/^helpdesk-([0-9-]+)\..*/\1/').tar.gz"
    done
    echo "作成した: $file（$(du -h "$file" | cut -f1)）。残している世代: $(ls -1 "$dir"/helpdesk-*.dump* 2>/dev/null | grep -vc '\.sha256$')（上限 ${KEEP}）"
    if [ -n "${BACKUP_AFTER_HOOK:-}" ]; then BACKUP_FILE="$file" bash -c "$BACKUP_AFTER_HOOK" && echo "後処理: 完了" || { echo "NG: 後処理が失敗（別の機器への複製を、確認）"; exit 3; }; fi
    ;;

  restore|verify)
    file="${2:?ファイルを、指定する}"
    if [ "$cmd" = "verify" ]; then name="helpdesk_verify_$$"; else name="${3:-helpdesk_restore}"; fi
    [ "$name" != "$db_name" ] || { echo "NG: 本番の DB（${db_name}）への、復元は、このスクリプトでは、行わない"; exit 2; }
    [ ! -f "$file.sha256" ] || (cd "$(dirname "$file")" && sha256sum -c "$(basename "$file").sha256" >/dev/null) || { echo "NG: チェックサムが、一致しない（壊れている）"; exit 1; }
    work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
    decrypt_to "$file" "$work/dump"
    started="$(date +%s)"
    psql_cmd postgres -c "DROP DATABASE IF EXISTS ${name}" -c "CREATE DATABASE ${name}" </dev/null
    if [ -n "${BACKUP_DATABASE_URL:-}" ]; then pg_restore_cmd "$name" "$work/dump"; else pg_restore_cmd "$name" < "$work/dump"; fi
    seconds=$(( $(date +%s) - started ))
    if [ "$cmd" = "verify" ]; then
      # 復元した中身の、検査: 表が、そろい、データが、あり、マイグレーションの版が、記録されている
      tables="$(psql_cmd "$name" -tA -c "select count(*) from information_schema.tables where table_schema='public'" </dev/null)"
      tickets="$(psql_cmd "$name" -tA -c "select count(*) from tickets" </dev/null)"
      version="$(psql_cmd "$name" -tA -c "select version_num from alembic_version" </dev/null 2>/dev/null || echo なし)"
      psql_cmd postgres -c "DROP DATABASE IF EXISTS ${name}" </dev/null
      echo "検査: 表 ${tables} 個、問い合わせ ${tickets} 件、マイグレーションの版 ${version}。復元に要した時間: ${seconds} 秒"
      [ "$tables" -ge 6 ] || { echo "NG: 表が、足りない"; exit 1; }
    else
      echo "復元した: DB ${name}（${seconds} 秒）。確認: psql の、問い合わせ件数・マイグレーションの版"
    fi
    ;;
  *) echo "使い方: backup | verify <ファイル> | restore <ファイル> [DB 名]"; exit 2 ;;
esac
