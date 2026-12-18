"""Endpoint de health check.

Usado pelo HEALTHCHECK do Docker, pelo Target Group do ALB e pelo smoke test do CI.
Não expõe detalhes internos (stack trace, host do banco) em caso de falha.
"""

import logging

from django.conf import settings
from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)


def _database_ok() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        # Loga o tipo do erro, mas não a mensagem completa (pode conter dados de conexão).
        logger.exception("health_check_database_failed")
        return False
    return True


@require_GET
def health(request):
    db_ok = _database_ok()
    payload = {
        "status": "ok" if db_ok else "degraded",
        "version": settings.APP_VERSION,
        "checks": {"database": "ok" if db_ok else "error"},
    }
    return JsonResponse(payload, status=200 if db_ok else 503)
