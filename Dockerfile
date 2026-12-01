FROM python:3.12-slim

# root で動かさない（セキュリティ編で扱う）
RUN useradd --create-home --uid 10001 appuser
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# データベースの構造の変更（マイグレーション。決定 0038）
COPY alembic.ini ./
COPY migrations ./migrations
# 添付ファイルの置き場所。権限のない実行ユーザーが、書き込めるように、先に、所有者を変える
# （名前つきの volume は、最初に作られる時、この、フォルダの権限を、引き継ぐ）
RUN mkdir -p /data/attachments && chown appuser:appuser /data/attachments
# コピーしたファイルは、元の権限を、引き継ぐ。サーバーの umask が厳しいと、実行ユーザーが、読めなくなる（#019）
RUN chmod -R a+rX /srv/app /srv/migrations /srv/alembic.ini
ENV ATTACHMENT_DIR=/data/attachments
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
