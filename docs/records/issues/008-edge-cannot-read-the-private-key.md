## #008 確認環境で、edge（nginx）が、秘密鍵を読めず、起動を繰り返した

- **発生日**: 2026-12-05
- **フェーズ**: インフラ構築（v0.9）。確認環境への、最初の反映
- **症状**: `deploy.sh` が、「180 秒以内に、全サービスが healthy にならない」で、失敗。**edge だけが、`Restarting` を繰り返す**。ログ: `cannot load certificate key "/run/secrets/tls_privkey": Permission denied`
- **根本原因**: **Compose（Swarm でない）の `secrets` は、ホストのファイルを、そのまま、マウントする**（権限は、ホストのまま）。**鍵は、ホストで、600（所有者だけ）**。**コンテナ内の nginx は、権限のない、別のユーザー**（uid 101）で、**読めなかった**。**「secrets で渡せば、コンテナが、読める権限になる」という、思い込み**（Swarm の動作と、混同）
- **対処**: **鍵のファイルを、644 に。ホスト側の、フォルダ（`deploy/certs`）を、700 にして、他の利用者を、入れない**（コンテナからは、マウント経由で、読める）。`scripts/gen_selfsigned_cert.sh` と、決定 0036 に反映
- **確認**: **確認環境（Ubuntu・Docker 29）で、edge が、healthy になり、`smoke.sh` が正常**
- **教訓**: **コンテナの、ファイルの権限は、ホストと、コンテナの、両側で、考える。** **設定の検査（`compose config`・`nginx -t`）では、見つからず、実際に、起動して、はじめて、見つかった。** **確認環境が、本番と同じ構成であることの、価値**
- **ファイル**: `scripts/gen_selfsigned_cert.sh`、`docker-compose.production.yml`
