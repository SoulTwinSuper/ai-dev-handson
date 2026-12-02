#!/usr/bin/env bash
# 復旧の、通しの訓練（運用・保守編 第 5 章。要件 NFR-OPS-005。決定 0058）。
# バックアップ → **全てを、壊す**（コンテナ・ボリュームを、削除）→ バックアップから、**データベースと添付を、戻す** → 起動 → 動作の確認、を、
# 通しで、実行し、**復旧に要した時間（RTO）**と、**失われた時間（RPO）**を、測る。
#
# **訓練用の、環境だけで、実行する**（確認環境の、別のプロジェクト）。本番では、実行しない。誤って、本番で、実行しないよう、
#   ・COMPOSE_PROJECT_NAME が、`drill` か `handson` で、始まること
#   ・環境変数 DRILL_CONFIRM に、`destroy-<プロジェクト名>` を、指定すること
# を、要求する。壊すのは、そのプロジェクトの、コンテナと、ボリュームだけ。
#
# 使い方: DRILL_CONFIRM=destroy-handson-ops COMPOSE_PROJECT_NAME=handson-ops scripts/restore_drill.sh
# 環境変数: SMOKE_URL・HTTP_PORT（動作の確認）、BACKUP_PASSPHRASE_FILE（暗号化するとき）、DRILL_BACKUP_DIR（既定 ./backups）
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

project="${COMPOSE_PROJECT_NAME:-$(grep -E '^COMPOSE_PROJECT_NAME=' .env 2>/dev/null | cut -d= -f2-)}"
case "$project" in drill*|handson*) ;; *) echo "NG: 訓練用の、プロジェクトではない（COMPOSE_PROJECT_NAME='${project}'）。本番では、実行しない"; exit 2 ;; esac
[ "${DRILL_CONFIRM:-}" = "destroy-${project}" ] || { echo "NG: DRILL_CONFIRM=destroy-${project} を、指定する（コンテナとボリュームを、削除する）"; exit 2; }

export COMPOSE_PROJECT_NAME="$project"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.production.yml)
dir="${DRILL_BACKUP_DIR:-$ROOT/backups}"
Q() { "${COMPOSE[@]}" exec -T db psql -U helpdesk -d helpdesk -tAc "$1" 2>/dev/null; }
step() { echo "[$(date '+%T')] $*"; }
fail() { echo "NG: $*"; exit 1; }

step "① 訓練の前の、状態を、記録"
before_tickets="$(Q 'select count(*) from tickets')" || fail "データベースに、接続できない（訓練用の環境が、動いていること）"
before_files="$("${COMPOSE[@]}" exec -T api sh -c 'ls /data/attachments | wc -l' 2>/dev/null | tr -d '[:space:]')"
step "   問い合わせ ${before_tickets} 件・添付のファイル ${before_files} 個"

step "② バックアップ（DB ＋ 添付）"
"$ROOT/scripts/backup_db.sh" backup "$dir" || fail "バックアップに、失敗"
dump="$(ls -t "$dir"/helpdesk-*.dump* | grep -v '\.sha256$' | head -1)"
stamp="$(basename "$dump" | sed -E 's/^helpdesk-([0-9-]+)\..*/\1/')"
att="$dir/attachments-${stamp}.tar.gz"
[ -f "$att" ] || fail "添付のバックアップがない（$att）"
backup_epoch="$(stat -c %Y "$dump" 2>/dev/null || stat -f %m "$dump")"

disaster_epoch="$(date +%s)"
step "③ 災害: コンテナと、ボリュームを、全て、削除（この時点が、RTO の、開始）"
"${COMPOSE[@]}" down -v --remove-orphans >/dev/null 2>&1 || fail "削除に、失敗"
"${COMPOSE[@]}" ps -q 2>/dev/null | grep -q . && fail "コンテナが、残っている"

step "④ 復旧: データベースだけ、起動 → バックアップから、戻す"
"${COMPOSE[@]}" up -d db --wait >/dev/null 2>&1 || fail "データベースが、起動しない"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
case "$dump" in
  *.enc) [ -n "${BACKUP_PASSPHRASE_FILE:-}" ] || fail "暗号化されている（BACKUP_PASSPHRASE_FILE）"
         openssl enc -d -aes-256-cbc -pbkdf2 -in "$dump" -out "$work/dump" -pass "file:${BACKUP_PASSPHRASE_FILE}" || fail "復号に、失敗（パスフレーズ）" ;;
  *) cp "$dump" "$work/dump" ;;
esac
"${COMPOSE[@]}" exec -T db pg_restore -U helpdesk --no-owner --no-privileges -d helpdesk < "$work/dump" || fail "データベースの、復元に、失敗"

step "⑤ 全体を、起動（migrate が、アプリ用の、ロールを、作り直す。ロールは、バックアップに、含まれない）"
"${COMPOSE[@]}" up -d --wait --wait-timeout 240 >/dev/null 2>&1 || fail "全体が、healthy にならない"
"${COMPOSE[@]}" exec -T api tar -C /data/attachments -xzf - < "$att" || fail "添付の、復元に、失敗"
end_epoch="$(date +%s)"

step "⑥ 確認（データ・動作）"
after_tickets="$(Q 'select count(*) from tickets')"
after_files="$("${COMPOSE[@]}" exec -T api sh -c 'ls /data/attachments | wc -l' 2>/dev/null | tr -d '[:space:]')"
status=0
[ "$after_tickets" = "$before_tickets" ] && echo "  OK  問い合わせ ${after_tickets} 件（訓練の前と、同じ）" || { echo "  NG  問い合わせ ${after_tickets} 件（前: ${before_tickets}）"; status=1; }
[ "$after_files" = "$before_files" ] && echo "  OK  添付のファイル ${after_files} 個（前と、同じ）" || { echo "  NG  添付のファイル ${after_files} 個（前: ${before_files}）"; status=1; }
"$ROOT/scripts/smoke.sh" > "$work/smoke.txt" 2>&1 && echo "  OK  動作の確認（smoke）: 正常" || { echo "  NG  動作の確認（smoke）: 異常あり"; tail -8 "$work/smoke.txt"; status=1; }

rto=$(( end_epoch - disaster_epoch ))
rpo=$(( disaster_epoch - backup_epoch ))
echo "復旧に要した時間（RTO。災害から、全体の起動と、添付の復元まで）: ${rto} 秒"
echo "失われうる時間（RPO。バックアップから、災害まで）: ${rpo} 秒（この訓練では、バックアップの直後。通常は、最大 24 時間）"
[ "$status" = "0" ] && echo "結果: 復旧できた" || echo "結果: 復旧に、問題あり"
exit "$status"
