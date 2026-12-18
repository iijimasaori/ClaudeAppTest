FROM python:3.12-slim

# .pyc ファイルを作らない／ログをすぐに表示する
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 先にライブラリだけ入れておくと、コードを変えたときのビルドが速くなる
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# 安全のため、管理者（root）ではない専用ユーザーで動かす
RUN useradd --create-home appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"

# 起動時に DB のテーブルを準備し、業務マップを取り込んでから、アプリを起動する
# （業務マップは何度取り込んでも同じ結果になる。JSON に問題があれば起動を止めて知らせる）
CMD ["sh", "-c", "flask --app wsgi init-db && flask --app wsgi seed && exec gunicorn --bind 0.0.0.0:8000 --workers 2 wsgi:app"]
