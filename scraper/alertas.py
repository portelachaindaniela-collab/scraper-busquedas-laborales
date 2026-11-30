"""Alertas a la vista: cosas del aviso que conviene saber antes de abrirlo.

- Sueldo bajo (por debajo de `alertas.sueldo_minimo_mensual_ars` del perfil)
- Contrato temporario / eventual / a plazo fijo
- Fines de semana
- Presencial (o híbrido) lejos: fuera de CABA / zona norte
- Comisiones

Las frases están en config/reglas.yml (bloque `alertas`). No cambian el veredicto.
"""
from __future__ import annotations

import re
from typing import Optional

from .evaluador import Evaluacion
from .modelo import Aviso, normalizar_texto


class Alertas:
    def __init__(self, reglas: dict, perfil: dict) -> None:
        r = reglas.get("alertas") or {}
        self.temporario = re.compile(r.get("temporario") or r"(?!x)x", re.I)
        self.fines_de_semana = re.compile(r.get("fines_de_semana") or r"(?!x)x", re.I)
        self.comisiones = re.compile(r.get("comisiones") or r"(?!x)x", re.I)
        self.minimo = (perfil.get("alertas") or {}).get("sueldo_minimo_mensual_ars")

    def calcular(self, aviso: Aviso, ev: Evaluacion) -> list[str]:
        texto = normalizar_texto(" ".join(x for x in (aviso.titulo, aviso.descripcion) if x))
        alertas: list[str] = []

        # Sólo se compara contra el mínimo en pesos si el sueldo es en pesos: los avisos en inglés,
        # de WeRemoto o Get on Board usan "$" para dólares.
        en_pesos = not ev.en_ingles and aviso.portal not in ("weremoto", "getonbrd")
        if self.minimo and en_pesos and (monto := monto_mensual_ars(ev.sueldo)) and monto < int(self.minimo):
            alertas.append(f"Sueldo bajo ({ev.sueldo})")
        if m := self.temporario.search(texto):
            alertas.append(f"Temporario / plazo fijo («{m.group(0)}»)")
        if m := self.fines_de_semana.search(texto):
            alertas.append(f"Fines de semana («{m.group(0)}»)")
        if ev.zona_tipo == "Resto" and normalizar_texto(aviso.modalidad) != "remoto":
            que = {"presencial": "Presencial", "hibrido": "Híbrido"}.get(normalizar_texto(aviso.modalidad), "Presencial")
            alertas.append(f"{que} lejos ({aviso.ubicacion or 'zona sin dato'})")
        if m := self.comisiones.search(texto):
            alertas.append(f"Comisiones («{m.group(0)}»)")
        return alertas


_NUM = re.compile(r"\d[\d.,]*")


def monto_mensual_ars(sueldo: Optional[str]) -> Optional[int]:
    """Monto mensual en pesos (el mayor del rango). None si no es en pesos o no es mensual."""
    if not sueldo:
        return None
    s = normalizar_texto(sueldo)
    if re.search(r"\d{1,3}(,\d{3})+", s):
        return None   # "200,000": formato de EE. UU., en dólares
    if any(x in s for x in ("usd", "u$s", "us$", "dolar", "eur", "hora", "semana", "dia", "anual", "año", "ano")):
        return None
    numeros = []
    for n in _NUM.findall(s):
        n = n.replace(".", "").replace(",", "")
        if n.isdigit():
            numeros.append(int(n))
    if not numeros:
        return None
    monto = max(numeros)
    if re.search(r"\d\s*(k|mil)\b", s):
        monto *= 1000
    return monto if monto >= 50_000 else None   # "$1–$2", "$1.111–$11.111": valores de relleno
