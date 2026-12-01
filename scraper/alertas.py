"""Alertas a la vista: cosas del aviso que conviene saber antes de abrirlo.

- Sueldo bajo: neto mensual por debajo de `alertas.sueldo_neto_min` del perfil.
  (Por encima de `alertas.sueldo_neto_max` no es alerta: es una etiqueta verde.)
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
from .ubicacion import es_dudosa


class Alertas:
    def __init__(self, reglas: dict, perfil: dict) -> None:
        r = reglas.get("alertas") or {}
        self.temporario = re.compile(r.get("temporario") or r"(?!x)x", re.I)
        self.fines_de_semana = re.compile(r.get("fines_de_semana") or r"(?!x)x", re.I)
        self.comisiones = re.compile(r.get("comisiones") or r"(?!x)x", re.I)
        a = perfil.get("alertas") or {}
        self.neto_min = a.get("sueldo_neto_min")
        self.neto_max = a.get("sueldo_neto_max")
        self.descuento = float(a.get("descuento_bruto_a_neto", 0.17))

    def calcular(self, aviso: Aviso, ev: Evaluacion) -> list[str]:
        """Devuelve las alertas (rojas) y completa ev.sueldo_neto y ev.sueldo_rango."""
        texto = normalizar_texto(" ".join(x for x in (aviso.titulo, aviso.descripcion) if x))
        alertas: list[str] = []

        s = analizar_sueldo(ev.sueldo, aviso, ev, self.descuento)
        if s:
            ev.sueldo_neto = s["neto_txt"]
            lo, hi = s["neto"]
            if self.neto_min and hi < int(self.neto_min):
                ev.sueldo_rango = "bajo"
                alertas.append(f"Sueldo bajo ({fmt(hi)} neto o menos)")
            elif self.neto_max and lo > int(self.neto_max):
                ev.sueldo_rango = "alto"          # etiqueta verde, no es alerta
            else:
                ev.sueldo_rango = "ok"
        if m := self.temporario.search(texto):
            alertas.append(f"Temporario / plazo fijo («{m.group(0)}»)")
        if m := self.fines_de_semana.search(texto):
            alertas.append(f"Fines de semana («{m.group(0)}»)")
        if es_dudosa(aviso.ubicacion):
            alertas.append(f"Ubicación dudosa ({aviso.ubicacion.split('«')[-1].rstrip('»)')} según el aviso)")
        elif ev.zona_tipo == "Resto" and normalizar_texto(aviso.modalidad) != "remoto":
            que = {"presencial": "Presencial", "hibrido": "Híbrido"}.get(normalizar_texto(aviso.modalidad), "Presencial")
            alertas.append(f"{que} lejos ({aviso.ubicacion or 'zona sin dato'})")
        if m := self.comisiones.search(texto):
            alertas.append(f"Comisiones («{m.group(0)}»)")
        return alertas


_NUM = re.compile(r"\d[\d.,]*")
_NETO = re.compile(r"\b(neto|netos|de\s+bolsillo|en\s+mano)\b")
_BRUTO = re.compile(r"\bbrutos?\b")
_SUELDO_CTX = re.compile(r"\b(sueldo|salario|remuneracion|paga|honorarios|compensacion)\b")


def fmt(n: int) -> str:
    return "$" + f"{int(round(n)):,}".replace(",", ".")


def analizar_sueldo(sueldo: Optional[str], aviso: Aviso, ev: Evaluacion, descuento: float) -> Optional[dict]:
    """Interpreta el sueldo del aviso como monto mensual en pesos y estima el neto.

    Devuelve None (sin alerta, se muestra como figura) si no hay sueldo, si está en dólares,
    si es monotributo o si no es mensual. Si dice "neto" / "de bolsillo" se usa tal cual;
    si dice "bruto" (o no lo aclara: es lo habitual en los avisos) se le resta el descuento."""
    if not sueldo:
        return None
    s = normalizar_texto(sueldo)
    desc = normalizar_texto(aviso.descripcion or "")
    if ev.en_ingles or aviso.portal in ("weremoto", "getonbrd"):
        return None                                   # "$" de esos avisos es en dólares
    if re.search(r"usd|u\$s|us\$|dolar|eur", s) or re.search(r"\d{1,3}(,\d{3})+", s):
        return None
    if "monotribut" in s or "monotribut" in desc:
        return None
    if re.search(r"\b(hora|semana|semanal|dia|diario|anual|ano)\b", s):
        return None
    nums = [int(n.replace(".", "").replace(",", "")) for n in _NUM.findall(s)
            if n.replace(".", "").replace(",", "").isdigit()]
    if re.search(r"\d\s*(k|mil)\b", s):
        nums = [n * 1000 for n in nums]
    nums = [n for n in nums if n >= 50_000]
    if not nums:
        return None
    lo, hi = min(nums), max(nums)

    if _NETO.search(s):
        tipo = "neto"
    elif _BRUTO.search(s):
        tipo = "bruto"
    else:
        # ¿Lo aclara el texto del aviso, cerca de "sueldo"/"salario"?
        tipo = "sin aclarar"
        for linea in (aviso.descripcion or "").split("\n"):
            n = normalizar_texto(linea)
            if _SUELDO_CTX.search(n) or "$" in n:
                if _NETO.search(n):
                    tipo = "neto"; break
                if _BRUTO.search(n):
                    tipo = "bruto"; break

    if tipo == "neto":
        return {"neto": (lo, hi), "tipo": tipo, "neto_txt": None}
    f = 1 - descuento
    nlo, nhi = lo * f, hi * f
    rango = fmt(nlo) if lo == hi else f"{fmt(nlo)}–{fmt(nhi)}"
    nota = "neto estimado" if tipo == "bruto" else "neto estimado, si es bruto"
    return {"neto": (nlo, nhi), "tipo": tipo, "neto_txt": f"≈ {rango} {nota}"}
