#!/usr/bin/env bash
# 反映後の、動作の確認（スモークテスト）と、外形の確認。反映の手順と、定期の監視の、両方から、使う。
# 作業は、リポジトリの、ルートで、行う（Compose の、プロジェクトを、見つけるため）。
# 確認: ① HTTPS で、/health が、200 で、status=ok ② HTTP は、HTTPS へ転送される ③ セキュリティヘッダ
#       ④ 内部のポート（DB・API）が、外部に、公開されていない ⑤ 証明書の期限（30 日未満は、警告）
#       ⑥ セキュリティ（セキュリティ編）: バージョンの非表示・API の文書の非公開・キャッシュの禁止・古い TLS の拒否・登録の回数制限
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

ready="$("${CURL[@]}" "$BASE/health/ready" 2>/dev/null || true)"
echo "$ready" | grep -q '"status":"ok"' && ok "/health/ready（データベースまで）: $ready" || ng "/health/ready が、正常でない: ${ready:-応答なし}"

host="$(echo "$BASE" | sed -E 's#https?://([^/:]+).*#\1#')"
code="$(curl -sS --max-time 10 -o /dev/null -w '%{http_code} %{redirect_url}' "http://${host}:${HTTP_PORT}/" 2>/dev/null || true)"
case "$code" in 301\ https://*) ok "HTTP は、HTTPS へ転送される" ;; *) ng "HTTP の転送が、正しくない: $code" ;; esac

headers="$("${CURL[@]}" -I "$BASE/" 2>/dev/null | tr -d '\r')"
for h in "strict-transport-security" "x-content-type-options" "x-frame-options" "content-security-policy"; do
  echo "$headers" | grep -qi "^${h}:" && ok "ヘッダ: $h" || ng "ヘッダがない: $h"
done

# 内部のサービス（DB・API・画面）が、外に、公開されていないこと。
# 同じ機器の、別のシステムが、同じポート（5432 など）を使っていても、誤検知しないよう、
# この構成（Compose のプロジェクト）が、公開しているポートを、直接、調べる。
# Docker がない機器（外部の、別の機器）から、確認する時は、SMOKE_PROBE_PORTS=1 で、ポートへ、接続を試みる。
COMPOSE_FILES=(-f docker-compose.yml -f docker-compose.production.yml)
if [ "${SMOKE_PROBE_PORTS:-0}" != "1" ] && command -v docker >/dev/null 2>&1    && published="$(cd "$(dirname "$0")/.." && docker compose "${COMPOSE_FILES[@]}" ps --format '{{.Service}}|{{.Ports}}' 2>/dev/null)"    && [ -n "$published" ]; then
  leaked="$(echo "$published" | grep -v '^edge|' | grep -- '->' || true)"
  if [ -z "$leaked" ]; then ok "公開しているのは、edge だけ（db・api・web は、公開していない）"; else ng "edge 以外が、公開されている: $leaked"; fi
else
  for port in 5432 8000 8080; do
    if (exec 3<>"/dev/tcp/${host}/${port}") 2>/dev/null; then ng "ポート ${port} が、公開されている"; else ok "ポート ${port}: 公開されていない"; fi
  done
fi

# ⑥ セキュリティの外形の確認（攻める側と、同じ目で、見る）-----------------------------------------
server="$(echo "$headers" | grep -i '^server:' | head -1 | tr -d '\r')"
case "$server" in *[0-9]*/*|*/[0-9]*) ng "Server ヘッダに、バージョンが、出ている: $server" ;; *) ok "Server ヘッダに、バージョンが、出ていない: ${server:-（なし）}" ;; esac
for path in /docs /redoc /openapi.json /api/openapi.json; do
  page="$("${CURL[@]}" "$BASE$path" 2>/dev/null || true)"
  if echo "$page" | grep -qiE 'swagger|redoc|"openapi"'; then ng "API の文書が、公開されている: $path"; else ok "API の文書は、公開されていない: $path"; fi
