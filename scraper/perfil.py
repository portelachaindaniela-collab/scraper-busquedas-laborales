"""Carga del perfil personal.

Orden de búsqueda:
  1. Variable de entorno PERFIL_YML (en GitHub viene del secret del mismo nombre).
  2. config/perfil.yml (copia local, ignorada por git).
  3. config/perfil.ejemplo.yml (sólo para probar; en GitHub Actions se rechaza).
"""
from __future__ import annotations

import os

import yaml

from .config import CONFIG_DIR


class PerfilFaltante(Exception):
    pass


def cargar() -> tuple[dict, str]:
    """Devuelve (perfil, origen)."""
    texto = os.environ.get("PERFIL_YML", "").strip()
    if texto:
        return yaml.safe_load(texto) or {}, "secret PERFIL_YML"

    local = CONFIG_DIR / "perfil.yml"
    if local.exists():
        return yaml.safe_load(local.read_text(encoding="utf-8")) or {}, "config/perfil.yml"

    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise PerfilFaltante(
            "Falta el secret PERFIL_YML. Sin él se evaluaría con el perfil de ejemplo. "
            "Cargalo en Settings → Secrets and variables → Actions."
        )
    ejemplo = CONFIG_DIR / "perfil.ejemplo.yml"
    return yaml.safe_load(ejemplo.read_text(encoding="utf-8")) or {}, "config/perfil.ejemplo.yml (EJEMPLO)"
