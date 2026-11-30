"""Bumeran y ZonaJobs (Argentina). Son la misma plataforma (Navent/Jobint).

No hay API pública documentada, pero el front de ambos sitios usa un endpoint
JSON interno estable: POST /api/avisos/searchV2 con el header x-site-id
(BMAR = Bumeran, ZJAR = ZonaJobs).

El listado trae un "detalle" en texto plano, sin estructura. Para evaluar,
cada aviso se ABRE con GET /api/candidates/fichaAvisoNormalizada/<id>
(método `abrir`), que trae la descripción en HTML (con sus secciones de
responsabilidades y requisitos) y los requisitos cargados en el formulario
del portal: edad, experiencia, estudios, idiomas, conocimientos y sueldo.
"""
from __future__ import annotations

import datetime as dt
import uuid

from ..http import crear_sesion, get, post
from ..modelo import Aviso, normalizar_texto, slugify
from ..relevancia import es_relevante, palabras_clave
from .base import PortalError, limpiar_html

PAGE_SIZE = 100
MAX_PAGINAS = 5

_MODALIDAD = {
    "remoto": "remoto",
    "presencial": "presencial",
    "hibrido": "hibrido",
    "híbrido": "hibrido",
}


class Bumeran:
    nombre = "bumeran"
    host = "https://www.bumeran.com.ar"
    site_id = "BMAR"

    def __init__(self) -> None:
        self.api = self.host + "/api/avisos/searchV2"
        self.ficha = self.host + "/api/candidates/fichaAvisoNormalizada/{pid}"
        self.url_aviso = self.host + "/empleos/{slug}-{pid}.html"  # el slug es cosmético; resuelve por id
        self.s = crear_sesion()
        self.s.headers.update(
            {
                "x-site-id": self.site_id,
                "x-pre-session-token": str(uuid.uuid4()),
                "Content-Type": "application/json",
                "Origin": self.host,
                "Referer": self.host + "/empleos.html",
            }
        )

        self._cache: dict[str, list[tuple[dict, dt.datetime | None]]] = {}

    def buscar(self, termino: str, desde: dt.datetime) -> list[Aviso]:
        # La búsqueda de Bumeran es literal: "analista de marketing digital" no
        # trae "Marketing Digital y Optimización". Por eso además del término
        # completo se busca sólo con sus palabras clave (sin "analista",
        # "manager", etc.) y se exige que el título las mencione todas.
        resultados = list(self._consultar(termino, desde))
        amplia = " ".join(palabras_clave(termino))
        if amplia and amplia != normalizar_texto(termino):
            resultados += [
                (c, f)
                for c, f in self._consultar(amplia, desde)
                if es_relevante(c.get("titulo") or "", termino, todas=True)
            ]

        avisos: list[Aviso] = []
        ids: set[str] = set()
        for c, fecha in resultados:
            pid = str(c.get("id"))
            if pid not in ids:
                ids.add(pid)
                avisos.append(self._a_aviso(c, fecha))
        return avisos

    def abrir(self, aviso: Aviso) -> bool:
        """Reemplaza la descripción del listado por la del aviso completo. True si se pudo."""
        r = get(self.s, self.ficha.format(pid=aviso.portal_id))
        if r.status_code == 404:
            # Bumeran y ZonaJobs comparten avisos: la ficha puede estar sólo en el otro sitio.
            otro = "https://www.bumeran.com.ar" if self.site_id != "BMAR" else "https://www.zonajobs.com.ar"
            r = get(self.s, otro + "/api/candidates/fichaAvisoNormalizada/" + aviso.portal_id)
        if r.status_code != 200:
            return False
        a = (r.json() or {}).get("aviso") or {}
        html = a.get("descripcion")
        if not html:
            return False
        partes = [limpiar_html(html) or ""]
        req = a.get("requisitos") or {}
        extra = _requisitos_formulario(req)
        if extra:
            partes.append("Requisitos del formulario del aviso:\n" + "\n".join(extra))
        aviso.descripcion = "\n".join(p for p in partes if p)
        aviso.salario = aviso.salario or _salario(req.get("salario") or req.get("detalleSalario"))
        mod = ((a.get("modalidadTrabajo") or {}).get("idSemantico") or "").lower()
        aviso.modalidad = _MODALIDAD.get(mod, aviso.modalidad)
        return True

    def _consultar(self, query: str, desde: dt.datetime) -> list[tuple[dict, dt.datetime | None]]:
        """Avisos de la ventana para una consulta. Se cachea: varias palabras clave se repiten entre términos."""
        if query in self._cache:
            return self._cache[query]

        encontrados: list[tuple[dict, dt.datetime | None]] = []
        for page in range(MAX_PAGINAS):
            url = f"{self.api}?pageSize={PAGE_SIZE}&page={page}&sort=RECIENTES"
            r = post(self.s, url, json={"filtros": [], "query": query, "internacional": False})
            if r.status_code != 200:
                raise PortalError(f"HTTP {r.status_code} (página {page})")
            content = (r.json() or {}).get("content") or []

            # RECIENTES no viene estrictamente ordenado por fecha de publicación
            # (los avisos editados suben), así que no se corta en el primer aviso
            # viejo: se revisa la página entera y se para si ninguno entra.
            en_ventana = 0
            for c in content:
                fecha = _fecha(c)
                if fecha and fecha < desde:
                    continue
                encontrados.append((c, fecha))
                en_ventana += 1

            if not en_ventana or len(content) < PAGE_SIZE:
                break

        self._cache[query] = encontrados
        return encontrados

    def _a_aviso(self, c: dict, fecha: dt.datetime | None) -> Aviso:
        pid = str(c.get("id"))
        titulo = (c.get("titulo") or "").strip()
        empresa = None if c.get("confidencial") else (c.get("empresa") or None)
        modalidad = _MODALIDAD.get((c.get("modalidadTrabajo") or "").strip().lower())
        return Aviso(
            portal=self.nombre,
            portal_id=pid,
            titulo=titulo,
            empresa=empresa,
            ubicacion=c.get("localizacion") or None,
            modalidad=modalidad,
            salario=None,  # el listado no expone el monto
            fecha_publicacion=fecha.isoformat() if fecha else None,
            url=self.url_aviso.format(slug=slugify(f"{titulo} {empresa or ''}"), pid=pid),
            descripcion=limpiar_html(c.get("detalle")),
        )


