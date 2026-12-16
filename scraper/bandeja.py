"""Bandeja intermedia: lo que deja cada rutina de portal para la rutina final.

  data/bandeja/<persona>/<AAAA-MM-DD>_<portal>.json   un archivo por portal, persona y día
  data/vistos/<persona>.json                          ofertas ya mandadas (empresa+puesto), 90 días
  data/pendientes/<persona>_linkedin.json             avisos de LinkedIn listados y todavía sin abrir
  data/resumenes/<persona>/<AAAA-MM-DD>.txt           el resumen de cada día

La rutina final (consolidar) lee TODOS los archivos que haya en la bandeja, no sólo
los de hoy: si un portal terminó después de que ella corrió, su archivo queda y
entra en el resumen del día siguiente. Lo procesado se borra de la bandeja.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re

from .modelo import normalizar_texto

RAIZ = pathlib.Path(__file__).resolve().parent.parent
DATA = RAIZ / "data"
BANDEJA = DATA / "bandeja"
VISTOS = DATA / "vistos"
PENDIENTES = DATA / "pendientes"
RESUMENES = DATA / "resumenes"

RETENCION_VISTOS_DIAS = 90
RETENCION_PENDIENTES_DIAS = 7


_SOCIEDAD = re.compile(r"[\s,]+(s\.?\s?a\.?\s?s?\.?|s\.?\s?r\.?\s?l\.?|s\.?\s?a\.?\s?u\.?|sociedad anonima)$")


def clave(empresa: str | None, puesto: str | None) -> str:
    """Empresa + puesto normalizados (minúsculas, sin tildes, sin espacios dobles; a la empresa
    además se le saca "S.A." / "SRL" del final: "MMEDD" y "MMEDD SRL" son la misma).
    Es lo que identifica una oferta: los portales republican el mismo aviso con otro link."""
    emp = _SOCIEDAD.sub("", normalizar_texto(empresa or "")).strip()
    return f"{emp}|{normalizar_texto(puesto or '')}"


_NAVENT = re.compile(r"(?:bumeran|zonajobs)\.com\.ar/.*?(\d{6,})\.html")


def id_link(url: str | None) -> str:
    """Identificador del link: Bumeran y ZonaJobs publican el mismo aviso (mismo número) con
    distinto link; para ellos cuenta el número. Para el resto, el link sin parámetros."""
    u = (url or "").strip()
    if m := _NAVENT.search(u):
        return "navent:" + m.group(1)
    return u.split("#")[0].split("?")[0].rstrip("/")


def _leer(p: pathlib.Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _escribir(p: pathlib.Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


# ── bandeja ──
def archivo(persona: str, portal: str, fecha: dt.date) -> pathlib.Path:
    return BANDEJA / persona / f"{fecha.isoformat()}_{portal}.json"


def dejar(persona: str, portal: str, fecha: dt.date, contenido: dict) -> pathlib.Path:
    p = archivo(persona, portal, fecha)
    _escribir(p, contenido)
    return p


def pendientes_de_bandeja(persona: str) -> list[tuple[pathlib.Path, dict]]:
    out = []
    for p in sorted((BANDEJA / persona).glob("*.json")):
        d = _leer(p, None)
        if isinstance(d, dict):
            out.append((p, d))
    return out


# ── ofertas ya mandadas ──
def cargar_vistos(persona: str) -> dict:
    return _leer(VISTOS / f"{persona}.json", {})


def guardar_vistos(persona: str, vistos: dict) -> None:
    corte = (dt.datetime.now() - dt.timedelta(days=RETENCION_VISTOS_DIAS)).isoformat()
    _escribir(VISTOS / f"{persona}.json", {k: v for k, v in vistos.items() if v.get("fecha", "") >= corte})


# ── LinkedIn sin abrir ──
def cargar_pendientes(persona: str, portal: str) -> list[dict]:
    corte = (dt.datetime.now() - dt.timedelta(days=RETENCION_PENDIENTES_DIAS)).isoformat()
    return [p for p in _leer(PENDIENTES / f"{persona}_{portal}.json", []) if p.get("capturado", "") >= corte]


def guardar_pendientes(persona: str, portal: str, avisos: list[dict]) -> None:
    _escribir(PENDIENTES / f"{persona}_{portal}.json", avisos)


# ── resúmenes ──
def guardar_resumen(persona: str, fecha: dt.date, texto: str) -> pathlib.Path:
    p = RESUMENES / persona / f"{fecha.isoformat()}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(texto, encoding="utf-8")
    return p
