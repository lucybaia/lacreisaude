# syntax=docker/dockerfile:1.7
# ======================================================================================
# Estágio 1 (builder): instala dependências num virtualenv isolado.
# Ferramentas de build ficam só aqui e não vão para a imagem final.
# ======================================================================================
FROM python:3.13-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt .
# Depois de instalar, remove o pip do venv: ele não é usado em runtime e embute cópias
# próprias de urllib3/msgpack que o Trivy acusava com CVEs.
RUN pip install --upgrade pip \
    && pip install -r requirements.txt \
    && pip uninstall -y pip

# ======================================================================================
# Estágio 2 (runtime): imagem enxuta, só com o venv e o código da aplicação.
# ======================================================================================
FROM python:3.13-slim AS runtime

ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="lacrei-devops-challenge" \
      org.opencontainers.image.description="API Django com /health" \
      org.opencontainers.image.version="${APP_VERSION}"

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION} \
    SQLITE_PATH=/tmp/db.sqlite3 \
    PORT=8000

# Usuário sem privilégios, UID fixo (facilita políticas de segurança no orquestrador).
# Também remove pip/setuptools da imagem base e os wheels do ensurepip: ninguém instala
# pacotes no container em runtime, e menos pacotes = menos CVEs e menor superfície.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && (python -m pip uninstall -y pip setuptools wheel || true) \
    && rm -rf /usr/local/lib/python3.13/ensurepip /usr/local/bin/pip*

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
# Código pertence ao root e é só leitura para o usuário "app":
# um processo comprometido não consegue alterar o próprio código.
COPY app/ .

USER 10001:10001

EXPOSE 8000

# python:slim não tem curl; usamos a stdlib para o health check.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=4).status == 200 else 1)"]

# Gunicorn em forma exec (PID 1 recebe SIGTERM -> graceful shutdown no deploy).
# Logs de acesso e erro vão para stdout/stderr.
CMD ["sh", "-c", "exec gunicorn core.wsgi:application --bind 0.0.0.0:${PORT} --workers ${GUNICORN_WORKERS:-2} --timeout 30 --access-logfile - --error-logfile - --forwarded-allow-ips='*'"]
