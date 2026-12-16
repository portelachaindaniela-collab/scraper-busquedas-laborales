"""Perfiles de búsqueda por persona: config/personas/<persona>.yml.

Cada perfil dice qué buscar (roles, palabras clave), en qué orden ordenar (zonas),
y qué descartar (modalidad, piso de sueldo, sábados, frases). Las rutinas de cada
portal y la rutina final leen sólo de acá. plantilla.yml nunca se usa.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Optional

import yaml

from .config import CONFIG_DIR
from .modelo import Aviso, normalizar_texto

DIR = CONFIG_DIR / "personas"
SIN_SUELDO = "no indica remuneración"
OTRA_ZONA = "Otra zona"
SIN_ZONA = "Sin dato"

NUEVA, VISTA, DESCARTADA = "nueva", "vista", "descartada"


def _frases(lista) -> list[re.Pattern]:
    """Frase entera, sin tildes, sin distinguir mayúsculas: "venta" no matchea "ventas"."""
    out = []
    for f in lista or []:
        f = normalizar_texto(str(f))
        if f:
            out.append(re.compile(r"(?<![a-z0-9])" + re.escape(f).replace("\\ ", r"\s+") + r"(?![a-z0-9])"))
    return out


@dataclasses.dataclass
class Zona:
    nombre: str
    remoto: bool
    patrones: list[re.Pattern]


@dataclasses.dataclass
class Persona:
    id: str
    activo: bool
    pestana: str
    radar_legado: bool
    roles: list[str]
    palabras_clave: list[str]
    zonas: list[Zona]
    descartar_fuera_de_zonas: bool
    modalidad: list[str]
    piso_sueldo_neto: Optional[int]
    acepta_sabados: Optional[bool]
    descartar_si_dice: list[str]
    _descartes: list[re.Pattern] = dataclasses.field(default_factory=list, repr=False)

    # ── búsqueda ──
    def titulo_relevante(self, titulo: str) -> bool:
        if not self.palabras_clave:
            return True
        t = normalizar_texto(titulo)
        return any(p in t for p in self.palabras_clave)

    # ── zonas ──
    def zona(self, aviso: Aviso) -> tuple[str, int]:
        """(nombre de la zona, prioridad: 0 = la mejor)."""
        lugar = normalizar_texto(aviso.ubicacion or "")
        remoto = (aviso.modalidad or "") == "remoto"
        for i, z in enumerate(self.zonas):
            if z.remoto and remoto:
                return z.nombre, i
            if not z.remoto and lugar and any(p.search(lugar) for p in z.patrones):
                return z.nombre, i
        if not lugar and not remoto:
            return SIN_ZONA, len(self.zonas) + 1
        return OTRA_ZONA, len(self.zonas)

    # ── filtros ──
    def motivo_descarte(self, aviso: Aviso, zona: str, sabados: bool, neto_max: Optional[float]) -> Optional[str]:
        """Por qué se descarta (o None si entra)."""
        texto = normalizar_texto(" ".join(x for x in (aviso.titulo, aviso.descripcion,
                                                         aviso.responsabilidades, aviso.requisitos) if x))
        for frase, rx in zip(self.descartar_si_dice, self._descartes):
            if rx.search(texto):
                return f"dice «{frase}»"
        if self.modalidad and aviso.modalidad and aviso.modalidad not in self.modalidad:
            return f"modalidad {aviso.modalidad}"
        if self.descartar_fuera_de_zonas and zona == OTRA_ZONA:
            return f"fuera de zona ({aviso.ubicacion})"
        if self.acepta_sabados is False and sabados:
            return "pide sábados"
        if self.piso_sueldo_neto and neto_max is not None and neto_max < self.piso_sueldo_neto:
            return "sueldo debajo del piso"
        return None


def cargar(nombre: str) -> Persona:
    datos = yaml.safe_load((DIR / f"{nombre}.yml").read_text(encoding="utf-8")) or {}
    return desde_dict(nombre, datos)


def desde_dict(nombre: str, d: dict) -> Persona:
    zonas = []
    for z in d.get("zonas") or []:
        pats = [re.compile(r"(?<![a-z0-9])" + re.escape(normalizar_texto(str(p))).replace("\\ ", r"\s+") + r"(?![a-z0-9])")
                for p in (z.get("patron") or []) if str(p).strip()]
        zonas.append(Zona(str(z.get("nombre") or "Zona"), bool(z.get("remoto")), pats))
    piso = d.get("piso_sueldo_neto")
    descartes = [str(x) for x in (d.get("descartar_si_dice") or []) if str(x).strip()]
    return Persona(
        id=nombre,
        activo=bool(d.get("activo")),
        pestana=str(d.get("pestana") or f"Ofertas {nombre}"),
        radar_legado=bool(d.get("radar_legado")),
        roles=[str(r) for r in (d.get("roles") or []) if str(r).strip()],
        palabras_clave=[normalizar_texto(str(p)) for p in (d.get("palabras_clave") or []) if str(p).strip()],
        zonas=zonas,
        descartar_fuera_de_zonas=bool(d.get("descartar_fuera_de_zonas")),
        modalidad=[normalizar_texto(str(m)) for m in (d.get("modalidad") or [])],
        piso_sueldo_neto=int(piso) if piso not in (None, "") else None,
        acepta_sabados=d.get("acepta_sabados") if isinstance(d.get("acepta_sabados"), bool) else None,
        descartar_si_dice=descartes,
        _descartes=_frases(descartes),
    )


def activas() -> list[Persona]:
    """Personas con activo: true (plantilla.yml nunca cuenta)."""
    out = []
    for p in sorted(DIR.glob("*.yml")):
        if p.stem == "plantilla":
            continue
        persona = cargar(p.stem)
        if persona.activo and persona.roles:
            out.append(persona)
    return out


# ─────────────── datos del aviso que no dependen de la persona ───────────────

_SABADOS = re.compile(r"\b(sabados?|fines?\s+de\s+semana|findes?|weekends?|saturdays?|lunes\s+a\s+(sabado|domingo))\b")
_NEGADO = re.compile(r"\b(sin|no|nunca|excepto|salvo)\s+(se\s+trabaja\s+(los\s+)?|trabaja(s|mos)?\s+(los\s+)?|los\s+|incluye\s+)?$")


def pide_sabados(aviso: Aviso) -> bool:
    texto = normalizar_texto(" ".join(x for x in (aviso.titulo, aviso.descripcion) if x))
    for m in _SABADOS.finditer(texto):
        antes = texto[max(0, m.start() - 30):m.start()]
        if not _NEGADO.search(antes):
            return True
    return False


def sueldo(aviso: Aviso) -> Optional[str]:
    """El sueldo que dice el aviso (o None). Nunca se inventa: si no está escrito, None."""
    from .evaluador import _RE_PLATA, _RE_SUELDO_CTX, limpiar_sueldo, partir_lineas
    if aviso.salario and (s := limpiar_sueldo(aviso.salario)):
        return s
    for linea in partir_lineas(aviso.descripcion or ""):
        if _RE_SUELDO_CTX.search(linea) and (m := _RE_PLATA.search(linea)):
            if s := limpiar_sueldo(m.group(0).strip()):
                return s
    return None


def neto_maximo(aviso: Aviso, texto_sueldo: Optional[str]) -> Optional[float]:
    """Neto mensual estimado más alto del rango (para el piso). None si no se puede saber."""
    if not texto_sueldo:
        return None
    from .alertas import analizar_sueldo
    from .evaluador import _es_ingles

    class _Ev:                         # analizar_sueldo sólo mira en_ingles
        en_ingles = _es_ingles(aviso.titulo + " " + (aviso.descripcion or ""))

    r = analizar_sueldo(texto_sueldo, aviso, _Ev(), 0.17)
    return r["neto"][1] if r else None
