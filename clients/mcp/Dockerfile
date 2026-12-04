FROM ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d AS uv
FROM python:3.13.18-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS build

COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/fitness-log-mcp \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy
WORKDIR /src
COPY pyproject.toml uv.lock README.md LICENSE verify_runtime.py ./
COPY src/fitness_log_mcp/ ./src/fitness_log_mcp/
ARG SOURCE_DATE_EPOCH
RUN uv sync --locked --no-dev --no-install-project --no-build --no-cache --python /usr/local/bin/python3 \
    && uv sync --locked --no-dev --no-editable --no-cache --python /usr/local/bin/python3 \
    && /opt/fitness-log-mcp/bin/python -B verify_runtime.py

FROM python:3.13.18-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ENV PATH="/opt/fitness-log-mcp/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
COPY --from=build /opt/fitness-log-mcp /opt/fitness-log-mcp
COPY LICENSE uv.lock /usr/share/licenses/fitness-log-mcp/
COPY notices/ /usr/share/licenses/fitness-log-mcp/
USER 10001:10001
CMD ["fitness-log-mcp-http", "--compose-network"]
