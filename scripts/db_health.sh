#!/usr/bin/env bash
# データベースの、健康診断（運用・保守編 第 4 章。要件 NFR-OPS-004。決定 0055）。
# 接続数・長い問い合わせ・取引を開いたまま放置された接続・ロック待ち・不要な行（VACUUM）・キャッシュの命中率・大きさを、
# 閾値と、比べる。読み取りだけ（何も、変更しない）。
#
# 使い方: scripts/db_health.sh            （Compose の db コンテナに、接続）
#         DB_HEALTH_URL=postgresql://… scripts/db_health.sh   （直接、接続。開発・CI）
# 終了コード: 0＝正常／1＝注意（warn）／2＝重大（critical）
set -uo pipefail
cd "$(dirname "$0")/.."

COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.production.yml)
if [ -n "${DB_HEALTH_URL:-}" ]; then
  q() { psql "$DB_HEALTH_URL" -X -tA -F '|' -c "$1"; }
else
  q() { "${COMPOSE[@]}" exec -T db psql -U "${POSTGRES_USER:-helpdesk}" -d "${POSTGRES_DB:-helpdesk}" -X -tA -F '|' -c "$1"; }
fi

worst=0
note() { echo "  $1  $2"; }
ok()   { note "OK  " "$1"; }
warn() { note "WARN" "$1"; [ "$worst" -lt 1 ] && worst=1; }
crit() { note "CRIT" "$1"; worst=2; }

# 閾値（環境変数で、変える）
CONN_WARN="${DBH_CONN_WARN_PCT:-70}"; CONN_CRIT="${DBH_CONN_CRIT_PCT:-90}"
LONG_WARN="${DBH_LONG_QUERY_WARN_SEC:-30}"; LONG_CRIT="${DBH_LONG_QUERY_CRIT_SEC:-300}"
IDLE_TX_WARN="${DBH_IDLE_TX_WARN_SEC:-60}"
DEAD_WARN_PCT="${DBH_DEAD_TUPLE_WARN_PCT:-20}"; DEAD_MIN_ROWS="${DBH_DEAD_TUPLE_MIN_ROWS:-1000}"
HIT_WARN="${DBH_CACHE_HIT_WARN_PCT:-95}"; HIT_MIN_BLOCKS="${DBH_CACHE_MIN_BLOCKS:-10000}"
SIZE_WARN_GB="${DBH_SIZE_WARN_GB:-20}"

echo "データベースの健康診断"
version="$(q 'SHOW server_version' 2>/dev/null)" || { echo "  CRIT  接続できない"; exit 2; }
echo "  PostgreSQL $version"

# ① 接続数
read -r used max <<<"$(q "SELECT count(*), current_setting('max_connections')::int FROM pg_stat_activity WHERE backend_type = 'client backend'" | tr '|' ' ')"
pct=$(( used * 100 / max ))
if [ "$pct" -ge "$CONN_CRIT" ]; then crit "接続 $used/$max（${pct}%）"; elif [ "$pct" -ge "$CONN_WARN" ]; then warn "接続 $used/$max（${pct}%）"; else ok "接続 $used/$max（${pct}%）"; fi

# ② 長く実行されている問い合わせ（実行中のものだけ。自分自身は、除く）
longest="$(q "SELECT COALESCE(max(EXTRACT(EPOCH FROM now() - query_start))::int, 0) FROM pg_stat_activity WHERE state = 'active' AND pid <> pg_backend_pid() AND backend_type = 'client backend'")"
if [ "$longest" -ge "$LONG_CRIT" ]; then crit "最も長い問い合わせ ${longest} 秒"; elif [ "$longest" -ge "$LONG_WARN" ]; then warn "最も長い問い合わせ ${longest} 秒"; else ok "最も長い問い合わせ ${longest} 秒"; fi

# ③ 取引を開いたまま、放置された接続（ロックを、持ち続け、VACUUM も、妨げる）
idle="$(q "SELECT count(*) FROM pg_stat_activity WHERE state = 'idle in transaction' AND now() - state_change > make_interval(secs => $IDLE_TX_WARN)")"
if [ "$idle" -gt 0 ]; then warn "取引を開いたまま ${IDLE_TX_WARN} 秒以上の接続 ${idle} 件"; else ok "取引を開いたまま放置された接続: なし"; fi

# ④ ロック待ち
waiting="$(q "SELECT count(*) FROM pg_locks WHERE NOT granted")"
if [ "$waiting" -gt 0 ]; then warn "ロック待ち ${waiting} 件"; else ok "ロック待ち: なし"; fi

# ⑤ 不要な行（更新・削除で、残った行。autovacuum が、追いついているか）
bloated="$(q "SELECT string_agg(relname || ' ' || round(100.0 * n_dead_tup / GREATEST(n_live_tup + n_dead_tup, 1))::int || '%', '、') FROM pg_stat_user_tables WHERE n_dead_tup >= $DEAD_MIN_ROWS AND 100.0 * n_dead_tup / GREATEST(n_live_tup + n_dead_tup, 1) >= $DEAD_WARN_PCT")"
if [ -n "$bloated" ]; then warn "不要な行が多い表: $bloated（autovacuum の、遅れ。VACUUM を、検討）"; else ok "不要な行が多い表: なし"; fi

# ⑥ キャッシュの命中率（ある程度、読まれてから、評価）
hit="$(q "SELECT CASE WHEN blks_hit + blks_read < $HIT_MIN_BLOCKS THEN -1 ELSE round(100.0 * blks_hit / (blks_hit + blks_read))::int END FROM pg_stat_database WHERE datname = current_database()")"
if [ "$hit" = "-1" ]; then ok "キャッシュの命中率: 読み取りが少なく、評価しない"; elif [ "$hit" -lt "$HIT_WARN" ]; then warn "キャッシュの命中率 ${hit}%（メモリ・索引の、見直し）"; else ok "キャッシュの命中率 ${hit}%"; fi

# ⑦ 大きさ
size_mb="$(q "SELECT (pg_database_size(current_database()) / 1024 / 1024)::int")"
if [ "$size_mb" -ge $(( SIZE_WARN_GB * 1024 )) ]; then warn "データベースの大きさ ${size_mb} MB（容量の計画を、見直す）"; else ok "データベースの大きさ ${size_mb} MB"; fi

# ⑧ 使われていない索引（情報。消す前に、期間を、確認する。DB 編 第 3 章）
unused="$(q "SELECT count(*) FROM pg_stat_user_indexes s JOIN pg_index i ON i.indexrelid = s.indexrelid WHERE s.idx_scan = 0 AND NOT i.indisunique AND NOT i.indisprimary AND pg_relation_size(s.indexrelid) > 1048576")"
ok "使われていない大きな索引（1 MB 超・統計のリセット以降）: ${unused} 件"

[ "$worst" = "0" ] && echo "結果: 正常" || { [ "$worst" = "1" ] && echo "結果: 注意あり" || echo "結果: 重大"; }
exit "$worst"
