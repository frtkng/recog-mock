# syntax=docker/dockerfile:1
#
# RT-DETRv2-L recognition agreement evaluator -- AWS GPU image.
#
# Base is plain Debian/Python rather than an nvidia/cuda image: the PyPI torch
# wheel already bundles the CUDA runtime it needs, so the only host requirement
# is an NVIDIA driver plus the NVIDIA Container Toolkit (`docker run --gpus all`).
#
# Build with the helper, which supplies the git commit and the host uid/gid:
#
#   scripts/build_image.sh
#
# The image is GPU-only by default (RECOG_DEVICE=cuda, RECOG_REQUIRE_GPU=1):
# started without a usable GPU, it exits instead of silently running on CPU.
#
# Base image pinned by digest (linux/amd64 index of python:3.12-slim-bookworm as
# pulled on 2026-12-02). Debian packages below still come from the current
# bookworm archive at build time (ffmpeg 5.1.x then).
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

# FFmpeg is required to re-encode annotated output to browser-playable H.264;
# OpenCV's bundled FFmpeg can decode but not encode it. libglib2.0-0 is the one
# system library opencv-python-headless still links against.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        libglib2.0-0 \
        curl \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    # No telemetry leaves the container, from Gradio or from the Hub client.
    GRADIO_ANALYTICS_ENABLED=False \
    HF_HUB_DISABLE_TELEMETRY=1 \
    HF_HOME=/opt/hf-cache

WORKDIR /app

# constraints.txt pins every transitive dependency to the versions verified on AWS.
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt

# Bake the weights into the image at the *pinned commit SHA*, so the container
# needs no network and cannot pick up different weights later.
# MODEL_REVISION must equal app/config.py:PINNED_MODEL_REVISION
# (tests/test_deploy_config.py fails the build pipeline otherwise).
ARG PREFETCH_MODEL=true
ARG MODEL_ID=PekingU/rtdetr_v2_r50vd
ARG MODEL_REVISION=282494075698cab9faa1096ae26856890030c817
RUN echo "${MODEL_REVISION}" | grep -Eq '^[0-9a-f]{40}$' \
      || { echo "MODEL_REVISION must be a 40-hex commit SHA, got '${MODEL_REVISION}'" >&2; exit 1; } \
    && if [ "$PREFETCH_MODEL" = "true" ]; then \
      python -c "from transformers import AutoImageProcessor, RTDetrV2ForObjectDetection; \
m, r = '${MODEL_ID}', '${MODEL_REVISION}'; \
AutoImageProcessor.from_pretrained(m, revision=r); RTDetrV2ForObjectDetection.from_pretrained(m, revision=r); \
print('prefetched', m, r)"; \
    fi

# From here on: offline. The runtime uses exactly the revision baked above.
ENV RECOG_MODEL_REVISION=${MODEL_REVISION} \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

# Test runner for the in-image deployment gate (`python -m pytest`, see
# docs/deploy_ec2.md section 6), so it works without network at run time.
# Installed after the model layer so adding it does not refetch the weights.
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt -c constraints.txt

COPY app/ ./app/
COPY scripts/ ./scripts/
COPY tests/ ./tests/
COPY main.py pyproject.toml Dockerfile docker-compose.yml ./

# Non-root user. APP_UID/APP_GID default to 10001; scripts/build_image.sh passes
# the host user's ids so the bind-mounted outputs/ and samples/ are writable
# without chmod 777.
ARG APP_UID=10001
ARG APP_GID=10001
RUN groupadd --gid "${APP_GID}" appuser 2>/dev/null || true \
    && useradd --create-home --uid "${APP_UID}" --gid "${APP_GID}" appuser \
    && mkdir -p /app/outputs /app/samples /tmp/gradio \
    && chown -R "${APP_UID}:${APP_GID}" /app/outputs /app/samples /tmp/gradio /opt/hf-cache

# Application provenance. Declared last so a new commit does not invalidate the
# pip / model layers. An image without a real commit SHA is refused.
ARG GIT_COMMIT=
RUN echo "${GIT_COMMIT}" | grep -Eq '^[0-9a-f]{40}$' \
    || { echo "GIT_COMMIT build arg must be the full 40-hex commit SHA (use scripts/build_image.sh)" >&2; exit 1; }
LABEL org.opencontainers.image.title="recog-mock" \
      org.opencontainers.image.revision="${GIT_COMMIT}" \
      io.recog-mock.model-revision="${MODEL_REVISION}"
ENV RECOG_GIT_COMMIT=${GIT_COMMIT} \
    RECOG_IN_CONTAINER=1 \
    RECOG_OUTPUT_DIR=/app/outputs \
    GRADIO_TEMP_DIR=/tmp/gradio \
    # AWS deployment profile: CUDA is mandatory.
    RECOG_DEVICE=cuda \
    RECOG_REQUIRE_GPU=1

USER ${APP_UID}:${APP_GID}

EXPOSE 7860

# Start-up after an EC2 stop/start (cold disk) measured 3.5 min to listening, plus
# the ~1 min warm-up inference; failures inside the start period do not count.
HEALTHCHECK --interval=30s --timeout=5s --start-period=600s --retries=3 \
    CMD curl -fsS http://127.0.0.1:7860/ > /dev/null || exit 1

# 0.0.0.0 inside the container only; the port is published on the host's
# loopback (see docker-compose.yml) and reached over an SSH/SSM tunnel.
CMD ["python", "main.py", "--host", "0.0.0.0", "--port", "7860"]