done
login_headers="$("${CURL[@]}" -i -X POST -H 'Content-Type: application/json' -d '{"email":"nobody@example.com","password":"x"}' "$BASE/api/auth/login" 2>/dev/null | tr -d '\r')"
echo "$login_headers" | grep -qi '^cache-control: no-store' && ok "API の応答は、キャッシュされない（no-store）" || ng "API の応答に、Cache-Control: no-store が、ない"
if "${CURL[@]}" --tlsv1.0 --tls-max 1.1 -o /dev/null "$BASE/health" 2>/dev/null; then ng "TLS 1.1 以下で、接続できてしまう"; else ok "TLS 1.1 以下は、拒否される"; fi
# 自己登録は、入口で、回数を、制限する（不正な内容を、送るので、アカウントは、作られない）
limited=0
for i in $(seq 1 15); do
  code="$("${CURL[@]}" -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' -d '{}' "$BASE/api/auth/register" 2>/dev/null || true)"
  [ "$code" = "429" ] && { limited=1; break; }
done
[ "$limited" = "1" ] && ok "登録の回数制限が、効いている（429）" || ng "登録を、連続して、送っても、制限されない"

# API の文書は、内部のネットワークからも、見えない（edge は、/api と /health だけ中継するので、外からは、元々、届かない。
# 内部の人・設定の誤りで、届く経路を、塞ぐ。決定 0045）。web のコンテナから、API に、直接、取りに行く
if [ "${SMOKE_PROBE_PORTS:-0}" != "1" ] && command -v docker >/dev/null 2>&1; then
  if docker compose "${COMPOSE_FILES[@]}" exec -T web wget -q -O /dev/null http://api:8000/openapi.json 2>/dev/null; then
    ng "API の文書が、内部から、見えてしまう（/openapi.json）"
  else
    ok "API の文書は、内部のネットワークからも、見えない"
  fi
fi

# アプリ用の、データベース利用者の、権限（権限を、絞った。決定 0049）。この構成の、データベースに、実際に、接続して、確かめる
if [ "${SMOKE_PROBE_PORTS:-0}" != "1" ] && command -v docker >/dev/null 2>&1 && [ -f .env ]; then
  app_pw="$(grep '^APP_DB_PASSWORD=' .env | cut -d= -f2-)"
  dbx() { docker compose "${COMPOSE_FILES[@]}" exec -T -e PGPASSWORD="$app_pw" db psql -h 127.0.0.1 -U helpdesk_app -d helpdesk -tAc "$1" 2>&1; }
  if [ -n "$app_pw" ] && [ "$(dbx 'SELECT 1')" = "1" ]; then
    ok "アプリ用の利用者で、接続・参照できる"
    for sql in "DROP TABLE tickets" "DELETE FROM audit_logs" "UPDATE audit_logs SET action = 'x'" "CREATE TABLE smoke_evil (id int)"; do
      # 出力を、先に、変数に、取る。（pipefail の下で、`| grep -q` を使うと、grep が、先に、終わり、左側が、SIGPIPE で、失敗する。#030）
      out="$(dbx "$sql")"
      case "$out" in
        *"must be owner"*|*"permission denied"*) ok "拒否される: $sql" ;;
        *) ng "アプリ用の利用者で、実行できてしまう（または、結果が、不明）: $sql → ${out:-（出力なし）}" ;;
      esac
    done
  else
    ng "アプリ用の利用者（helpdesk_app）で、データベースに、接続できない"
  fi
fi

if command -v openssl >/dev/null 2>&1; then
  end="$(echo | openssl s_client -connect "${host}:${BASE##*:}" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)"
  if [ -n "$end" ]; then
    days=$(( ($(date -d "$end" +%s) - $(date +%s)) / 86400 )) 2>/dev/null || days=-1
    if [ "$days" -ge 30 ]; then ok "証明書の期限: あと ${days} 日"; elif [ "$days" -ge 0 ]; then ng "証明書の期限が近い: あと ${days} 日"; fi
  fi
fi

[ "$fail" = "0" ] && echo "結果: 正常" || echo "結果: 異常あり"
exit "$fail"
