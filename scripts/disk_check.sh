#!/usr/bin/env bash
# ディスクの空きの確認（Soul-Twin の問題 #119: CI のイメージで、ディスクが満杯になり、停止した）。
# 使い方: scripts/disk_check.sh [警告にする使用率（%）。既定 80]   使用率が、超えていたら、終了コード 1
set -uo pipefail

LIMIT="${1:-80}"
usage="$(df -P / | awk 'NR==2 {gsub("%","",$5); print $5}')"
echo "ディスクの使用率: ${usage}%（警告: ${LIMIT}% 以上）"
if command -v docker >/dev/null 2>&1; then
  docker system df 2>/dev/null | sed 's/^/  /' || true
fi
if [ "$usage" -ge "$LIMIT" ]; then
  echo "警告: 使用率が、${LIMIT}% 以上。掃除の例: docker image prune -f（使っていないイメージ）、docker builder prune -f（ビルドキャッシュ）"
  exit 1
fi
