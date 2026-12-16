"""Rutina final. Se ejecuta con:  python -m scraper.consolidar

Para cada persona activa:
  1. Junta TODO lo que haya en su bandeja (data/bandeja/<persona>/): lo de hoy y lo que
     llegó tarde de días anteriores (un portal que terminó después de esta rutina entra
     en el resumen del día siguiente).
  2. Saca duplicados por empresa + puesto normalizados (no por link: los portales
     republican el mismo aviso con otro link), entre portales y contra lo ya mandado.
  3. Aplica los filtros del perfil -> estado «nueva» o «descartada» (con el motivo como
     nota en la celda). Sueldo: el del aviso o «no indica remuneración», nunca inventado.
  4. Escribe la pestaña de la persona en la planilla de Google Sheets.
  5. (radar_legado) Manda las nuevas al Radar de siempre: hoja «Radar», web, Gemini.
  6. Un solo resumen por mail: nuevas, de qué portales, top 5 variado, y qué portal
     falló, trajo 0 o no llegó. Si no hay nada nuevo y ningún portal falló, no manda nada.

Si la planilla o el mail fallan, sale con error (el workflow queda en rojo y GitHub avisa)
y la bandeja NO se borra: se reintenta en la próxima corrida.

Opciones:
  --persona yo     sólo esa persona
  --prueba         lee salida/bandeja, no escribe la planilla ni manda el mail: imprime todo
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import traceback

from . import bandeja, config, sheets
from . import personas as P
from .modelo import Aviso
from .rutina_portal import NOMBRE, ZONA, hoy

_MODALIDAD = {"remoto": "Remoto", "presencial": "Presencial", "hibrido": "Híbrido"}
FALLA = "falló"


def _aviso(d: dict) -> Aviso:
    return Aviso(**{k: v for k, v in d.items() if k in Aviso.__dataclass_fields__})


def _fecha_aviso(a: Aviso) -> str:
    return a.fecha_publicacion or a.capturado or ""


def preparar(persona: P.Persona, archivos: list[tuple], vistos: dict) -> tuple[list[dict], dict]:
    """Ofertas de la bandeja ya deduplicadas y filtradas. Devuelve (ofertas, contadores)."""
    cont = {"leidas": 0, "duplicadas": 0, "ya_mandadas": 0}
    ofertas: list[dict] = []
    por_clave: dict[str, dict] = {}
    for _, d in archivos:
        for ad in d.get("avisos") or []:
            a = _aviso(ad)
            cont["leidas"] += 1
            k = bandeja.clave(a.empresa, a.titulo)
            if k in vistos:
                cont["ya_mandadas"] += 1
                continue
            if k in por_clave:
                cont["duplicadas"] += 1
                previa = por_clave[k]
                previa["tambien_en"].add(a.portal)
                continue
            zona, prioridad = persona.zona(a)
            sueldo = P.sueldo(a)
            sabados = P.pide_sabados(a)
            motivo = persona.motivo_descarte(a, zona, sabados, sueldo)
            o = {"aviso": a, "clave": k, "zona": zona, "prioridad": prioridad, "sueldo": sueldo,
                 "area": persona.area(a.titulo),
                 "sabados": sabados, "motivo": motivo, "estado": P.DESCARTADA if motivo else P.NUEVA,
                 "tambien_en": set()}
            por_clave[k] = o
            ofertas.append(o)
    # nuevas primero; después los roles principales antes que los secundarios (deportes, prensa…);
    # dentro, por zona (en el orden del perfil) y de la más nueva a la más vieja
    ofertas.sort(key=lambda o: (o["estado"] != P.NUEVA, o["area"], o["prioridad"], _neg(_fecha_aviso(o["aviso"]))))
    return ofertas, cont


def _neg(s: str) -> str:
    return "".join(chr(0x10FFFF - ord(c)) for c in s)


def fila(o: dict, fecha: dt.date) -> list:
    a: Aviso = o["aviso"]
    zona = o["zona"] if not a.ubicacion or o["zona"] in (P.SIN_ZONA,) else f"{o['zona']} · {a.ubicacion}"
    return [
        fecha.strftime("%d/%m/%Y"),
        a.titulo,
        a.empresa or "Confidencial",
        zona,
        _MODALIDAD.get(a.modalidad or "", "no indica"),
        o["sueldo"] or P.SIN_SUELDO,
        bool(o["sabados"]),
        NOMBRE.get(a.portal, a.portal),
        a.url,
        o["estado"],
    ]


def top_variado(nuevas: list[dict], n: int = 5) -> list[dict]:
    """Las mejores n, turnándose entre portales (no todas del mismo). Primero los roles
    principales; los secundarios (deportes, prensa, eventos…) sólo si no alcanzan."""
    principales = [o for o in nuevas if not o.get("area")]
    top = _turnos(principales, n)
    if len(top) < n:
        top += _turnos([o for o in nuevas if o.get("area")], n - len(top))
    return top


def _turnos(nuevas: list[dict], n: int) -> list[dict]:
    por_portal: dict[str, list[dict]] = {}
    for o in nuevas:                                   # ya vienen ordenadas
        por_portal.setdefault(o["aviso"].portal, []).append(o)
    colas = sorted(por_portal.values(), key=lambda l: nuevas.index(l[0]))
    out: list[dict] = []
    while len(out) < n and any(colas):
        for c in colas:
            if c and len(out) < n:
                out.append(c.pop(0))
    return out


def estado_portales(archivos: list[tuple], esperados: list[str], fecha: dt.date) -> list[dict]:
    """Una línea por portal: los de hoy, los que no llegaron y los que llegaron tarde."""
    hoy_iso = fecha.isoformat()
    filas = []
    llegaron = set()
    for _, d in archivos:
        portal = d.get("portal", "?")
        tarde = d.get("fecha") != hoy_iso
        if not tarde:
            llegaron.add(portal)
        filas.append({"portal": portal, "fecha": d.get("fecha"), "tarde": tarde, "estado": d.get("estado"),
                      "encontrados": d.get("encontrados", 0), "entregados": d.get("entregados", 0),
                      "errores": d.get("errores") or [], "lectura": d.get("lectura"),
                      "vencidos": d.get("link_vencido_o_404", 0), "sin_verificar": d.get("link_sin_verificar", 0),
                      "nota": d.get("nota")})
    for portal in esperados:
        if portal not in llegaron:
            filas.append({"portal": portal, "fecha": hoy_iso, "tarde": False, "estado": "no llegó",
                          "encontrados": 0, "entregados": 0, "errores": [], "lectura": None,
                          "vencidos": 0, "sin_verificar": 0})
    orden = {p: i for i, p in enumerate(esperados)}
    filas.sort(key=lambda f: (f["tarde"], orden.get(f["portal"], 99), f["fecha"] or ""))
    return filas


def hubo_falla(est: list[dict]) -> bool:
    return any(f["estado"] in ("error", "parcial", "no llegó") for f in est)


def armar_resumen(persona: P.Persona, fecha: dt.date, ofertas: list[dict], est: list[dict],
                  cont: dict, planilla: str, legado: str | None) -> tuple[str, str]:
    nuevas = [o for o in ofertas if o["estado"] == P.NUEVA]
    descartadas = [o for o in ofertas if o["estado"] == P.DESCARTADA]
    fallas = [f for f in est if f["estado"] in ("error", "parcial", "no llegó")]

    por_portal: dict[str, int] = {}
    for o in nuevas:
        n = NOMBRE.get(o["aviso"].portal, o["aviso"].portal)
        por_portal[n] = por_portal.get(n, 0) + 1

    asunto = f"Radar Laboral · {fecha.strftime('%d/%m')} · {len(nuevas)} nueva{'s' if len(nuevas) != 1 else ''}"
    if fallas:
        asunto += f" · {len(fallas)} portal{'es' if len(fallas) != 1 else ''} con problemas"

    L = [f"Radar Laboral — {persona.id} — {fecha.strftime('%d/%m/%Y')}", ""]
    if nuevas:
        L.append(f"Ofertas nuevas: {len(nuevas)}  ("
                 + ", ".join(f"{p} {n}" for p, n in sorted(por_portal.items(), key=lambda x: -x[1])) + ")")
    else:
        L.append("Ofertas nuevas: 0")
    if descartadas:
        motivos: dict[str, int] = {}
        for o in descartadas:
            motivos[o["motivo"]] = motivos.get(o["motivo"], 0) + 1
        L.append(f"Descartadas: {len(descartadas)}  ("
                 + ", ".join(f"{m}: {n}" for m, n in sorted(motivos.items(), key=lambda x: -x[1])[:6]) + ")")
    if cont.get("duplicadas") or cont.get("ya_mandadas"):
        L.append(f"Repetidas que no se volvieron a mandar: {cont['duplicadas']} entre portales, "
                 f"{cont['ya_mandadas']} ya mandadas antes")

    if nuevas:
        L += ["", "TOP 5"]
        for i, o in enumerate(top_variado(nuevas), 1):
            a: Aviso = o["aviso"]
            modalidad = _MODALIDAD.get(a.modalidad or "", "")
            datos = [o["zona"], "" if modalidad == o["zona"] else modalidad, o["sueldo"] or P.SIN_SUELDO,
                     "pide sábados" if o["sabados"] else "", NOMBRE.get(a.portal, a.portal)]
            L.append(f"{i}. {a.titulo} — {a.empresa or 'Confidencial'}")
            L.append("   " + " · ".join(x for x in datos if x))
            L.append("   " + a.url)

    L += ["", "PORTALES"]
    for f in est:
        nombre = NOMBRE.get(f["portal"], f["portal"])
        if f["tarde"]:
            nombre += f" (llegó tarde, del {dt.date.fromisoformat(f['fecha']).strftime('%d/%m')})"
        if f["estado"] == "no llegó":
            L.append(f"- {nombre}: NO LLEGÓ — la rutina falló o todavía no terminó (si llega, entra mañana)")
            continue
        n_nuevas = sum(1 for o in nuevas if o["aviso"].portal == f["portal"])
        if f["estado"] == "error":
            txt = "FALLÓ"
        elif f["estado"] == "parcial":
            txt = f"con errores — {f['encontrados']} leídos"
        elif not f["encontrados"]:
            txt = "trajo 0"
        else:
            txt = f"{f['encontrados']} leídos, {f['entregados']} para revisar"
        if f["estado"] != "error" and not f["tarde"]:
            txt += f", {n_nuevas} nueva{'s' if n_nuevas != 1 else ''}"
        if f["lectura"] == "navegador":
            txt += " (con navegador)"
        if f["vencidos"]:
            txt += f", {f['vencidos']} con link vencido o 404 (no entran)"
        if f["sin_verificar"]:
            txt += f", {f['sin_verificar']} sin poder verificar el link"
        L.append(f"- {nombre}: {txt}")
        for e in ([f["nota"]] if f.get("nota") else []) + f["errores"][:3]:
            L.append(f"    · {e}")

    L += ["", f"Planilla: {planilla}"]
    if legado:
        L.append(f"Radar de siempre (hoja «Radar» y web): {legado}")
    return asunto, "\n".join(L) + "\n"


def procesar(persona: P.Persona, esperados: list[str], fecha: dt.date, prueba: bool) -> bool:
    """Devuelve True si todo salió bien (planilla y mail, si hacían falta)."""
    archivos = bandeja.pendientes_de_bandeja(persona.id)
    vistos = bandeja.cargar_vistos(persona.id)
    ofertas, cont = preparar(persona, archivos, vistos)
    est = estado_portales(archivos, esperados, fecha)
    nuevas = [o for o in ofertas if o["estado"] == P.NUEVA]
    todo_ok = True

    # ── planilla ──
    filas = [fila(o, fecha) for o in ofertas]
    notas = [f"Descartada: {o['motivo']}" if o["motivo"] else
             ("También en: " + ", ".join(NOMBRE.get(p, p) for p in sorted(o["tambien_en"])) if o["tambien_en"] else "")
             for o in ofertas]
    planilla_ok = False
    if prueba:
        planilla = f"modo prueba: no se escribió ({len(filas)} filas para «{persona.pestana}»)"
        planilla_ok = True
    elif not filas:
        planilla, planilla_ok = "sin filas nuevas", True
    else:
        try:
            n = sheets.escribir_ofertas(persona.pestana, filas, notas)
            planilla, planilla_ok = f"{n} filas agregadas en «{persona.pestana}»", True
        except sheets.SheetsNoConfigurado as e:
            planilla = f"NO SE ESCRIBIÓ: sin configurar ({e}). Se reintenta mañana."
        except Exception as e:  # noqa: BLE001
            planilla = f"NO SE ESCRIBIÓ: {str(e)[:200]}. Se reintenta mañana."
    todo_ok &= planilla_ok

    # ── radar de siempre (hoja Radar + web + Gemini) ──
    legado = None
    if persona.radar_legado and nuevas and planilla_ok and not prueba:
        try:
            from .main import evaluar_y_publicar
            ahora = dt.datetime.now()
            corrida = {"inicio": dt.datetime.now(ZONA).isoformat(timespec="seconds"),
                       "ventana_horas": int(config.busquedas().get("ventana_dias", 3)) * 24,
                       "terminos": persona.roles, "perfil": "secret",
                       "portales": {f["portal"]: {"estado": "error" if f["estado"] == "no llegó" else f["estado"],
                                                  "encontrados": f["encontrados"], "errores": f["errores"]}
                                    for f in est if not f["tarde"]}}
            r = evaluar_y_publicar([o["aviso"] for o in nuevas], corrida, ahora)
            legado = f"{r.get('evaluados', 0)} evaluados, {r.get('van', 0)} van ({(r.get('planilla') or {}).get('estado', '?')})"
        except Exception as e:  # noqa: BLE001 - no frena lo nuevo, pero se avisa
            traceback.print_exc()
            legado = f"FALLÓ: {str(e)[:200]}"

    asunto, cuerpo = armar_resumen(persona, fecha, ofertas, est, cont, planilla, legado)
    print("\n" + "═" * 60 + f"\n{asunto}\n" + "═" * 60 + "\n" + cuerpo)

    # ── resumen: sólo si hay algo nuevo o algo falló ──
    hay_que_mandar = bool(nuevas) or hubo_falla(est) or not planilla_ok or (legado or "").startswith("FALLÓ")
    if not hay_que_mandar:
        print("Nada nuevo y ningún portal falló: no se manda resumen.")
    elif prueba:
        print("(modo prueba: el resumen no se manda)")
    else:
        bandeja.guardar_resumen(persona.id, fecha, asunto + "\n\n" + cuerpo)
        try:
            sheets.enviar_resumen(asunto, cuerpo, persona.id)
            print("Resumen enviado por mail.")
        except Exception as e:  # noqa: BLE001
            todo_ok = False
            print(f"[ERROR] No se pudo mandar el resumen por mail: {e}")

    # ── cerrar: marcar lo mandado y vaciar la bandeja (sólo si la planilla quedó escrita) ──
    if planilla_ok and not prueba:
        ahora_iso = dt.datetime.now().isoformat(timespec="seconds")
        for o in ofertas:
            vistos[o["clave"]] = {"fecha": ahora_iso, "link": o["aviso"].url, "portal": o["aviso"].portal,
                                  "estado": o["estado"]}
        bandeja.guardar_vistos(persona.id, vistos)
        for p, _ in archivos:
            p.unlink(missing_ok=True)
    return todo_ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--persona")
    ap.add_argument("--prueba", action="store_true")
    args = ap.parse_args(argv)
    if args.prueba:
        bandeja.BANDEJA = bandeja.RAIZ / "salida" / "bandeja"
    activos = config.busquedas().get("portales") or {}
    esperados = [p for p in ("computrabajo", "bumeran", "zonajobs", "linkedin", "getonbrd", "weremoto", "indeed")
                 if activos.get(p)]
    fecha = hoy()
    ok = True
    for persona in P.activas():
        if args.persona and persona.id != args.persona:
            continue
        try:
            ok &= procesar(persona, esperados, fecha, args.prueba)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
