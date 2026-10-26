# デモ用の公開環境（Render）．起動のたびにデモ一式を作り直し，データは保存しない．
# 質問候補は規則による文例で作るので，言語モデルのサーバは要らない．
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.28 /uv /bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY study/pyproject.toml study/README.md study/
COPY study/src study/src
RUN uv sync --frozen --no-dev --package review-study

ENV PATH="/app/.venv/bin:$PATH" \
    STUDY_DB=/tmp/study.db \
    PORT=8000
EXPOSE 8000

CMD ["sh", "-c", "study demo > /dev/null && exec study serve --host 0.0.0.0 --port \"$PORT\""]
