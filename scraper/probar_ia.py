"""Prueba la revisión con Gemini (nivel gratis) sobre los 10 casos reales de tests/casos_reales.json.

    python -m scraper.probar_ia

Imprime el veredicto y el motivo de cada caso y deja en data/prueba_ia.json SÓLO
caso / esperado / obtenido / ok (sin motivos: el repo es público). Costo: US$0 (nivel gratis).
"""
from __future__ import annotations

import json
import pathlib

from . import config, evaluador_ia
from . import perfil as perfil_mod
from .alertas import Alertas
from .almacenamiento import DATA
from .evaluador import Evaluador
from .modelo import Aviso

CASOS = pathlib.Path(__file__).resolve().parent.parent / "tests" / "casos_reales.json"


def main() -> None:
    perfil, origen = perfil_mod.cargar()
    print(f"Perfil: {origen}")
    if not evaluador_ia.activo():
        raise SystemExit("Falta GEMINI_API_KEY.")
    reglas = config.reglas()
    ev, al = Evaluador(reglas, perfil), Alertas(reglas, perfil)
    casos = json.loads(CASOS.read_text(encoding="utf-8"))
    pares = []
    for c in casos:
        a = Aviso(**c["aviso"])
        e = ev.evaluar(a)
        e.alertas = al.calcular(a, e)
        pares.append((a, e))
    log: dict = {}
    diagnostico = _modelos_disponibles()
    print(f"Modelos Flash disponibles con esta key: {diagnostico}")
    evaluador_ia.revisar(pares, perfil, log)

    resultado, bien = [], 0
    for c, (a, e) in zip(casos, pares):
        ok = e.veredicto == c["esperado"] and (c["esperado"] != "VA" or e.revision_ia == "VA")
        bien += ok
        resultado.append({"caso": c["caso"], "esperado": c["esperado"], "obtenido": e.veredicto,
                          "semaforo": e.semaforo, "modelo": (e.revisado_por or "reglas").replace("reglas + ", ""),
                          "ok": ok})
        print(f"{'OK   ' if ok else 'FALLA'} {c['esperado']:5} -> {e.veredicto:5} {e.semaforo:8} | {c['caso']}\n        {e.motivo}\n        alertas: {e.alertas}")
    resumen = {"aciertos": bien, "casos": len(casos), "ia": log, "modelos_flash_disponibles": diagnostico,
               "detalle": resultado}
    (DATA / "prueba_ia.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    por_modelo: dict = {}
    for r in resultado:
        m = por_modelo.setdefault(r["modelo"], {"bien": 0, "casos": 0})
        m["casos"] += 1
        m["bien"] += r["ok"]
    resumen["aciertos_por_modelo"] = por_modelo
    (DATA / "prueba_ia.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{bien}/{len(casos)} casos bien · por modelo: {por_modelo} · revisión IA: {log}")


def _modelos_disponibles() -> list[str] | str:
    """Modelos 'flash' que ve esta key (sólo nombres, para diagnosticar)."""
    try:
        cliente = evaluador_ia._cliente_gemini()
        nombres = [m.name.split("/")[-1] for m in cliente.models.list()]
        return sorted(n for n in nombres if "flash" in n)
    except Exception as e:  # noqa: BLE001
        return f"no se pudo listar: {type(e).__name__}: {str(e)[:200]}"


if __name__ == "__main__":
    main()
