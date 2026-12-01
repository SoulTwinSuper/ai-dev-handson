#!/usr/bin/env bash
# 確認環境用の、自己署名の証明書を作る（deploy/certs/）。**本番は、正式な証明書に、差し替える。**
# 自己署名は、ブラウザが、警告を出す（通信の暗号化の確認が目的）。秘密鍵は、git に入れない（deploy/certs/.gitignore）。
# 使い方: scripts/gen_selfsigned_cert.sh [共通名（既定: localhost）] [出力先（既定: deploy/certs）]
set -euo pipefail

CN="${1:-localhost}"
DIR="${2:-$(cd "$(dirname "$0")/.." && pwd)/deploy/certs}"
mkdir -p "$DIR"

if [ -f "$DIR/fullchain.pem" ] && [ -f "$DIR/privkey.pem" ]; then
  echo "証明書は、既にある: $DIR（作り直す時は、先に、消す）"
  exit 0
fi

openssl req -x509 -newkey rsa:2048 -nodes -days 90 \
  -subj "/CN=${CN}" -addext "subjectAltName=DNS:${CN},IP:127.0.0.1" \
  -keyout "$DIR/privkey.pem" -out "$DIR/fullchain.pem" 2>/dev/null
# Compose（Swarm でない）の secrets は、ホストのファイルを、そのまま、マウントする。コンテナ内の、権限のない
# 実行ユーザー（nginx）が、読めるよう、鍵のファイルは、644。**ホスト側は、フォルダを 700 にして、他の利用者を、入れない**
chmod 700 "$DIR"
chmod 644 "$DIR/fullchain.pem" "$DIR/privkey.pem"
echo "作成した: $DIR/fullchain.pem、$DIR/privkey.pem（有効 90 日。期限の確認: scripts/smoke.sh）"
