#!/usr/bin/env bash
# 確認環境・本番への、反映（デプロイ）。決まった手順を、1 つのコマンドにする（手順の抜け・順序の誤りを、防ぐ）。
#
# 使い方: scripts/deploy.sh <git の参照（タグ・ブランチ）>
# 手順:  ① 事前の確認（.env の権限・必須の設定・ディスク）→ ② 参照を、取得 → ③ ビルドして起動
#        → ④ 全サービスが、healthy になるのを、待つ → ⑤ 動作の確認（scripts/smoke.sh）
#        → 失敗したら、前の参照に、自動で、戻す（ロールバック）→ ⑥ 履歴に、記録
# 環境変数: COMPOSE_PROJECT_NAME（複数の環境を同じ機器に置く時）、DEPLOY_WAIT_SECONDS（既定 180）、
#           SMOKE_URL（既定 https://127.0.0.1）、HTTPS_PORT・HTTP_PORT（edge の公開ポート）
set -uo pipefail

# 全体を、関数に、包む。この手順は、途中で、git checkout で、自分自身（このファイル）を、書き換える。
# 関数は、最後まで、読み込まれてから、実行されるので、実行中に、ファイルが変わっても、影響しない。
main() {
umask 022  # 呼び出し元の umask に、依存しない（厳しいと、イメージの中の、ファイルが、実行ユーザーに、読めなくなる。#019）
REF="${1:?使い方: scripts/deploy.sh <git の参照（タグ・ブランチ）>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
WAIT="${DEPLOY_WAIT_SECONDS:-180}"
# 本番向けの設定は、必ず、2 つを重ねる（片方だけで起動すると、本番の設定が効かない）
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.production.yml)
HISTORY="$ROOT/deploy/DEPLOY_HISTORY.log"
log() { echo "[$(date '+%F %T')] $*"; }
record() { mkdir -p "$(dirname "$HISTORY")"; echo "$(date '+%F %T') | $1 | $2 -> $3 | $4" >> "$HISTORY"; }

# 同時に、2 つの反映を、実行しない（片方の巻き戻しと、もう片方の起動が、衝突し、「戻すのにも、失敗した」になる。#031）。
# ロックは、やり直し（exec）の後も、引き継がれる（開いたままの、ファイル記述子）。flock がない環境では、警告のみ
if [ -z "${DEPLOY_REEXECED:-}" ]; then
  if command -v flock >/dev/null 2>&1; then
    exec 9>"$ROOT/.deploy.lock"
    flock -n 9 || { log "NG: 別の反映が、実行中（.deploy.lock）。終わってから、やり直す"; exit 3; }
  else
    log "WARN: flock がない。同時に、2 つの反映を、実行しないこと"
  fi
fi

# 「前の状態」は、最初の実行（古い版のスクリプト）が、記録し、やり直しの実行（新しい版のスクリプト）に、渡す
previous="${DEPLOY_PREVIOUS:-$(git rev-parse --short HEAD 2>/dev/null || echo unknown)}"

# やり直しの実行（取得した、新しい版の手順）が、事前の確認で、失敗した時は、取得前の版に、戻す。
# （戻さないと、コードは、新しい版で、動いているコンテナは、古い版、という、食い違いが、残る。#028）
trap 'rc=$?; if [ "$rc" = "2" ] && [ -n "${DEPLOY_REEXECED:-}" ] && [ "$previous" != "unknown" ]   && [ "$(git rev-parse --short HEAD 2>/dev/null)" != "$previous" ]; then
  git checkout --quiet "$previous" && log "検査に失敗したので、取得前の版（$previous）に、戻した"; fi' EXIT

# ① 事前の確認 -------------------------------------------------------------
[ -f .env ] || { log "NG: .env がない（.env.example を、コピーして、値を設定する）"; exit 2; }
perm="$(stat -c '%a' .env 2>/dev/null || stat -f '%Lp' .env)"
[ "$perm" = "600" ] || { log "NG: .env の権限が $perm（600 にする: chmod 600 .env）"; exit 2; }
for key in POSTGRES_PASSWORD SECRET_KEY APP_DB_PASSWORD; do
  grep -q "^${key}=." .env || { log "NG: .env に ${key} がない"; exit 2; }
done
if grep -q '^POSTGRES_PASSWORD=change-me' .env; then log "NG: POSTGRES_PASSWORD が、既定値のまま"; exit 2; fi
# 同じ値の、使い回しは、しない（1 つが、漏れると、全てが、破られる）
if [ "$(grep -E '^(POSTGRES_PASSWORD|SECRET_KEY|APP_DB_PASSWORD|AUDIT_CHAIN_KEY)=.' .env | cut -d= -f2- | sort | uniq -d | wc -l)" != "0" ]; then
  log "NG: .env の、認証情報に、同じ値が、使われている（別々の、ランダムな値にする）"; exit 2
