#!/usr/bin/env bash
# 通知（運用・保守編 第 5 章。決定 0056）。失敗・異常を、**必ず、記録し、設定されていれば、外へ送る**。
# 記録: システムのログ（journald）と、ファイル（NOTIFY_LOG。既定: ./notifications.log）。外へ: NOTIFY_WEBHOOK_URL（JSON を POST）。
# 本文に、認証情報・個人情報を、含めない（件名と、短い説明だけ）。通知の、送信に、失敗しても、記録は、残る。
#
# 使い方: scripts/notify.sh <重大度 info|warn|critical> <件名> [説明]
set -uo pipefail
severity="${1:?使い方: notify.sh <info|warn|critical> <件名> [説明]}"
subject="${2:?件名がない}"
detail="${3:-}"
case "$severity" in info|warn|critical) ;; *) echo "重大度は、info・warn・critical" >&2; exit 2 ;; esac

host="$(hostname 2>/dev/null || echo unknown)"
now="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
log_file="${NOTIFY_LOG:-$(cd "$(dirname "$0")/.." && pwd)/notifications.log}"
line="$now | $severity | $host | $subject | $detail"

echo "$line" >> "$log_file"
command -v logger >/dev/null 2>&1 && logger -t helpdesk-notify -p "user.$([ "$severity" = critical ] && echo crit || echo notice)" -- "$severity: $subject $detail"

if [ -n "${NOTIFY_WEBHOOK_URL:-}" ] && command -v curl >/dev/null 2>&1; then
  payload="$(printf '{"severity":"%s","host":"%s","time":"%s","subject":"%s","detail":"%s"}' \
    "$severity" "$host" "$now" "${subject//\"/\\\"}" "${detail//\"/\\\"}")"
  if ! curl -sS --max-time 10 -X POST -H 'Content-Type: application/json' -d "$payload" "$NOTIFY_WEBHOOK_URL" >/dev/null 2>&1; then
    echo "$now | warn | $host | 通知の送信に失敗（記録は、残した） | $subject" >> "$log_file"
    exit 1
  fi
fi
exit 0
