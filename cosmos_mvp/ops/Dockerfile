# syntax=docker/dockerfile:1
#
# recog-mock MVP2 app: Gradio UI + evaluation for Cosmos 3 Nano Reasoner (NIM).
# CPU only -- the model runs in the separate NIM container and is reached over HTTP
# (COSMOS_NIM_URL), so this image runs as well on a CPU host pointing at a GPU host.
#
# Built by cosmos_mvp/ops/ec2/setup.sh through cosmos_mvp/ops/compose.yml (context:
# repository root). Same digest-pinned base image as MVP1.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    GRADIO_ANALYTICS_ENABLED=False

WORKDIR /app
COPY cosmos_mvp/requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt

# MVP1's pure-Python metrics are reused unchanged (IoU, centre offset).
COPY app/__init__.py app/metrics.py ./app/
COPY cosmos_mvp/ ./cosmos_mvp/
COPY pyproject.toml ./

ARG APP_UID=10001
ARG APP_GID=10001
RUN groupadd --gid "${APP_GID}" appuser 2>/dev/null || true \
    && useradd --create-home --uid "${APP_UID}" --gid "${APP_GID}" appuser \
    && mkdir -p /app/outputs /tmp/gradio \
    && chown -R "${APP_UID}:${APP_GID}" /app/outputs /tmp/gradio

ARG GIT_COMMIT=
RUN echo "${GIT_COMMIT}" | grep -Eq '^[0-9a-f]{40}$' \
    || { echo "GIT_COMMIT build arg must be the full 40-hex commit SHA" >&2; exit 1; }
LABEL org.opencontainers.image.title="recog-mock-mvp2" \
      org.opencontainers.image.revision="${GIT_COMMIT}"
ENV RECOG_GIT_COMMIT=${GIT_COMMIT} \
    COSMOS_OUTPUT_DIR=/app/outputs \
    GRADIO_TEMP_DIR=/tmp/gradio

USER ${APP_UID}:${APP_GID}
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7860/', timeout=4)" || exit 1
# 0.0.0.0 inside the container only; compose publishes it on the host's loopback.
CMD ["python", "-m", "cosmos_mvp.main", "--host", "0.0.0.0", "--port", "7860"]