fi
# 推測されやすい・短い値（サンプルの鍵・繰り返し）は、**起動の前**に、止める。起動してから、アプリが、拒否して、落ちると、
# 反映が、失敗し、巻き戻しても、同じ .env のため、前の版も、落ちる（#032）。python3 がなければ、省く（アプリの、起動の検査が、残る）
if command -v python3 >/dev/null 2>&1 && [ -f "$ROOT/scripts/check_env_strength.py" ]; then
  python3 "$ROOT/scripts/check_env_strength.py" .env || { log "NG: .env の、認証情報が、弱い（上の、NG の行）"; exit 2; }
fi
# 封印の鍵がないと、監査ログの改ざんを、検知できない（反映は、止めない。警告のみ）
grep -q "^AUDIT_CHAIN_KEY=.\{32,\}" .env || log "WARN: AUDIT_CHAIN_KEY がない（監査ログの改ざん検知が、動かない。docs/security/監査ログの改ざん検知.md）"
[ -f deploy/certs/fullchain.pem ] && [ -f deploy/certs/privkey.pem ] || { log "NG: 証明書がない（scripts/gen_selfsigned_cert.sh）"; exit 2; }
"$ROOT/scripts/disk_check.sh" 85 || { log "NG: ディスクの空きが、少ない（掃除してから）"; exit 2; }

# ② 参照の取得 ---------------------------------------------------------------
log "前の状態: $previous。取得する参照: $REF"
git fetch --tags --quiet 2>/dev/null || true
git checkout --quiet "$REF" || { log "NG: $REF を取得できない"; exit 2; }
current="$(git rev-parse --short HEAD)"

# 取得した版には、新しい版の、反映のスクリプトが、含まれる。**新しい版の手順で、反映する**
# （古い版の手順のままだと、新しい手順（事前のバックアップなど）が、その反映には、効かない。#020）
if [ -z "${DEPLOY_REEXECED:-}" ]; then
  log "取得した版の、反映のスクリプトで、やり直す"
  DEPLOY_REEXECED=1 DEPLOY_PREVIOUS="$previous" exec "$ROOT/scripts/deploy.sh" "$REF"
fi

# ②' データベースの構造が変わる時は、反映の前に、バックアップを取る（構造の変更は、アプリだけ戻しても、戻らない）
if [ "$previous" != "unknown" ] && ! git diff --quiet "$previous" "$current" -- migrations 2>/dev/null \
   && "${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -qx db; then
  log "構造の変更を、含む。反映の前に、バックアップを取る"
  "$ROOT/scripts/backup_db.sh" backup "${BACKUP_DIR:-$ROOT/backups}" || { log "NG: バックアップに失敗。反映しない"; git checkout --quiet "$previous"; exit 2; }
fi

# ③〜⑤ 起動と確認 -------------------------------------------------------------
up_and_check() {
  "${COMPOSE[@]}" config -q || return 1
  "${COMPOSE[@]}" up --build -d || return 1
  # 設定ファイルは、マウントで渡している。内容が、変わっても、Compose は、コンテナを、作り直さない（古い設定のまま動く）。
  # 入口（edge）に、設定を、読み直させる（接続を切らずに、反映される。構文に誤りがあれば、ここで失敗する）
  "${COMPOSE[@]}" exec -T edge nginx -s reload >/dev/null 2>&1 || log "注意: edge の設定の読み直しに、失敗した（起動の途中の可能性）"
  local waited=0
  while [ "$waited" -lt "$WAIT" ]; do
    local unhealthy
    unhealthy="$("${COMPOSE[@]}" ps --format '{{.Name}} {{.Health}} {{.State}}' | grep -v ' healthy running$' | grep -v '^$' || true)"
    [ -z "$unhealthy" ] && break
    sleep 5; waited=$((waited + 5))
  done
  [ "$waited" -lt "$WAIT" ] || { log "NG: ${WAIT} 秒以内に、全サービスが healthy にならない"; "${COMPOSE[@]}" ps; return 1; }
  "$ROOT/scripts/smoke.sh"
}

if up_and_check; then
  record ok "$previous" "$current" "$REF"
  log "OK: $REF（$current）を、反映した"
  exit 0
fi

# ロールバック ---------------------------------------------------------------
record failed "$previous" "$current" "$REF"
if [ "$previous" = "$current" ] || [ "$previous" = "unknown" ]; then
  # 初回の反映（戻す先がない）。同じものを、作り直しても、同じ結果になる
  log "失敗。戻す先がない（前の状態 = 反映しようとしたもの）。原因を、調べる（${COMPOSE[*]} logs）"
  exit 1
fi
log "失敗。前の状態（$previous）に、戻す"
if [ "$previous" != "unknown" ] && git checkout --quiet "$previous" && up_and_check; then
  record rolled-back "$current" "$previous" "$REF の失敗により"
  log "戻した: $previous。$REF の失敗の原因を、調べる（${COMPOSE[*]} logs）"
  exit 1
fi
record rollback-failed "$current" "$previous" "手動の対応が必要"
log "NG: 戻すのにも、失敗した。手動で対応する"
exit 3
}

main "$@"
exit $?
