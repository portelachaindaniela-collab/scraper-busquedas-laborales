"""Perfiles de búsqueda por persona: config/personas/<persona>.yml.

Cada perfil dice qué buscar (roles, palabras clave), en qué orden ordenar (zonas),
y qué descartar (modalidad, piso de sueldo, sábados, frases). Las rutinas de cada
portal y la rutina final leen sólo de acá. plantilla.yml nunca se usa.
"""
from __future__ import annotations

import dataclasses
import math
import os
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
    piso_sueldo_secret: Optional[str]          # nombre del secret con el piso NETO (el valor nunca va al repo)
    acepta_sabados: Optional[bool]
    descartar_si_dice: list[str]
    palabras_clave_secundarias: list[str] = dataclasses.field(default_factory=list)
    _descartes: list[re.Pattern] = dataclasses.field(default_factory=list, repr=False)

    # ── búsqueda ──
    def titulo_relevante(self, titulo: str) -> bool:
        if not self.palabras_clave and not self.palabras_clave_secundarias:
            return True
        t = normalizar_texto(titulo)
        return any(p in t for p in self.palabras_clave + self.palabras_clave_secundarias)

    def area(self, titulo: str) -> int:
        """0 = rol principal (palabras_clave), 1 = rol secundario (entra, pero con menos prioridad)."""
        t = normalizar_texto(titulo)
        if not self.palabras_clave or any(p in t for p in self.palabras_clave):
            return 0
        return 1

    @property
    def piso_neto(self) -> Optional[int]:
        """Piso NETO mensual, leído del secret (variable de entorno). Sin secret: no hay filtro."""
        if not self.piso_sueldo_secret:
            return None
        crudo = re.sub(r"[^\d]", "", os.environ.get(self.piso_sueldo_secret, ""))
        return int(crudo) if crudo else None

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
    def motivo_descarte(self, aviso: Aviso, zona: str, sabados: bool, sueldo_txt: Optional[str]) -> Optional[str]:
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
        if (piso := self.piso_neto) and debajo_del_piso(aviso, sueldo_txt, piso):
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
    descartes = [str(x) for x in (d.get("descartar_si_dice") or []) if str(x).strip()]
    return Persona(
        id=nombre,
        activo=bool(d.get("activo")),
        pestana=str(d.get("pestana") or f"Ofertas {nombre}"),
        radar_legado=bool(d.get("radar_legado")),
        roles=[str(r) for r in (d.get("roles") or []) + (d.get("roles_secundarios") or []) if str(r).strip()],
        palabras_clave=[normalizar_texto(str(p)) for p in (d.get("palabras_clave") or []) if str(p).strip()],
        zonas=zonas,
        descartar_fuera_de_zonas=bool(d.get("descartar_fuera_de_zonas")),
        modalidad=[normalizar_texto(str(m)) for m in (d.get("modalidad") or [])],
        piso_sueldo_secret=str(d.get("piso_sueldo_secret") or "").strip() or None,
        acepta_sabados=d.get("acepta_sabados") if isinstance(d.get("acepta_sabados"), bool) else None,
        descartar_si_dice=descartes,
        palabras_clave_secundarias=[normalizar_texto(str(p)) for p in (d.get("palabras_clave_secundarias") or [])
                                    if str(p).strip()],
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


DESCUENTOS_DE_LEY = 0.17          # jubilación, obra social y PAMI: neto = bruto × 0,83


def umbral_bruto(piso_neto: int) -> int:
    """Piso en bruto: neto ÷ 0,83, redondeado para abajo a miles (ej.: 1.000.000 neto -> 1.204.000 bruto)."""
    return int(math.floor(piso_neto / (1 - DESCUENTOS_DE_LEY) / 1000) * 1000)


def debajo_del_piso(aviso: Aviso, texto_sueldo: Optional[str], piso_neto: int) -> bool:
    """¿El sueldo que dice el aviso está por debajo del piso?

    - Dice "neto", "de bolsillo" o "en mano": se compara contra el piso neto.
    - Dice "bruto" o no aclara: se toma como bruto y se compara contra umbral_bruto(piso).
    - Rango: cuenta el monto más alto. Sin sueldo, en dólares, por hora o monotributo: no se filtra."""
    if not texto_sueldo:
        return False
    from .alertas import analizar_sueldo
    from .evaluador import _es_ingles

    class _Ev:                         # analizar_sueldo sólo mira en_ingles
        en_ingles = _es_ingles(aviso.titulo + " " + (aviso.descripcion or ""))

    r = analizar_sueldo(texto_sueldo, aviso, _Ev(), 0.0)      # descuento 0: devuelve los montos tal cual
    if not r:
        return False
    maximo = r["neto"][1]
    umbral = piso_neto if r["tipo"] == "neto" else umbral_bruto(piso_neto)
    return maximo < umbral
