"""Garante que a aplicação falha de forma segura sem SECRET_KEY."""

import os
import subprocess
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "app"


def _import_settings(env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - comando fixo, sem entrada externa
        [sys.executable, "-c", "import core.settings"],
        cwd=APP_DIR,
        # Herda o ambiente (o Python no Windows precisa de SYSTEMROOT etc.),
        # mas remove qualquer variável DJANGO_* para isolar o teste.
        env={**{k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_missing_secret_key_in_production_fails():
    result = _import_settings({"DJANGO_DEBUG": "False"})
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


def test_debug_mode_allows_ephemeral_key():
    result = _import_settings({"DJANGO_DEBUG": "True"})
    assert result.returncode == 0, result.stderr
