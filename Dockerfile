# syntax=docker/dockerfile:1
#
# RT-DETRv2-L recognition agreement evaluator.
#
# Base is plain Debian/Python rather than an nvidia/cuda image: the PyPI torch
# wheel already bundles the CUDA runtime it needs, so the only host requirement
# is an NVIDIA driver plus the NVIDIA Container Toolkit (`docker run --gpus all`).
# Stacking a CUDA base image on top would ship the toolkit twice.
#
#   docker build -t recog-mock .
#   docker run --gpus all -p 7860:7860 recog-mock
#
FROM python:3.12-slim-bookworm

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

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Bake the weights into the image so the container starts without network access
# and the first request never waits on a download. Build with
# `--build-arg PREFETCH_MODEL=false` to skip it and mount a warm cache instead.
ARG PREFETCH_MODEL=true
ARG MODEL_ID=PekingU/rtdetr_v2_r50vd
RUN if [ "$PREFETCH_MODEL" = "true" ]; then \
      python -c "from transformers import AutoImageProcessor, RTDetrV2ForObjectDetection; \
m='${MODEL_ID}'; AutoImageProcessor.from_pretrained(m); RTDetrV2ForObjectDetection.from_pretrained(m); \
print('prefetched', m)"; \
    fi

COPY app/ ./app/
COPY scripts/ ./scripts/
COPY tests/ ./tests/
COPY main.py pyproject.toml ./

# Run as a non-root user; give it the model cache and the output directory.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/outputs /app/samples \
    && chown -R appuser:appuser /app /opt/hf-cache
USER appuser

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD curl -fsS http://127.0.0.1:7860/ > /dev/null || exit 1

# 0.0.0.0 inside the container only; publish it behind SSH or a reverse proxy,
# never straight onto a public interface.
CMD ["python", "main.py", "--host", "0.0.0.0", "--port", "7860", "--device", "auto"]
