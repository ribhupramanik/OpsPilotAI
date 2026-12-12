FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base

RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade \
        openssl \
        libssl3t64 \
        libc6 \
        libc-bin \
    && rm -rf /var/lib/apt/lists/*

FROM base AS builder

WORKDIR /build

RUN python -m venv /opt/venv

ENV PATH="/opt/venv/bin:${PATH}"

COPY requirements.txt .

RUN python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip check

FROM base AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    OPSPILOT_ENVIRONMENT=production \
    OPSPILOT_DEBUG=false \
    OPSPILOT_LOG_LEVEL=INFO

WORKDIR /opt/opspilot/backend

RUN groupadd --gid 10001 opspilot \
    && useradd --uid 10001 \
        --gid 10001 \
        --create-home \
        --shell /usr/sbin/nologin \
        opspilot

COPY --from=builder /opt/venv /opt/venv

COPY app ./app

COPY alembic.ini ./alembic.ini
COPY migrations ./migrations

RUN mkdir -p /var/log/opspilot \
    && chown 10001:10001 /var/log/opspilot \
    && chmod 0750 /var/log/opspilot

USER opspilot

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --start-interval=2s --retries=3 \
    CMD ["python", "-c", "import http.client, json; conn = http.client.HTTPConnection('127.0.0.1', 8000, timeout=3); conn.request('GET', '/health'); response = conn.getresponse(); raise SystemExit(0 if response.status == 200 and json.load(response).get('status') == 'healthy' else 1)"]

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]