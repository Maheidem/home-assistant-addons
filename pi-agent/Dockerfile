ARG BUILD_FROM=ghcr.io/home-assistant/amd64-base-debian:bookworm

FROM node:22.22.2-bookworm-slim AS node-runtime
FROM ghcr.io/astral-sh/uv:0.7.12 AS uv-bin
FROM ${BUILD_FROM}

ENV LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TERM=xterm-256color \
    NPM_CONFIG_UPDATE_NOTIFIER=false

# Image-owned Node 22 runtime (for Pi and @jmfederico/pi-web) and uv/uvx.
COPY --from=node-runtime /usr/local/ /usr/local/lib/pi-web-node/
RUN ln -sf /usr/local/lib/pi-web-node/bin/node /usr/local/bin/node \
    && ln -sf /usr/local/lib/pi-web-node/bin/npm /usr/local/bin/npm \
    && ln -sf /usr/local/lib/pi-web-node/bin/npx /usr/local/bin/npx
COPY --from=uv-bin /uv /uvx /usr/local/bin/

RUN DEBIAN_FRONTEND=noninteractive apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        bash curl git jq python3 python3-yaml nginx openssh-client \
        vim nano ca-certificates openssl ripgrep fd-find procps \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/bin/fdfind /usr/local/bin/fd

# Architecture name expected by Home Assistant CLI releases.
ARG TARGETARCH
RUN A="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "${A}" in \
        arm64|aarch64) HA_ARCH="aarch64" ;; \
        amd64|x86_64) HA_ARCH="amd64" ;; \
        *) echo "Unsupported architecture: ${A}" && exit 1 ;; \
    esac && echo "${HA_ARCH}" > /etc/ha-arch

# Pi, PI WEB, and bundled extensions. All npm lifecycle scripts are skipped during global install;
# only node-pty (optional native PTY addon for the integrated terminal) is compiled explicitly
# against the bundled Node headers, then the temporary C++ toolchain is purged from the layer.
# Extensions are installed into a seed dir and copied to the persistent agent dir on first start
# (see render_config.py).
ARG PI_VERSION=1.10.0
ARG PI_WEB_VERSION=1.202612.4
ENV PI_SEED_DIR=/opt/pi-seed
RUN DEBIAN_FRONTEND=noninteractive apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends make g++ \
    && npm install -g --omit=dev --no-audit --no-fund --ignore-scripts \
        "@earendil-works/pi-coding-agent@${PI_VERSION}" \
        "@jmfederico/pi-web@${PI_WEB_VERSION}" \
    && (cd "$(npm root -g)/@jmfederico/pi-web" \
        && npm_config_nodedir=/usr/local/lib/pi-web-node npm rebuild node-pty) \
    && ln -sf /usr/local/lib/pi-web-node/bin/pi /usr/local/bin/pi \
    && ln -sf /usr/local/lib/pi-web-node/bin/pi-web /usr/local/bin/pi-web \
    && ln -sf /usr/local/lib/pi-web-node/bin/pi-web-server /usr/local/bin/pi-web-server \
    && ln -sf /usr/local/lib/pi-web-node/bin/pi-web-sessiond /usr/local/bin/pi-web-sessiond \
    && DEBIAN_FRONTEND=noninteractive apt-get purge -y --auto-remove make g++ \
    && rm -rf /var/lib/apt/lists/* /root/.npm /root/.cache/node-gyp \
    && pi-web-sessiond --check-runtime \
    && mkdir -p "${PI_SEED_DIR}" \
    && PI_CODING_AGENT_DIR="${PI_SEED_DIR}" pi install npm:pi-permission-system@0.8.0 \
    && pi --version

# Home Assistant MCP server (small fallback set). hass-mcp 0.6.x needs Python >= 3.13: uv installs its own.
ENV UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_INSTALL_DIR=/opt/uv-python
# The base image adds wheels.home-assistant.io as an extra index; it has older mcp/typer, so use PyPI only.
# hass-mcp 0.6.3 ships a stray `test` console script (pytest entrypoint) that shadows /usr/bin/test.
RUN UV_EXTRA_INDEX_URL= uv tool install --python 3.13 hass-mcp==0.6.3 \
    && rm -f /usr/local/bin/test

# Home Assistant CLI
ARG HA_CLI_VERSION=5.2.0
RUN curl -fsSL --retry 5 --retry-delay 2 --retry-all-errors \
        "https://github.com/home-assistant/cli/releases/download/${HA_CLI_VERSION}/ha_$(cat /etc/ha-arch)" \
        -o /usr/local/bin/ha && chmod +x /usr/local/bin/ha

COPY rootfs/root/.bashrc /root/.bashrc
RUN echo 'source ~/.bashrc' > /root/.profile && mkdir -p /etc/pi-web
COPY rootfs/defaults /opt/defaults
COPY rootfs/etc/nginx/pi-agent.conf /etc/nginx/pi-agent.conf
COPY rootfs/usr/local/lib/pi-agent/ /usr/local/lib/pi-agent/
COPY run.sh /usr/local/bin/run.sh
COPY rootfs/usr/local/bin/ /usr/local/bin/
RUN chmod +x /usr/local/bin/run.sh /usr/local/bin/ha-safe-write /usr/local/bin/hass-mcp-run /usr/local/bin/ha-reload /usr/local/bin/ha-restore

WORKDIR /homeassistant

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl -sf http://127.0.0.1:7681/api/pi-web/runtime >/dev/null || exit 1

ENTRYPOINT []
CMD ["/usr/local/bin/run.sh"]

LABEL org.opencontainers.image.title="Home Assistant App: Pi Agent" \
      org.opencontainers.image.description="Pi coding agent with native Web UI and HA integration" \
      org.opencontainers.image.source="https://github.com/Maheidem/home-assistant-addons" \
      org.opencontainers.image.licenses="MIT"
