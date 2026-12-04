FROM node:24.11.1-bookworm-slim@sha256:48abc13a19400ca3985071e287bd405a1d99306770eb81d61202fb6b65cf0b57 AS client_packages
WORKDIR /opt/named-clients
RUN npm install --ignore-scripts --no-audit --no-fund --save-exact @openai/codex@0.171.0 @anthropic-ai/claude-code@2.1.332 \
    && ln -s "../@anthropic-ai/claude-code-linux-$(node -p 'process.arch')/claude" node_modules/.bin/claude-native \
    && node_modules/.bin/codex --version \
    && node_modules/.bin/claude-native --version

FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM python:3.13.18-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
COPY --from=client_packages /usr/local/bin/node /usr/local/bin/node
COPY --from=client_packages /opt/named-clients/node_modules /opt/named-clients/node_modules
COPY --from=uv /uv /usr/local/bin/uv
ENV PATH="/opt/named-clients/node_modules/.bin:${PATH}" PYTHONDONTWRITEBYTECODE=1
WORKDIR /verify
COPY clients/mcp/pyproject.toml clients/mcp/uv.lock clients/mcp/README.md clients/mcp/LICENSE clients/mcp/
COPY clients/mcp/src/ clients/mcp/src/
RUN uv --directory clients/mcp sync --locked --no-dev --python /usr/local/bin/python3
COPY app/*.py app/
COPY app/data/catalog.json app/data/exercise-relations.json app/data/muscle-analytics.json app/data/
COPY tests/agent/named_clients.py tests/agent/named_muscle_progress.py tests/agent/
CMD ["clients/mcp/.venv/bin/python", "tests/agent/named_clients.py"]