def _excl(d: dict) -> str:
    return " (excluyente)" if isinstance(d, dict) and d.get("excluyente") else " (no excluyente)"


def _nombre(x) -> str:
    if isinstance(x, dict):
        return str(x.get("nombre") or x.get("descripcion") or "")
    return str(x or "")


def _requisitos_formulario(req: dict) -> list[str]:
    """Pasa a texto los requisitos estructurados, para que el evaluador los lea como el resto."""
    lineas: list[str] = []
    edad = req.get("edad")
    if isinstance(edad, dict):
        nums = [v for k, v in edad.items() if isinstance(v, int) and ("min" in k.lower() or "max" in k.lower())]
        if len(nums) == 2:
            lineas.append(f"Edad: {min(nums)} a {max(nums)} años" + _excl(edad))
    exp = req.get("experiencia")
    if isinstance(exp, dict) and isinstance(exp.get("minimo"), int) and exp["minimo"] >= 12:
        lineas.append(f"{exp['minimo'] // 12} años de experiencia" + _excl(exp))
    edu = req.get("educacion")
    if isinstance(edu, dict) and edu.get("tipoEstudio"):
        tipo = _nombre(edu.get("tipoEstudio"))
        estado = _nombre(edu.get("estadoEstudio"))
        area = _nombre(edu.get("areaEstudio") or edu.get("area"))
        lineas.append(f"Estudios: {tipo} {estado}{' en ' + area if area else ''}".strip() + _excl(edu))
    for idi in req.get("idiomas") or []:
        if isinstance(idi, dict):
            lineas.append(f"Idioma: {_nombre(idi.get('idioma'))} nivel {_nombre(idi.get('nivel'))}" + _excl(idi))
    for con in req.get("conocimientos") or []:
        if isinstance(con, dict):
            nombre = _nombre(con.get("conocimiento") or con) or _nombre(con.get("nombre"))
            if nombre:
                lineas.append(f"Conocimiento de {nombre}" + _excl(con))
    return lineas


def _salario(s) -> str | None:
    if not isinstance(s, dict) or s.get("solicitarCandidato"):
        return None
    lo, hi = s.get("salarioMinimo"), s.get("salarioMaximo")
    if not (lo or hi) or max(lo or 0, hi or 0) < 50_000:   # "$1–$2": valores de relleno
        return None
    f = lambda n: f"${n:,.0f}".replace(",", ".")  # noqa: E731
    monto = f"{f(lo)}–{f(hi)}" if lo and hi and lo != hi else f(lo or hi)
    tipo = (s.get("tipo") or "").lower()
    frec = _nombre(s.get("frecuenciaPago")).lower()
    return " ".join(x for x in (monto, tipo, frec) if x)


def _fecha(c: dict) -> dt.datetime | None:
    for campo, fmt in (
        ("fechaHoraPublicacion", "%d-%m-%Y %H:%M:%S"),
        ("fechaPublicacion", "%d-%m-%Y"),
    ):
        valor = (c.get(campo) or "").strip()
        if not valor:
            continue
        try:
            return dt.datetime.strptime(valor, fmt)
        except ValueError:
            continue
    return None


class ZonaJobs(Bumeran):
    nombre = "zonajobs"
    host = "https://www.zonajobs.com.ar"
    site_id = "ZJAR"
