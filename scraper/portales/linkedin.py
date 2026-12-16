"""LinkedIn — best-effort.

No hay API pública. Se usa el endpoint "guest" que alimenta el listado sin login
(jobs-guest/.../seeMoreJobPostings/search) con el filtro de fecha f_TPR.

Es frágil: LinkedIn limita fuerte por IP y las de GitHub Actions están muy
usadas. Ante 429 / 999 se marca `bloqueado`, se lanza PortalError y el
orquestador corta LinkedIn por esa corrida (los demás portales siguen).

El listado viene SIN descripción. Para evaluar, cada aviso se abre con el
endpoint guest .../jobs/api/jobPosting/<id> (método `abrir`), con pausas y un
tope por corrida que maneja el orquestador. Lo que no se llega a abrir queda
en data/pendientes.json para la corrida siguiente.
"""
from __future__ import annotations

import datetime as dt
import re

from bs4 import BeautifulSoup

from ..http import RespuestaBloqueada, crear_sesion, get
from ..modelo import Aviso
from .base import PortalError, limpiar_html

API = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETALLE = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}"
UBICACION = "Argentina"
MAX_PAGINAS = 4
PAGE_SIZE = 25
_RE_ID = re.compile(r"-(\d+)(?:\?|$)")


class LinkedIn:
    nombre = "linkedin"

    def __init__(self) -> None:
        self.s = crear_sesion()
        self.s.headers["Referer"] = "https://www.linkedin.com/jobs"
        self.bloqueado = False

    def _get(self, url: str, **kw):
        try:
            r = get(self.s, url, **kw)
        except RespuestaBloqueada as e:
            if "429" in str(e) or "999" in str(e):
                self.bloqueado = True
                raise PortalError(f"LinkedIn bloqueó ({e})") from e
            raise
        if r.status_code in (429, 999):
            self.bloqueado = True
            raise PortalError(f"LinkedIn bloqueó (HTTP {r.status_code})")
        return r

    def abrir(self, aviso: Aviso) -> bool:
        """Completa la descripción del aviso abriéndolo. True si se pudo leer.

        Lanza PortalError si LinkedIn bloquea (y deja self.bloqueado = True)."""
        r = self._get(DETALLE.format(id=aviso.portal_id))
        if r.status_code in (404, 410):
            aviso.vigente = False
        if r.status_code != 200:
            return False
        soup = BeautifulSoup(r.text, "lxml")
        cuerpo = soup.select_one(".show-more-less-html__markup") or soup.select_one(".description__text")
        if not cuerpo:
            return False
        aviso.descripcion = limpiar_html(cuerpo.decode_contents())
        from ..vigencia import parece_cerrado
        aviso.vigente = not parece_cerrado(r.text)
        if aviso.modalidad is None:
            txt = (soup.get_text(" ", strip=True) or "").lower()
            if "en remoto" in txt or "(remote)" in (aviso.ubicacion or "").lower() or "remoto" in (aviso.ubicacion or "").lower():
                aviso.modalidad = "remoto"
            elif "híbrido" in txt or "hybrid" in txt:
                aviso.modalidad = "hibrido"
        return bool(aviso.descripcion)

    def buscar(self, termino: str, desde: dt.datetime) -> list[Aviso]:
        segundos = max(3600, int((dt.datetime.now() - desde).total_seconds()))
        avisos: list[Aviso] = []

        for page in range(MAX_PAGINAS):
            params = {
                "keywords": termino,
                "location": UBICACION,
                "f_TPR": f"r{segundos}",
                "start": page * PAGE_SIZE,
            }
            r = self._get(API, params=params)
            if r.status_code != 200:
                break

            tarjetas = BeautifulSoup(r.text, "lxml").select("li")
            if not tarjetas:
                break
            for li in tarjetas:
                aviso = _parse(li)
                if aviso:
                    avisos.append(aviso)
            if len(tarjetas) < PAGE_SIZE:
                break
        return avisos


def _parse(li) -> Aviso | None:
    a = li.select_one("a.base-card__full-link") or li.select_one('a[href*="/jobs/view/"]')
    if not a or not a.get("href"):
        return None
    url = a["href"].split("?")[0]
    m = _RE_ID.search(a["href"])

    titulo = li.select_one("h3")
    empresa = li.select_one("h4 a") or li.select_one(".base-search-card__subtitle")
    lugar = li.select_one(".job-search-card__location")
    time_el = li.select_one("time")
    fecha = None
    if time_el and time_el.get("datetime"):
        try:
            fecha = dt.datetime.fromisoformat(time_el["datetime"][:10])
        except ValueError:
            pass

    return Aviso(
        portal="linkedin",
        portal_id=m.group(1) if m else url.rsplit("/", 1)[-1],
        titulo=titulo.get_text(" ", strip=True) if titulo else "(sin título)",
        empresa=empresa.get_text(" ", strip=True) if empresa else None,
        ubicacion=lugar.get_text(" ", strip=True) if lugar else None,
        modalidad=None,
        salario=None,
        fecha_publicacion=fecha.isoformat() if fecha else None,
        url=url,
        descripcion=None,
    )
