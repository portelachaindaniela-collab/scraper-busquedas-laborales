"""Arma las filas de la planilla y los registros públicos de la web."""
from __future__ import annotations

import datetime as dt

from .evaluador import VA, Evaluacion
from .modelo import Aviso

ENCABEZADO = [
    "Fecha", "Puesto", "Empresa", "Zona / Modalidad", "Fuente", "Link o contacto",
    "Semaforo", "Por que", "Estado", "CV a usar",
]

NOMBRE_PORTAL = {
    "bumeran": "Bumeran",
    "zonajobs": "ZonaJobs",
    "computrabajo": "Computrabajo",
    "indeed": "Indeed",
    "getonbrd": "Get on Board",
    "weremoto": "WeRemoto",
    "linkedin": "LinkedIn",
}

_MODALIDAD = {"remoto": "Remoto", "presencial": "Presencial", "hibrido": "Híbrido"}


def zona_modalidad(aviso: Aviso) -> str:
    partes = [aviso.ubicacion, _MODALIDAD.get(aviso.modalidad or "")]
    return " · ".join(p for p in partes if p)


def fila_planilla(aviso: Aviso, ev: Evaluacion, hoy: dt.date) -> list[str]:
    fuente = NOMBRE_PORTAL.get(aviso.portal, aviso.portal)
    if ev.veredicto == VA:
        por_que = ev.motivo
        if ev.huecos:
            por_que += " Huecos: " + "; ".join(ev.huecos) + "."
        if ev.sueldo:
            por_que += f" Sueldo: {ev.sueldo}" + (f" ({ev.sueldo_neto})" if ev.sueldo_neto else "") + "."
            if ev.sueldo_rango == "alto":
                por_que += " Paga más de tu rango."
        if ev.alertas:
            por_que += " Alertas: " + "; ".join(ev.alertas) + "."
        estado = f"Va - postular en {fuente}"
        cv = ev.cv or ""
    else:
        por_que = ev.motivo
        estado = "Descartado"
        cv = ""
    return [
        hoy.strftime("%d/%m/%Y"),
        aviso.titulo,
        aviso.empresa or "Confidencial",
        zona_modalidad(aviso),
        fuente,
        aviso.url,
        ev.semaforo,
        por_que,
        estado,
        cv,
    ]


def registro_web(aviso: Aviso, ev: Evaluacion, orden_area: dict, ahora: dt.datetime) -> dict:
    """Lo único que se publica: datos del aviso (públicos) + veredicto. Sin motivo, huecos ni CV."""
    return {
        "puesto": aviso.titulo,
        "empresa": aviso.empresa,
        "zona": aviso.ubicacion,
        "modalidad": _MODALIDAD.get(aviso.modalidad or ""),
        "portal": NOMBRE_PORTAL.get(aviso.portal, aviso.portal),
        "link": aviso.url,
        "veredicto": ev.veredicto,
        "prioridad": ev.prioridad,
        "zona_tipo": ev.zona_tipo,
        "orden_area": orden_area.get(ev.area, 9),
        "fecha": aviso.fecha_publicacion,
        "evaluado": ahora.isoformat(timespec="seconds"),
    }


MAX_TEXTO = 12000   # caracteres del aviso que se guardan para preparar la postulación


def registro_texto(aviso: Aviso) -> str:
    """Texto completo del aviso (se publica CIFRADO en docs/textos.json): con él se adapta el CV."""
    partes = [aviso.descripcion or ""]
    for titulo, extra in (("Responsabilidades", aviso.responsabilidades), ("Requisitos", aviso.requisitos)):
        if extra and extra.strip() not in partes[0]:
            partes.append(f"{titulo}:\n{extra.strip()}")
    return "\n\n".join(p for p in partes if p).strip()[:MAX_TEXTO]


def registro_detalle(aviso: Aviso, ev: Evaluacion) -> dict:
    """Lo privado (se publica cifrado): semáforo, motivo, huecos con etiqueta, CV, sueldo y alertas."""
    return {
        "semaforo": ev.semaforo,
        # la web ya muestra "Sin huecos": se saca la frase repetida
        "motivo": ev.motivo.replace(" Cumplís todos los requisitos que pide.", ""),
        "huecos": ev.huecos_detalle if ev.veredicto == VA else [],
        "cv": ev.cv if ev.veredicto == VA else None,
        "sueldo": ev.sueldo,
        "sueldo_neto": ev.sueldo_neto,
        "sueldo_rango": ev.sueldo_rango,
        "alertas": ev.alertas,
    }
