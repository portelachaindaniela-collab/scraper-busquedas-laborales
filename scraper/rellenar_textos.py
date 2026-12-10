"""Completa docs/textos.json con el texto de los avisos que VAN y todavía no lo tienen.

Los avisos cargados antes de que el Radar guardara el texto completo no lo tienen, y sin él
«Preparar postulación» no puede adaptar el CV (los portales bloquean al Apps Script de Google).
Esto los vuelve a abrir desde GitHub Actions. Corre solo al final de cada corrida diaria
(con tope) y a mano con:

    RADAR_WEB_PASSWORD=... python -m scraper.rellenar_textos
"""
from __future__ import annotations

import json
import os
import random
import re
import time

from bs4 import BeautifulSoup

from . import almacenamiento as store
from . import cifrado
from .http import crear_sesion, get
from .modelo import Aviso
from .portales.base import PortalError, limpiar_html
from .salida import registro_texto

TOPE_LINKEDIN = 40


def _aviso(link: str, portal: str, pid: str) -> Aviso:
    return Aviso(portal=portal, portal_id=pid, titulo="", empresa=None, ubicacion=None, modalidad=None,
                 salario=None, fecha_publicacion=None, url=link, descripcion=None)


def _generico(sesion, link: str) -> str | None:
    """JobPosting (JSON-LD) de la página o, si no hay, el texto del cuerpo principal."""
    r = get(sesion, link)
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text, "lxml")
    for sc in soup.select('script[type="application/ld+json"]'):
        try:
            obj = json.loads(sc.string or "{}")
        except (ValueError, TypeError):
            continue
        for nodo in (obj.get("@graph", [obj]) if isinstance(obj, dict) else []):
            if isinstance(nodo, dict) and nodo.get("@type") == "JobPosting" and nodo.get("description"):
                return limpiar_html(nodo["description"])
    for t in soup(["script", "style", "nav", "header", "footer"]):
        t.decompose()
    cuerpo = soup.select_one("main") or soup.select_one("article") or soup.body
    texto = limpiar_html(str(cuerpo)) if cuerpo else None
    return texto if texto and len(texto) > 300 else None


def completar(contrasena: str, tope: int | None = None, log: dict | None = None) -> dict:
    """Abre los avisos que van sin texto y los suma a docs/textos.json. Devuelve un resumen."""
    from .portales.bumeran import Bumeran, ZonaJobs
    from .portales.computrabajo import Computrabajo
    from .portales.linkedin import LinkedIn

    res = {"faltaban": 0, "completados": 0, "fallidos": 0}
    if not contrasena:
        res["estado"] = "sin contraseña"
        return res
    sobre = store._leer(store.DOCS / "textos.json", None)
    try:
        textos = cifrado.descifrar(sobre, contrasena) if sobre else {}
    except cifrado.ContrasenaIncorrecta:
        textos = {}
    publicos = [a for a in store._leer(store.DOCS / "avisos.json", []) if a.get("veredicto") == "VA"]
    faltan = [a["link"] for a in publicos if not textos.get(a["link"])]
    res["faltaban"] = len(faltan)
    if tope is not None:
        faltan = faltan[:tope]

    portales: dict = {}
    sesion = crear_sesion()
    li_abiertos = 0
    nuevos: dict[str, str] = {}
    for link in faltan:
        texto = None
        try:
            if m := re.search(r"(bumeran|zonajobs)\.com\.ar/.*?(\d{6,})\.html", link):
                clase = Bumeran if m.group(1) == "bumeran" else ZonaJobs
                p = portales.setdefault(m.group(1), clase())
                a = _aviso(link, m.group(1), m.group(2))
                texto = a.descripcion if p.abrir(a) else None
            elif m := re.search(r"linkedin\.com/jobs/view/(?:[^/?#]*-)?(\d{6,})", link):
                p = portales.setdefault("linkedin", LinkedIn())
                if p.bloqueado or li_abiertos >= TOPE_LINKEDIN:
                    continue
                li_abiertos += 1
                a = _aviso(link, "linkedin", m.group(1))
                texto = a.descripcion if p.abrir(a) else None
                time.sleep(random.uniform(4, 8))
            elif "computrabajo" in link:
                p = portales.setdefault("computrabajo", Computrabajo())
                texto = p._detalle(link)[0]
                time.sleep(1.2)
            else:
                texto = _generico(sesion, link)
                time.sleep(0.5)
        except PortalError:
            pass                                  # LinkedIn bloqueó: queda para la próxima
        except Exception as e:  # noqa: BLE001 - un aviso que falla no corta el resto
            print(f"[warn] {link[:80]}: {e}")
        if texto:
            a = _aviso(link, "", "")
            a.descripcion = texto
            nuevos[link] = registro_texto(a)
            res["completados"] += 1
        else:
            res["fallidos"] += 1
    if nuevos:
        store.guardar_textos(nuevos, {a["link"] for a in publicos} | set(textos), contrasena)
    if log is not None:
        log.update(res)
    return res


if __name__ == "__main__":
    print(completar(os.environ.get("RADAR_WEB_PASSWORD", "")))
