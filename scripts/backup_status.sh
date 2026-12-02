#!/usr/bin/env bash
# バックアップの、状態の確認（運用・保守編 第 5 章。要件 NFR-OPS-005。決定 0056）。
# **バックアップの、タイマーが、黙って、止まる**（失敗の通知も、出ない）ことを、見つける: 最新の、バックアップの、年齢・チェックサム・大きさ。
# 使い方: scripts/backup_status.sh [バックアップのフォルダ]    環境変数: BACKUP_MAX_AGE_HOURS（既定 26）、BACKUP_MIN_BYTES（既定 1000）
# 終了コード: 0＝正常／1＝古い・壊れている・空／2＝バックアップが、ない
set -uo pipefail
dir="${1:-${BACKUP_DIR:-$(cd "$(dirname "$0")/.." && pwd)/backups}}"
max_age_h="${BACKUP_MAX_AGE_HOURS:-26}"   # 日次 ＋ 実行時間の余裕
min_bytes="${BACKUP_MIN_BYTES:-1000}"

latest="$(ls -t "$dir"/helpdesk-*.dump "$dir"/helpdesk-*.dump.enc 2>/dev/null | head -1)"
if [ -z "$latest" ]; then echo "NG: バックアップが、ない（$dir）"; exit 2; fi

now="$(date +%s)"; mtime="$(stat -c %Y "$latest" 2>/dev/null || stat -f %m "$latest")"
age_h=$(( (now - mtime) / 3600 ))
size="$(stat -c %s "$latest" 2>/dev/null || stat -f %z "$latest")"
echo "最新: $(basename "$latest")（${age_h} 時間前・${size} バイト）"

status=0
if [ "$age_h" -ge "$max_age_h" ]; then echo "NG: 古い（${age_h} 時間。上限 ${max_age_h} 時間）。タイマー・実行を、確認する"; status=1; fi
if [ "$size" -lt "$min_bytes" ]; then echo "NG: 小さすぎる（${size} バイト）。空のバックアップの、可能性"; status=1; fi
if [ -f "$latest.sha256" ]; then
  expected="$(cut -d' ' -f1 "$latest.sha256" | tr -d '\*')"
  # 標準入力から、読む（ファイル名を、引数に、すると、Windows 形式のパスで、先頭に、バックスラッシュが、付く）
  if command -v sha256sum >/dev/null 2>&1; then actual="$(sha256sum < "$latest" | cut -d' ' -f1)"; else actual="$(shasum -a 256 < "$latest" | cut -d' ' -f1)"; fi
  if [ "$expected" != "$actual" ]; then echo "NG: チェックサムが、一致しない（破損）"; status=1; else echo "チェックサム: 一致"; fi
else
  echo "NG: チェックサムの、ファイルが、ない"; status=1
fi
[ "$status" = "0" ] && echo "結果: 正常"
exit "$status"
