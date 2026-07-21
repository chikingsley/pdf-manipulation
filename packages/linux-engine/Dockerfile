# syntax=docker/dockerfile:1.7

FROM ghcr.io/astral-sh/uv:python3.12-trixie-slim@sha256:36cdfbf910c8b0f651355c013e7ece9678f4ecbf030a9fd9e6779de421189805

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        ca-certificates \
        curl \
        fontconfig \
        fonts-liberation \
        fonts-noto-core \
        poppler-utils \
        qpdf \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml uv.lock README.md LICENSE THIRD_PARTY_NOTICES.md ./
COPY LICENSES ./LICENSES
COPY packages ./packages

RUN uv sync --locked --package pdf-linux-engine --no-dev --no-editable \
    && uv run --locked --no-sync --package pdf-linux-engine pdf-linux-engine cache-models --language eng --language fas \
    && useradd --create-home --uid 10001 workbench \
    && mkdir --parents /data \
    && chown --recursive workbench:workbench /app /data

USER workbench

VOLUME ["/data"]
EXPOSE 8766

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD curl --fail --silent http://127.0.0.1:8766/health >/dev/null || exit 1

ENTRYPOINT ["uv", "run", "--locked", "--no-sync", "--package", "pdf-linux-engine", "pdf-linux-engine"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8766", "--state-dir", "/data"]
