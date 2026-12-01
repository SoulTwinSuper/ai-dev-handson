#!/usr/bin/env bash
# データベースの、バックアップと復元（最小の手順。保持期間・世代・暗号化・遠隔地の設計は、DB 編）。
# 使い方:
#   scripts/backup_db.sh backup [出力先のフォルダ（既定: backups）]     → backups/helpdesk-日時.sql.gz
#   scripts/backup_db.sh restore <ファイル> [DB 名（既定: helpdesk_restore）] → 別の DB に、復元（本番の DB を、上書きしない）
# 復元は、まず、別の DB で、確かめる（復元の訓練）。本番の DB への、復元は、手で、慎重に。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.production.yml)
cmd="${1:?使い方: backup | restore <ファイル> [DB 名]}"

case "$cmd" in
  backup)
    dir="${2:-backups}"
    mkdir -p "$dir"
    file="$dir/helpdesk-$(date +%Y%m%d-%H%M%S).sql.gz"
    "${COMPOSE[@]}" exec -T db pg_dump -U helpdesk --no-owner helpdesk | gzip > "$file"
    chmod 600 "$file"
    # 空・壊れたバックアップを、残さない
    if [ "$(gzip -dc "$file" | wc -l)" -lt 10 ]; then rm -f "$file"; echo "NG: バックアップが、空に近い"; exit 1; fi
    echo "作成した: $file（$(du -h "$file" | cut -f1)）"
    ;;
  restore)
    file="${2:?復元するファイルを、指定する}"
    name="${3:-helpdesk_restore}"
    [ "$name" != "helpdesk" ] || { echo "NG: 本番の DB（helpdesk）への、復元は、このスクリプトでは、行わない"; exit 2; }
    "${COMPOSE[@]}" exec -T db psql -U helpdesk -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS ${name}" -c "CREATE DATABASE ${name}"
    gzip -dc "$file" | "${COMPOSE[@]}" exec -T db psql -U helpdesk -d "$name" -v ON_ERROR_STOP=1 -q >/dev/null
    echo "復元した: DB ${name}。確認: ${COMPOSE[*]} exec db psql -U helpdesk -d ${name} -c 'SELECT count(*) FROM tickets'"
    ;;
  *) echo "使い方: backup | restore <ファイル> [DB 名]"; exit 2 ;;
esac
