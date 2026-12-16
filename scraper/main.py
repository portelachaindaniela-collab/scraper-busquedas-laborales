"""Orquestador. Se ejecuta con:  python -m scraper.main

Flujo de cada corrida:
  1. Lee config/busquedas.yml, config/reglas.yml y el perfil (secret PERFIL_YML).
  2. Busca cada término en cada portal activo. Si un portal falla, se anota y se sigue.
     LinkedIn: si da 429 se corta por esa corrida.
  3. Descarta duplicados: mismo link ya evaluado (data/historial.json), y el mismo
     aviso publicado en varios portales (empresa + título).
  4. LinkedIn trae el listado sin descripción: abre cada aviso (con pausas y tope).
     Lo que no se llega a abrir queda en data/pendientes.json para la próxima.
  5. Evalúa cada aviso COMPLETO con las reglas -> VA / NO VA, motivo, huecos, CV.
     Segundo filtro obligatorio con Gemini (nivel gratis) sobre los que VAN.
  6. Escribe:
     - hoja "Radar" de Google Sheets (detalle completo; privado)
     - salida/radar.csv (detalle completo; local, no se sube)
     - docs/avisos.json para la web (sólo veredicto + datos públicos del aviso)
     - data/historial.json, data/pendientes.json, docs/ultima_corrida.json

Opciones para probar:
  --portales bumeran,zonajobs   sólo esos portales
  --ventana-horas 168           ventana distinta a la de busquedas.yml
  --prueba                      no toca data/, docs/ ni la planilla (sólo salida/)
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import random
import re
import time
import traceback

from . import almacenamiento as store
from . import config, evaluador_ia, sheets
from . import perfil as perfil_mod
from .evaluador import VA, Evaluador
from .modelo import Aviso, normalizar_texto
from .portales.base import PortalError
from .portales.bumeran import Bumeran, ZonaJobs
from .portales.computrabajo import Computrabajo
from .portales.getonbrd import GetOnBoard
from .portales.indeed import Indeed
from .portales.linkedin import LinkedIn
from .portales.weremoto import Weremoto
from .alertas import Alertas
from .ubicacion import validar as validar_ubicacion
from .salida import ENCABEZADO, fila_planilla, registro_detalle, registro_texto, registro_web


def _construir_portales(bq: dict, solo: set[str] | None) -> dict:
    wr = bq.get("weremoto") or {}
    ind = bq.get("indeed") or {}
    disponibles = {
        "bumeran": lambda: Bumeran(),
        "zonajobs": lambda: ZonaJobs(),
        "computrabajo": lambda: Computrabajo(),
        "getonbrd": lambda: GetOnBoard(),
        "weremoto": lambda: Weremoto(wr.get("categorias"), wr.get("palabras_clave")),
        "linkedin": lambda: LinkedIn(),
        "indeed": lambda: Indeed(ind.get("ubicaciones"), ind.get("incluir_remotos", True)),
    }
    activos = bq.get("portales") or {}
    if solo:
        return {n: f for n, f in disponibles.items() if n in solo}
    return {n: f for n, f in disponibles.items() if activos.get(n)}


def clave_dedup(aviso: Aviso) -> str:
    """Mismo aviso en varios portales / reposteado: empresa + título sin códigos de referencia."""
    titulo = re.sub(r"^(ref\.?\s*n?º?\.?\s*\d+[:.\-]?\s*)+", "", normalizar_texto(aviso.titulo))
    titulo = re.sub(r"[^a-z0-9 ]+", " ", titulo)
    titulo = re.sub(r"\s+", " ", titulo).strip()
    empresa = re.sub(r"[^a-z0-9]+", "", normalizar_texto(aviso.empresa))   # "IT SM S.A." == "ITSM SA"
    if not empresa or empresa in ("confidencial", "empresaconfidencial"):
        empresa = "conf:" + normalizar_texto(aviso.ubicacion)[:20]
    return f"{empresa}|{titulo[:50]}"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--portales", help="lista separada por comas (ignora busquedas.yml)")
    ap.add_argument("--ventana-horas", type=int)
    ap.add_argument("--prueba", action="store_true", help="no escribe data/, docs/ ni la planilla")
    args = ap.parse_args(argv)

    bq = config.busquedas()
    reglas = config.reglas()
    perfil, origen_perfil = perfil_mod.cargar()
    print(f"Perfil: {origen_perfil}")
    ev = Evaluador(reglas, perfil)

    terminos = bq.get("terminos") or []
    ventana = args.ventana_horas or int(bq.get("ventana_horas", 48))
    ahora = dt.datetime.now()
    desde = ahora - dt.timedelta(hours=ventana)
    li_cfg = bq.get("linkedin") or {}
    tope_li = int(li_cfg.get("max_avisos_por_corrida", 60))
    pausa_li = li_cfg.get("pausa_segundos", [4, 8])

    corrida = {
        "inicio": dt.datetime.now().astimezone().isoformat(timespec="seconds"),  # con zona horaria
        "ventana_horas": ventana,
        "terminos": terminos,
        "perfil": "secret" if "secret" in origen_perfil else origen_perfil,
        "portales": {},
    }

    historial = store.cargar_historial()
    claves_vistas = {v.get("clave") for v in historial.values()}
    solo = set(args.portales.split(",")) if args.portales else None

    # ── 1. búsqueda ──
    crudos: list[Aviso] = []
    instancias: dict = {}
    for nombre, fabrica in _construir_portales(bq, solo).items():
        info = {"estado": "ok", "encontrados": 0, "errores": []}
        corrida["portales"][nombre] = info
        try:
            portal = fabrica()
        except Exception as e:  # noqa: BLE001
            info.update(estado="error", errores=[f"init: {e}"])
            print(f"[ERROR] {nombre}: no se pudo inicializar: {e}")
            continue
        instancias[nombre] = portal

        for termino in terminos:
            try:
                res = portal.buscar(termino, desde)
                info["encontrados"] += len(res)
                crudos.extend(res)
                print(f"[ok] {nombre} / {termino}: {len(res)}")
            except Exception as e:  # noqa: BLE001
                info["errores"].append(f"{termino}: {e}")
                print(f"[warn] {nombre} / {termino}: {e}")
            if getattr(portal, "bloqueado", False):
                info["bloqueado"] = True
                print(f"[corte] {nombre} bloqueó: se corta por esta corrida.")
                break

        if info["errores"]:
            info["estado"] = "error" if info["encontrados"] == 0 else "parcial"

    # LinkedIn pendientes de corridas anteriores (sólo si LinkedIn está activo en esta corrida)
    pendientes_previos = store.cargar_pendientes() if "linkedin" in instancias else []
    for p in pendientes_previos:
        p = {k: v for k, v in p.items() if k in Aviso.__dataclass_fields__}
        crudos.append(Aviso(**p))

    # ── 2. duplicados ──
    candidatos: list[Aviso] = []
    links: set[str] = set()
    claves: set[str] = set()
    dup_hist = dup_corrida = viejos = 0
    for a in crudos:
        validar_ubicacion(a)          # "Afganistán" en un portal argentino -> "Sin dato (…)"
        clave = clave_dedup(a)
        if a.url in historial or clave in claves_vistas:
            dup_hist += 1
            continue
        if a.url in links or clave in claves:
            dup_corrida += 1
            continue
        if a.fecha_publicacion and a.portal != "linkedin":
            try:
                if dt.datetime.fromisoformat(a.fecha_publicacion) < desde:
                    viejos += 1
                    continue
            except ValueError:
                pass
        links.add(a.url)
        claves.add(clave)
        a.capturado = a.capturado or ahora.isoformat(timespec="seconds")
        candidatos.append(a)
    corrida["duplicados"] = {"ya_evaluados": dup_hist, "repetidos_en_la_corrida": dup_corrida}

    # ── 3. abrir cada aviso completo ──
    # Bumeran/ZonaJobs: la ficha del aviso (descripción con secciones + requisitos del formulario).
    # LinkedIn: el listado no trae descripción; con tope, pausas y corte si bloquea.
    listos: list[Aviso] = []
    sin_abrir_li: list[Aviso] = []
    abre_log: dict[str, dict] = {}
    for a in candidatos:
        portal = instancias.get(a.portal)
        if a.portal == "linkedin":
            (listos if a.descripcion else sin_abrir_li).append(a)
            continue
        if portal is not None and hasattr(portal, "abrir"):
            lg = abre_log.setdefault(a.portal, {"abiertos": 0, "fallidos": 0})
            try:
                ok = portal.abrir(a)
            except Exception as e:  # noqa: BLE001 - si no se puede abrir, queda la descripción del listado
                ok = False
                lg.setdefault("errores", []).append(str(e)[:120])
            lg["abiertos" if ok else "fallidos"] += 1
            time.sleep(random.uniform(0.3, 0.8))
        listos.append(a)
    for nombre, lg in abre_log.items():
        corrida["portales"].setdefault(nombre, {})["apertura"] = lg

    pendientes: list[Aviso] = []
    li_log = {"para_abrir": len(sin_abrir_li), "abiertos": 0, "fallidos": 0}
    linkedin = instancias.get("linkedin")
    if sin_abrir_li and linkedin is not None:
        sin_abrir_li.sort(key=lambda a: a.fecha_publicacion or a.capturado, reverse=True)  # más nuevos primero
        for i, a in enumerate(sin_abrir_li):
            if linkedin.bloqueado or li_log["abiertos"] + li_log["fallidos"] >= tope_li:
                pendientes.extend(sin_abrir_li[i:])
                break
            try:
                if linkedin.abrir(a):
                    listos.append(a)
                    li_log["abiertos"] += 1
                else:
                    li_log["fallidos"] += 1
                    pendientes.append(a)
            except PortalError as e:
                corrida["portales"].setdefault("linkedin", {}).setdefault("errores", []).append(f"abrir: {e}")
                corrida["portales"]["linkedin"]["bloqueado"] = True
                print(f"[corte] LinkedIn bloqueó al abrir avisos: {e}")
                pendientes.extend(sin_abrir_li[i:])
                break
            time.sleep(random.uniform(*pausa_li))
    elif sin_abrir_li:
        pendientes.extend(sin_abrir_li)
    li_log["quedan_pendientes"] = len(pendientes)
    if "linkedin" in corrida["portales"]:
        corrida["portales"]["linkedin"]["apertura"] = li_log
        print(f"LinkedIn: {li_log}")
    print(f"Apertura de avisos: {abre_log}")

    evaluar_y_publicar(listos, corrida, ahora, prueba=args.prueba, pendientes=pendientes,
                       historial=historial, perfil=perfil, reglas=reglas)


def evaluar_y_publicar(listos: list[Aviso], corrida: dict, ahora: dt.datetime, prueba: bool = False,
                       pendientes: list[Aviso] | None = None, historial: dict | None = None,
                       perfil: dict | None = None, reglas: dict | None = None) -> dict:
    """Evalúa los avisos ya abiertos (VA / NO VA + Gemini) y publica: hoja «Radar», web e historial.

    La usa esta corrida y también la rutina final nueva (scraper.consolidar) para la persona
    con `radar_legado: true`. Devuelve `corrida` con lo que pasó."""
    if perfil is None:
        perfil, _ = perfil_mod.cargar()
    reglas = reglas or config.reglas()
    ev = Evaluador(reglas, perfil)
    historial = store.cargar_historial() if historial is None else historial

    # ── 4. evaluación ──
    pares = [(a, ev.evaluar(a)) for a in listos]
    alertas = Alertas(reglas, perfil)
    for a, e in pares:
        e.alertas = alertas.calcular(a, e)
    # Segundo filtro obligatorio con Gemini sobre los VERDE/AMARILLO (sin key: quedan AMARILLO).
    ia_log: dict = {}
    evaluador_ia.revisar(pares, perfil, ia_log)
    corrida["ia"] = ia_log
    print(f"Revisión IA: {ia_log}")
    orden = perfil.get("orden_area") or {}
    pares.sort(key=lambda p: (p[1].veredicto != VA, p[1].prioridad, orden.get(p[1].area, 9),
                              -(_ts(p[0].fecha_publicacion))))

    hoy = ahora.date()
    filas = [fila_planilla(a, e, hoy) for a, e in pares]
    detalle = [{**a.to_dict(), "evaluacion": e.to_dict()} for a, e in pares]
    csv_path = store.guardar_salida_local(filas, ENCABEZADO, detalle)
    van = sum(e.veredicto == VA for _, e in pares)
    corrida.update({"evaluados": len(pares), "van": van, "no_van": len(pares) - van})
    print(f"\nEvaluados: {len(pares)} — VAN {van}, NO VAN {len(pares) - van}. Detalle en {csv_path}")

    if prueba:
        print("Modo prueba: no se escribe data/, docs/ ni la planilla.")
        return corrida

    # ── 5. planilla (privado) ──
    # Vía aplicación web de Apps Script (secrets SHEETS_WEBAPP_URL y SHEETS_WEBAPP_TOKEN).
    # Ojo: docs/ultima_corrida.json es público; los mensajes de error no incluyen la URL ni el token.
    sheet_ok = True
    try:
        n = sheets.escribir(filas)
        corrida["planilla"] = {"estado": "ok", "filas_agregadas": n}
        print(f"Planilla: {n} filas agregadas en la hoja «Radar» ({len(filas) - n} ya estaban).")
    except sheets.SheetsNoConfigurado as e:
        corrida["planilla"] = {"estado": "sin configurar", "detalle": str(e)}
        print(f"Planilla: sin configurar ({e}).")
    except Exception as e:  # noqa: BLE001
        sheet_ok = False
        corrida["planilla"] = {"estado": "error", "detalle": str(e)[:300]}
        print(f"[ERROR] Planilla: {e}")

    # ── 6. historial, pendientes y web ──
    # Si la planilla falló, esos avisos NO se marcan como evaluados: se reintentan la próxima corrida.
    if sheet_ok:
        for a, _ in pares:
            historial[a.url] = {"fecha": ahora.isoformat(timespec="seconds"), "clave": clave_dedup(a), "portal": a.portal}
    store.guardar_historial(historial)
    if pendientes is not None:
        store.guardar_pendientes([
            {k: v for k, v in a.to_dict().items() if k in Aviso.__dataclass_fields__} for a in pendientes
        ])

    corrida["fin"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")  # con zona horaria: la web la pasa a hora local
    # Avisos que van y ya cerraron: salen de la web y en la planilla quedan «Cerrado dd/mm».
    from . import vigencia
    rev = vigencia.revisar(vigencia.publicados())
    corrida["vigencia"] = {"cerrados": len(rev["cerrados"]), "abiertos": rev["abiertos"], "sin_dato": rev["sin_dato"]}
    if rev["cerrados"]:
        corrida["vigencia"]["planilla"] = sheets.marcar_cerrados(rev["cerrados"], ahora.strftime("%d/%m"))
    print(f"Vigencia: {corrida['vigencia']}")
    vigentes = store.guardar_web([registro_web(a, e, orden, ahora) for a, e in pares], corrida, set(rev["cerrados"]))
    # Detalle privado, cifrado con RADAR_WEB_PASSWORD (la web lo descifra en el navegador).
    estado = store.guardar_detalle({a.url: registro_detalle(a, e) for a, e in pares}, vigentes,
                                   os.environ.get("RADAR_WEB_PASSWORD", ""), sheets.config_web())
    corrida["detalle_web"] = estado
    # Texto completo de los que van (cifrado): la web lo usa para preparar la postulación.
    corrida["textos_web"] = store.guardar_textos({a.url: registro_texto(a) for a, e in pares if e.veredicto == VA},
                                                 vigentes, os.environ.get("RADAR_WEB_PASSWORD", ""))
    # Avisos que van y quedaron sin texto (cargados antes, o que no se pudieron abrir): se reintentan.
    from . import rellenar_textos
    corrida["textos_rellenados"] = rellenar_textos.completar(os.environ.get("RADAR_WEB_PASSWORD", ""), tope=150)
    store.guardar_corrida(corrida)
    print(f"Detalle de la web: {estado}. Textos rellenados: {corrida['textos_rellenados']}")

    print("\nResumen por portal:")
    for nombre, info in corrida["portales"].items():
        extra = " — BLOQUEADO" if info.get("bloqueado") else ""
        print(f"  {nombre}: {info.get('estado')} ({info.get('encontrados', 0)} traídos){extra}")
    return corrida


def _ts(iso: str | None) -> float:
    try:
        return dt.datetime.fromisoformat(iso).timestamp() if iso else 0.0
    except ValueError:
        return 0.0


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - que el log del workflow muestre el traceback completo
        traceback.print_exc()
        raise
