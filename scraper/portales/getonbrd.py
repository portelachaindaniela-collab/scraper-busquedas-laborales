"""Get on Board (getonbrd.com) — avisos de Latinoamérica, muchos remotos.

Tiene una API pública sin login: GET /api/v0/search/jobs?query=...
Cada resultado trae el aviso completo separado en partes:
  functions   -> responsabilidades
  description -> requisitos ("lo que buscamos")
  desirable   -> deseables
No trae fecha de búsqueda por rango, así que se filtra por published_at.
"""
from __future__ import annotations

import datetime as dt
import time

from ..http import crear_sesion, get
from ..modelo import Aviso
from ..relevancia import es_relevante
from .base import PortalError, limpiar_html

API = "https://www.getonbrd.com/api/v0/search/jobs"
PER_PAGE = 100
MAX_PAGINAS = 3

_MODALIDAD = {
    "fully_remote": "remoto",
    "remote_local": "remoto",
    "temporarily_remote": "remoto",
    "hybrid": "hibrido",
    "no_remote": "presencial",
}


class GetOnBoard:
    nombre = "getonbrd"

    def __init__(self) -> None:
        self.s = crear_sesion()

    def buscar(self, termino: str, desde: dt.datetime) -> list[Aviso]:
        avisos: list[Aviso] = []
        for page in range(1, MAX_PAGINAS + 1):
            r = get(self.s, API, params={
                "query": termino, "per_page": PER_PAGE, "page": page, "expand": '["company"]',
            })
            if r.status_code != 200:
                raise PortalError(f"HTTP {r.status_code}")
            j = r.json() or {}
            for item in j.get("data") or []:
                av = _a_aviso(item)
                if not av:
                    continue
                if av.fecha_publicacion and dt.datetime.fromisoformat(av.fecha_publicacion) < desde:
                    continue
                # La búsqueda es de texto libre: se exige que el término aparezca en el aviso.
                if not es_relevante(f"{av.titulo} {av.descripcion or ''}", termino):
                    continue
                avisos.append(av)
            if page >= int((j.get("meta") or {}).get("total_pages") or 1):
                break
            time.sleep(1.0)
        return avisos


def _a_aviso(item: dict) -> Aviso | None:
    at = item.get("attributes") or {}
    url = (item.get("links") or {}).get("public_url")
    if not url or not at.get("title"):
        return None

    resp = limpiar_html(at.get("functions"))
    req = limpiar_html(at.get("description"))
    deseable = limpiar_html(at.get("desirable"))
    if deseable:
        req = (req + "\n" if req else "") + "Deseable:\n" + deseable
    extra = limpiar_html(at.get("projects"))
    descripcion = "\n".join(x for x in (
        "Responsabilidades:\n" + resp if resp else None,
        "Requisitos:\n" + req if req else None,
        extra,
    ) if x) or None

    empresa = (((at.get("company") or {}).get("data") or {}).get("attributes") or {}).get("name")
    paises = [p for p in (at.get("countries") or []) if p]
    modalidad = _MODALIDAD.get(at.get("remote_modality") or "")
    if modalidad is None and at.get("remote"):
        modalidad = "remoto"

    fecha = None
    if at.get("published_at"):
        try:
            fecha = dt.datetime.fromtimestamp(int(at["published_at"]))
        except (ValueError, TypeError, OSError):
            pass

    lo, hi = at.get("min_salary"), at.get("max_salary")
    salario = None
    if lo or hi:
        salario = f"USD {lo or '?'}–{hi or '?'} / mes" if lo != hi else f"USD {lo} / mes"

    return Aviso(
        portal="getonbrd",
        portal_id=str(item.get("id")),
        titulo=at["title"].strip(),
        empresa=empresa,
        ubicacion=", ".join(paises) or None,
        modalidad=modalidad,
        salario=salario,
        fecha_publicacion=fecha.replace(microsecond=0).isoformat() if fecha else None,
        url=url,
        descripcion=descripcion,
        responsabilidades=resp,
        requisitos=req,
    )
