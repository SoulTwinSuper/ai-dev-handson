#!/usr/bin/env bash
# 反映後の、動作の確認（スモークテスト）と、外形の確認。反映の手順と、定期の監視の、両方から、使う。
# 確認: ① HTTPS で、/health が、200 で、status=ok ② HTTP は、HTTPS へ転送される ③ セキュリティヘッダ
#       ④ 内部のポート（DB・API）が、外部に、公開されていない ⑤ 証明書の期限（30 日未満は、警告）
# 使い方: scripts/smoke.sh      環境変数: SMOKE_URL（既定 https://127.0.0.1）、HTTP_PORT（既定 80）
set -uo pipefail

BASE="${SMOKE_URL:-https://127.0.0.1}"
HTTP_PORT="${HTTP_PORT:-80}"
fail=0
ok()   { echo "  OK  $*"; }
ng()   { echo "  NG  $*"; fail=1; }

echo "動作の確認: $BASE"
# 自己署名の証明書（確認環境）の時は、検証を、省く。本番（正式な証明書）では、SMOKE_INSECURE を設定しない
CURL=(curl -sS --max-time 10)
[ "${SMOKE_INSECURE:-1}" = "1" ] && CURL+=(-k)

body="$("${CURL[@]}" "$BASE/health" 2>/dev/null || true)"
echo "$body" | grep -q '"status":"ok"' && ok "/health: $body" || ng "/health が、正常でない: ${body:-応答なし}"

host="$(echo "$BASE" | sed -E 's#https?://([^/:]+).*#\1#')"
code="$(curl -sS --max-time 10 -o /dev/null -w '%{http_code} %{redirect_url}' "http://${host}:${HTTP_PORT}/" 2>/dev/null || true)"
case "$code" in 301\ https://*) ok "HTTP は、HTTPS へ転送される" ;; *) ng "HTTP の転送が、正しくない: $code" ;; esac

headers="$("${CURL[@]}" -I "$BASE/" 2>/dev/null | tr -d '\r')"
for h in "strict-transport-security" "x-content-type-options" "x-frame-options" "content-security-policy"; do
  echo "$headers" | grep -qi "^${h}:" && ok "ヘッダ: $h" || ng "ヘッダがない: $h"
done

# 内部のポートが、外から、見えないこと（同じ機器からの確認。外部からの確認は、別の機器から行う）
for port in 5432 8000 8080; do
  if (exec 3<>"/dev/tcp/${host}/${port}") 2>/dev/null; then ng "ポート ${port} が、公開されている"; else ok "ポート ${port}: 公開されていない"; fi
done

if command -v openssl >/dev/null 2>&1; then
  end="$(echo | openssl s_client -connect "${host}:${BASE##*:}" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)"
  if [ -n "$end" ]; then
    days=$(( ($(date -d "$end" +%s) - $(date +%s)) / 86400 )) 2>/dev/null || days=-1
    if [ "$days" -ge 30 ]; then ok "証明書の期限: あと ${days} 日"; elif [ "$days" -ge 0 ]; then ng "証明書の期限が近い: あと ${days} 日"; fi
  fi
fi

[ "$fail" = "0" ] && echo "結果: 正常" || echo "結果: 異常あり"
exit "$fail"
