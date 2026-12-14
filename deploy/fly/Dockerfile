# 実験の公開用（Fly.io）．データベースはボリューム（/data）に置き，起動し直しても消えない．
# デモ用の公開環境（リポジトリの直下の Dockerfile）とは別に置く．
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.11.28 /uv /bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY study/pyproject.toml study/README.md study/
COPY study/src study/src
RUN uv sync --frozen --no-dev --package review-study

ENV PATH="/app/.venv/bin:$PATH" \
    PORT=8080
EXPOSE 8080

# 起動前の検査（ボリュームのマウント，合言葉）に通らなければ，study serve は起動しない．
CMD ["sh", "-c", "exec study serve --host 0.0.0.0 --port \"$PORT\""]
