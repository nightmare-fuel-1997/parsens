# syntax=docker/dockerfile:1
# =============================================================================
# Parsense v1.0 backend — ONE image, FOUR runtime commands:
#   daphne config.asgi:application
#   celery -A config worker
#   celery -A config beat
#   python -m parsense.subscriber
# =============================================================================

FROM python:3.12-slim AS builder
WORKDIR /build
ARG PIP_INDEX_URL=""
RUN if [ -n "$PIP_INDEX_URL" ]; then \
      printf '[global]\nindex-url = %s\ntimeout = 60\nretries = 5\n' "$PIP_INDEX_URL" > /etc/pip.conf; \
      echo "pip index override:"; cat /etc/pip.conf; \
    fi
COPY requirements/ requirements/
RUN pip wheel --no-cache-dir --wheel-dir /wheels-base  -r requirements/base.txt && \
    pip wheel --no-cache-dir --wheel-dir /wheels-test  -r requirements/test.txt

# -----------------------------------------------------------------------------
FROM python:3.12-slim AS test
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home appuser && install -d -o appuser -g appuser /app
WORKDIR /app
COPY --from=builder /wheels-test /wheels-test
RUN pip install --no-cache-dir /wheels-test/* && rm -rf /wheels-test
COPY --chown=appuser:appuser . .
USER appuser

# -----------------------------------------------------------------------------
FROM python:3.12-slim AS runtime
LABEL org.opencontainers.image.source="https://github.com/parsense/backend"
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home appuser
WORKDIR /app
COPY --from=builder /wheels-base /wheels-base
RUN pip install --no-cache-dir /wheels-base/* && rm -rf /wheels-base
COPY . .
RUN mkdir -p /app/media /app/static && chown appuser:appuser /app/media /app/static
USER appuser
RUN python manage.py collectstatic --noinput --clear -v1
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import socket; s=socket.create_connection(('127.0.0.1',8000),4); s.sendall(b'GET /api/v1/health/ HTTP/1.0\r\nHost: localhost\r\n\r\n'); r=s.recv(64); assert r.startswith((b'HTTP/1.0 200', b'HTTP/1.1 200'))" || exit 1
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "config.asgi:application"]
