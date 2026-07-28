FROM ghcr.io/astral-sh/uv:0.11.2 AS uv

FROM python:3.12-alpine

LABEL org.opencontainers.image.title="kgu-openapi"

WORKDIR /app

COPY --from=uv /uv /uvx /bin/
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

CMD ["uv", "run", "litestar", "--app", "kgu_openapi.app:app", "run", "--host", "0.0.0.0", "--port", "8000"]
