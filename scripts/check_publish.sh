#!/usr/bin/env bash
# 公開前の機密検査（全履歴を含む。このスクリプト自身は、検索の対象から除く）。該当があれば、内容を確認し、無効化・除去してから公開する。
# 使い方: bash scripts/check_publish.sh
# 自分で決めた語（個人のメールの一部、社名など）は、EXTRA に、| でつなげて指定する。
#   例: EXTRA='会社名|個人名' bash scripts/check_publish.sh
set -u
revs=$(git rev-list --all)
EXTRA="${EXTRA:-__none__}"
status=0

echo "== 1. IP アドレス（127.0.0.1 と 0.0.0.0 は、確認の上、許容）"
git grep -nIE '[0-9]{1,3}(\.[0-9]{1,3}){3}' $revs -- . ':!scripts/check_publish.sh' | grep -vE '127\.0\.0\.1|0\.0\.0\.0' && status=1

echo "== 2. 鍵・トークンの典型"
git grep -nIE 'ghp_|(^|[^A-Za-z0-9])sk-[A-Za-z0-9]{8,}|AKIA|BEGIN (RSA|OPENSSH|PRIVATE)' $revs -- . ':!scripts/check_publish.sh' && status=1

echo "== 3. 個人のパス・指定した語"
git grep -nIE "C:\\Users\\|${EXTRA}" $revs -- . ':!scripts/check_publish.sh' && status=1

echo "== 4. コミットの作者情報（全て匿名か、目で確認）"
git log --all --format='%an <%ae>' | sort -u

echo "== 5. 追跡されている .env"
git ls-files | grep -E '(^|/)\.env($|\.)' | grep -v '\.env\.example' && status=1

if [ "$status" -eq 0 ]; then
  echo "結果: 該当なし（作者情報は、上の 4 を確認）"
else
  echo "結果: 該当あり。内容を確認し、無効化・除去してから公開する"
fi
exit 0
