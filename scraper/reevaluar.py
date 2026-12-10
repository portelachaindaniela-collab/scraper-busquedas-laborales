"""Re-evalúa la hoja "Radar" entera con las reglas actuales + la revisión con Gemini (gratis).

    python -m scraper.reevaluar
    python -m scraper.reevaluar --solo-va-sin-ia [--antes 2026-12-02]
        sólo los avisos publicados en VA que no tienen análisis en el detalle cifrado o que
        se evaluaron antes de esa fecha (antes de la revisión IA). Saltea los que en la planilla
        ya dicen Postulada / Entrevista / Rechazada / Oferta.

1. Lee todas las filas de "Radar" (Apps Script, acción "listar", token completo).
2. Vuelve a abrir cada aviso por su link (si ya no está publicado, la fila queda igual).
3. Reglas + alertas + revisión con Gemini (sólo los que las reglas dejan en VA).
4. Actualiza Semaforo / Por que / CV (y Estado sólo si seguía en "Va - postular…" o
   "Descartado") con la acción "actualizar". Nunca toca Visto, Postulada, RECHAZADA ni entrevista.
5. Actualiza la web (veredicto público + detalle cifrado) para esos avisos.
6. Deja un resumen SÓLO con cantidades en data/reevaluacion.json.

Necesita: SHEETS_WEBAPP_URL + SHEETS_WEBAPP_TOKEN (el completo), PERFIL_YML,
GEMINI_API_KEY (sin ella todo VA queda AMARILLO) y RADAR_WEB_PASSWORD (para la web).
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import os
import random
import re
import time

from bs4 import BeautifulSoup

from . import almacenamiento as store
from . import config, evaluador_ia, sheets
from . import perfil as perfil_mod
from .alertas import Alertas
from .evaluador import VA, Evaluador
from .modelo import Aviso
from .portales.base import PortalError, limpiar_html
from .portales.bumeran import Bumeran, ZonaJobs
from .portales.computrabajo import Computrabajo
from .portales.linkedin import LinkedIn
from .salida import fila_planilla, registro_detalle, registro_web
from .ubicacion import validar as validar_ubicacion

_FUENTE = {"bumeran": "bumeran", "zonajobs": "zonajobs", "computrabajo": "computrabajo",
           "get on board": "getonbrd", "weremoto": "weremoto", "linkedin": "linkedin", "indeed": "indeed"}
_MODALIDAD = {"remoto": "remoto", "presencial": "presencial", "híbrido": "hibrido", "hibrido": "hibrido"}


def _aviso_desde_fila(f: dict) -> Aviso | None:
    link = (f.get("Link o contacto") or "").strip()
    portal = _FUENTE.get((f.get("Fuente") or "").strip().lower())
    if not link.startswith("http") or not portal:
        return None
    zm = (f.get("Zona / Modalidad") or "").split(" · ")
    modalidad = _MODALIDAD.get(zm[-1].strip().lower()) if len(zm) > 1 else None
    zona = " · ".join(zm[:-1]) if modalidad else (f.get("Zona / Modalidad") or None)
    pid = (re.search(r"-(\d+)(?:\.html)?/?(?:\?|$)", link) or re.search(r"([^/]+)/?$", link)).group(1)
    empresa = f.get("Empresa") or None
    return Aviso(portal, pid, f.get("Puesto") or "", None if empresa == "Confidencial" else empresa,
                 zona, modalidad, None, None, link, None)


class Reabridor:
    """Vuelve a leer el aviso completo según el portal. Devuelve False si ya no está disponible."""

    def __init__(self) -> None:
        self.bumeran, self.zonajobs, self.ct = Bumeran(), ZonaJobs(), Computrabajo()
        self.linkedin = LinkedIn()
        self.s = self.ct.s

    def abrir(self, a: Aviso) -> bool:
        try:
            if a.portal == "bumeran":
                return self.bumeran.abrir(a)
            if a.portal == "zonajobs":
                return self.zonajobs.abrir(a)
            if a.portal == "computrabajo":
                d, _ = self.ct._detalle(a.url)
                a.descripcion = d
                return bool(d and len(d) > 200)
            if a.portal == "linkedin":
                if self.linkedin.bloqueado:
                    return False
                return self.linkedin.abrir(a)
            if a.portal in ("getonbrd", "weremoto"):
                r = self.s.get(a.url)
                if r.status_code != 200:
                    return False
                soup = BeautifulSoup(r.text, "lxml")
                el = (soup.select_one("#job-body") or soup.select_one("[itemprop=description]")
                      or soup.select_one(".article-body") or soup.select_one("article"))
                a.descripcion = limpiar_html(str(el)) if el else None
                return bool(a.descripcion and len(a.descripcion) > 200)
        except PortalError:
            return False
        except Exception:  # noqa: BLE001 - un aviso que no se puede leer no frena la re-evaluación
            return False
        return False


def _va_sin_ia(antes: str, url: str, token: str) -> list[dict]:
    """Filas (con la forma de las de «listar») de los avisos publicados en VA sin revisión IA."""
    from . import cifrado
    publicos = [a for a in store._leer(store.DOCS / "avisos.json", []) if a.get("veredicto") == VA]
    con_detalle: set[str] = set()
    sobre = store._leer(store.DOCS / "detalle.json", None)
    if sobre and os.environ.get("RADAR_WEB_PASSWORD"):
        try:
            con_detalle = set((cifrado.descifrar(sobre, os.environ["RADAR_WEB_PASSWORD"]).get("avisos") or {}))
        except (cifrado.ContrasenaIncorrecta, KeyError, ValueError):
            con_detalle = set()
    estados = (sheets._post(url, {"token": token, "accion": "estado"}).get("estados") or {})
    clave = lambda l: re.sub(r"^www\.", "", re.sub(r"^https?://", "", l.split("#")[0].split("?")[0].strip().lower())).rstrip("/")
    filas, salteadas = [], 0
    for a in publicos:
        if not (a["link"] not in con_detalle or (a.get("evaluado") or "") < antes):
            continue
        est = (estados.get(clave(a["link"])) or {}).get("estado", "")
        if re.search(r"postulad|entrevist|rechaz|oferta", est, re.I):
            salteadas += 1
            continue
        filas.append({"Link o contacto": a["link"], "Fuente": a.get("portal") or "", "Puesto": a.get("puesto") or "",
                      "Empresa": a.get("empresa") or "", "Semaforo": "",
                      "Zona / Modalidad": " · ".join(x for x in (a.get("zona"), a.get("modalidad")) if x)})
    print(f"VA sin revisión IA: {len(filas)} a re-evaluar · {salteadas} salteadas (ya postulada / entrevista / rechazada)")
    return filas


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--solo-va-sin-ia", action="store_true")
    ap.add_argument("--antes", default="2026-12-02")
    args = ap.parse_args()
    perfil, origen = perfil_mod.cargar()
    print(f"Perfil: {origen}")
    reglas = config.reglas()
    ev, al = Evaluador(reglas, perfil), Alertas(reglas, perfil)
    url, token = sheets.normalizar_url(os.environ.get("SHEETS_WEBAPP_URL", "")), os.environ.get("SHEETS_WEBAPP_TOKEN", "").strip()
    if not (url and token):
        raise SystemExit("Faltan SHEETS_WEBAPP_URL / SHEETS_WEBAPP_TOKEN.")

    if args.solo_va_sin_ia:
        filas = _va_sin_ia(args.antes, url, token)
    else:
        filas = sheets._post(url, {"token": token, "accion": "listar"})
        if not filas.get("ok"):
            raise SystemExit(f"No se pudo leer la hoja: {filas.get('error')}")
        filas = filas["filas"]
    print(f"Filas a re-evaluar: {len(filas)}")

    reab = Reabridor()
    pares, antes, no_disponibles = [], {}, 0
    for i, f in enumerate(filas, 1):
        a = _aviso_desde_fila(f)
        if a is None:
            continue
        if not reab.abrir(a):
            no_disponibles += 1
            continue
        validar_ubicacion(a)
        e = ev.evaluar(a)
        e.alertas = al.calcular(a, e)
        pares.append((a, e))
        antes[a.url] = (f.get("Semaforo") or "").strip().upper()
        if i % 25 == 0:
            print(f"  {i}/{len(filas)} leídas")
        time.sleep(random.uniform(0.4, 0.9) if a.portal != "linkedin" else random.uniform(4, 8))
    print(f"Reabiertos: {len(pares)} · no disponibles: {no_disponibles}")

    ia_log: dict = {}
    evaluador_ia.revisar(pares, perfil, ia_log)
    print(f"Revisión IA: {ia_log}")

    hoy = dt.date.today()
    cambios = []
    for a, e in pares:
        fila = fila_planilla(a, e, hoy)
        cambios.append({"link": a.url, "semaforo": fila[6], "por_que": fila[7], "estado": fila[8], "cv": fila[9]})
    total_act = 0
    for i in range(0, len(cambios), 300):
        r = sheets._post(url, {"token": token, "accion": "actualizar", "cambios": cambios[i:i + 300]})
        if not r.get("ok"):
            raise SystemExit(f"No se pudo actualizar la hoja: {r.get('error')}")
        total_act += int(r.get("actualizadas") or 0)
    print(f"Filas actualizadas: {total_act}")

    _actualizar_web(pares, perfil)

    despues = collections.Counter(e.semaforo for _, e in pares)
    transiciones = collections.Counter(f"{antes.get(a.url) or '?'} -> {e.semaforo}" for a, e in pares)
    resumen = {
        "fecha": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "filas_en_radar": len(filas), "reabiertos": len(pares), "no_disponibles": no_disponibles,
        "actualizadas": total_act, "resultado": dict(despues), "cambios": dict(transiciones),
        "ia": {k: ia_log.get(k) for k in ("candidatos", "revisados", "va", "no_va", "sin_revision",
                                          "limites_429", "tokens_entrada", "tokens_salida", "modelo", "modelo_lite",
                                          "por_modelo")},
    }
    (store.DATA / "reevaluacion.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False, indent=1))


def _actualizar_web(pares, perfil) -> None:
    """Pone el veredicto nuevo en la lista pública y el detalle nuevo en el paquete cifrado."""
    avisos_path = store.DOCS / "avisos.json"
    publicos = json.loads(avisos_path.read_text(encoding="utf-8")) if avisos_path.exists() else []
    nuevos = {a.url: (a, e) for a, e in pares}
    orden = perfil.get("orden_area") or {}
    ahora = dt.datetime.now()
    for i, p in enumerate(publicos):
        if p.get("link") in nuevos:
            a, e = nuevos[p["link"]]
            r = registro_web(a, e, orden, ahora)
            r["fecha"] = p.get("fecha") or r["fecha"]
            r["evaluado"] = p.get("evaluado") or r["evaluado"]   # no reinicia los 14 días de la web
            publicos[i] = r
    publicos.sort(key=lambda x: (x["veredicto"] != VA, x["prioridad"], x.get("orden_area", 9)))
    avisos_path.write_text(json.dumps(publicos, ensure_ascii=False, indent=1), encoding="utf-8")
    vigentes = {p["link"] for p in publicos}
    estado = store.guardar_detalle({a.url: registro_detalle(a, e) for a, e in pares if a.url in vigentes},
                                   vigentes, os.environ.get("RADAR_WEB_PASSWORD", ""), sheets.config_web())
    print(f"Web: {estado}")


if __name__ == "__main__":
    main()
