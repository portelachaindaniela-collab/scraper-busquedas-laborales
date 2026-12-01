"""Validación de la ubicación de los portales argentinos.

Algunas empresas cargan mal la ubicación (p. ej. un aviso de Computrabajo en
"Afganistán"). En los portales argentinos, si la ubicación no nombra ninguna
provincia argentina (ni el país), no se le cree: queda como "Sin dato" y se avisa.
"""
from __future__ import annotations

import re

from .modelo import Aviso, normalizar_texto

PORTALES_AR = {"bumeran", "zonajobs", "computrabajo", "linkedin"}
DUDOSA = "Sin dato (el aviso dice «{}»)"

_ARGENTINA = re.compile(
    r"\b(argentina|buenos\s+aires|capital\s+federal|caba|c\.a\.b\.a|gba|amba|ciudad\s+autonoma|"
    r"cordoba|santa\s+fe|mendoza|tucuman|salta|jujuy|neuquen|rio\s+negro|chubut|santa\s+cruz|"
    r"tierra\s+del\s+fuego|la\s+pampa|san\s+luis|san\s+juan|catamarca|la\s+rioja|santiago\s+del\s+estero|"
    r"corrientes|chaco|formosa|misiones|entre\s+rios|remoto|remote|home\s+office|teletrabajo)\b"
)


def validar(aviso: Aviso) -> Aviso:
    """Si la ubicación de un portal argentino no es reconocible como Argentina, la marca como dudosa."""
    u = (aviso.ubicacion or "").strip()
    if aviso.portal in PORTALES_AR and u and not u.startswith("Sin dato") and not _ARGENTINA.search(normalizar_texto(u)):
        aviso.ubicacion = DUDOSA.format(u)
    return aviso


def es_dudosa(ubicacion: str | None) -> bool:
    return bool(ubicacion) and ubicacion.startswith("Sin dato (el aviso dice")
