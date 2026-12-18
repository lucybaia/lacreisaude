"""Configurações do projeto.

Toda configuração sensível ou dependente de ambiente vem de variáveis de ambiente
(12-factor). Nenhum segredo fica no código. Em produção, essas variáveis são
injetadas pelo ECS a partir do AWS Secrets Manager (ver infra/ e README).
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# --------------------------------------------------------------------------------------
# Núcleo
# --------------------------------------------------------------------------------------
# Seguro por padrão: DEBUG só liga se for pedido explicitamente.
DEBUG = env_bool("DJANGO_DEBUG", default=False)

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY não definida. Configure via variável de ambiente / Secrets Manager."
        )
    # Só em desenvolvimento: chave efêmera, regenerada a cada start (nunca versionada).
    SECRET_KEY = get_random_secret_key()

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1")

APP_VERSION = os.environ.get("APP_VERSION", "dev")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "corsheaders",
    "health",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # CorsMiddleware deve vir o mais alto possível, antes de CommonMiddleware.
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "core.urls"
WSGI_APPLICATION = "core.wsgi.application"

# SQLite apenas para o desafio. O caminho é configurável porque o container roda como
# usuário não-root com sistema de arquivos somente leitura (só /tmp é gravável).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("SQLITE_PATH", str(BASE_DIR / "db.sqlite3")),
    }
}

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --------------------------------------------------------------------------------------
# CORS: lista explícita de origens. Nunca CORS_ALLOW_ALL_ORIGINS em produção.
# --------------------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS = env_bool("CORS_ALLOW_CREDENTIALS", default=False)
CORS_ALLOW_METHODS = ["GET", "OPTIONS"]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# --------------------------------------------------------------------------------------
# HTTPS / cabeçalhos de segurança
# --------------------------------------------------------------------------------------
# O TLS termina no ALB (certificado ACM). O ALB repassa X-Forwarded-Proto=https.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", default=not DEBUG)
# O health check do ALB fala HTTP direto com o container; não pode receber 301.
SECURE_REDIRECT_EXEMPT = [r"^health/?$"]
SECURE_HSTS_SECONDS = int(
    os.environ.get("DJANGO_SECURE_HSTS_SECONDS", "0" if DEBUG else "31536000")
)
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = False
# Preload é um compromisso difícil de desfazer (lista dos navegadores) e vale para o
# domínio inteiro: decisão consciente de não habilitar nesta API.
SILENCED_SYSTEM_CHECKS = ["security.W021"]
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
X_FRAME_OPTIONS = "DENY"

# --------------------------------------------------------------------------------------
# Logging: tudo para stdout/stderr (coletado pelo Docker / CloudWatch Logs).
# Formato chave=valor, fácil de filtrar no CloudWatch Logs Insights.
# Não logamos corpo de requisição nem headers: dados de saúde são sensíveis (LGPD).
# --------------------------------------------------------------------------------------
LOG_LEVEL = os.environ.get("DJANGO_LOG_LEVEL", "INFO").upper()

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "keyvalue": {
            "format": 'ts=%(asctime)s level=%(levelname)s logger=%(name)s msg="%(message)s"',
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "stream": "ext://sys.stdout",
            "formatter": "keyvalue",
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
        # django.request loga 4xx/5xx com stack trace (para o stdout do container).
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
