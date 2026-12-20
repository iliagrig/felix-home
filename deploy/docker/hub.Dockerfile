# syntax=docker/dockerfile:1
# The hub's image: docs/architecture/deployment.md#the-image
# Build from the repo's root: docker build -f deploy/docker/hub.Dockerfile .

# The hub and the plugins it runs; tests/repo checks the list against the plugins.
ARG PACKAGES="\
    --package felix-hub \
    --package felix-device-tuya \
    --package felix-embedding-fastembed \
    --package felix-langid-lingua \
    --package felix-llm-anthropic \
    --package felix-music-spotify \
    --package felix-skill-alarms \
    --package felix-skill-calculator \
    --package felix-skill-clock \
    --package felix-skill-devices \
    --package felix-skill-music \
    --package felix-skill-timers \
    --package felix-skill-weather \
    --package felix-stt-gladia \
    --package felix-tts-elevenlabs"

FROM ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af AS uv

# The dashboard's page: static files, so no Node in the image.
FROM node:26-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS web
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
COPY web/brand/package.json brand/
COPY web/dashboard/package.json dashboard/
# The dashboard and what it imports only: the site is Vercel's to build.
RUN --mount=type=cache,target=/root/.local/share/pnpm/store \
    npx --yes pnpm@12.30.1 install --frozen-lockfile --filter "@felix/dashboard..."
COPY web/ ./
# Vite writes it where the hub's package keeps it: /src/packages/hub/src/felix_hub/dashboard.
RUN npx --yes pnpm@12.30.1 --filter @felix/dashboard run build

FROM python:3.14-slim-trixie@sha256:03d49e06b761277805c529646a538515c22d7b1e2240fc62b704b0e027a2ae2e AS python
ENV VIRTUAL_ENV=/opt/felix \
    UV_PROJECT_ENVIRONMENT=/opt/felix \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PATH=/opt/felix/bin:$PATH

# Layers go from the rarest change to the most frequent: an update of our code alone
# pulls a few MB. Third-party packages first, changing only with uv.lock.
FROM python AS requirements
ARG PACKAGES
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=bind,target=/src \
    uv export --project /src --frozen --no-dev --no-emit-workspace $PACKAGES \
        --output-file /requirements.txt

FROM python AS packages
# Copied, not mounted: the copy's cache key is the file's content, the same across commits.
COPY --from=requirements /requirements.txt /tmp/requirements.txt
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv venv /opt/felix \
    && uv pip install --compile-bytecode --require-hashes --requirements /tmp/requirements.txt

# Models need our code to fetch them, but not the other way round: a stage of their own.
FROM packages AS models
ARG PACKAGES
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,target=/src,rw \
    uv sync --project /src --locked --no-dev --no-editable $PACKAGES \
    && XDG_CACHE_HOME=/models felix prepare
# Downloads land as root's alone, and the hub runs as another user. Fixed times: the same
# model gives the same layer, which an update then doesn't pull again.
RUN chmod -R a+rX /models/felix \
    && find /models/felix -exec touch --no-dereference --date=@0 {} +

FROM packages AS hub
ARG PACKAGES
# Only Felix's own cache: libraries leave logs and IDs beside it.
COPY --from=models /models/felix /var/cache/felix
# Our code last, compiled here: a read-only container can't write its bytecode.
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,target=/src,rw \
    uv sync --project /src --locked --no-dev --no-editable $PACKAGES \
    && python -m compileall -q /opt/felix/lib/python3.14/site-packages/felix_*
COPY --from=web /src/packages/hub/src/felix_hub/dashboard \
    /opt/felix/lib/python3.14/site-packages/felix_hub/dashboard

# The hub's state, the joined nodes, timers and devices: a volume mounts here and takes its owner.
RUN install --directory --owner 10001 --group 10001 --mode 700 /var/lib/felix

LABEL org.opencontainers.image.title="felix-hub" \
      org.opencontainers.image.description="Felix Home's hub: nodes connect to it and Felix answers them" \
      org.opencontainers.image.source="https://github.com/iliagrig/felix-home" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
ENV XDG_CONFIG_HOME=/config \
    XDG_CACHE_HOME=/var/cache \
    XDG_STATE_HOME=/var/lib \
    PYTHONDONTWRITEBYTECODE=1 \
    ORT_DISABLE_TELEMETRY=1
USER 10001:10001
# Python stops cleanly on SIGINT and closes the nodes' connections; on SIGTERM it just dies.
STOPSIGNAL SIGINT
ENTRYPOINT ["felix"]
CMD ["hub"]
