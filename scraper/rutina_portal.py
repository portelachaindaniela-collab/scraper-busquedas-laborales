"""Rutina de UN portal. Se ejecuta con:  python -m scraper.rutina_portal <portal>

Para cada persona activa (config/personas/*.yml):
  1. Busca cada uno de sus roles en el portal (avisos de los últimos `ventana_dias`).
  2. Se queda con los que tienen alguna de sus palabras clave en el título y que
     todavía no se le mandaron (data/vistos/<persona>.json).
  3. Abre cada aviso (descripción completa) y verifica que el link abra el aviso:
     los que dan 404 o dicen "ya no está disponible" se descartan.
  4. Deja todo en data/bandeja/<persona>/<fecha>_<portal>.json, con el estado del
     portal (ok / parcial / error) y sus errores. Aunque falle, el archivo se escribe:
     un portal que falla nunca falla en silencio.

No filtra por sueldo, sábados ni frases: eso lo hace la rutina final (consolidar),
así un cambio en el perfil se aplica sin volver a leer los portales.

Opciones:
  --persona yo     sólo esa persona
  --prueba         escribe en salida/bandeja (no en data/): para probar sin tocar el repo
"""
from __future__ import annotations

import argparse
import datetime as dt
import random
import sys
import time
import traceback
from zoneinfo import ZoneInfo

from . import bandeja, config, http
from . import personas as personas_mod
from .http import RespuestaBloqueada
from .modelo import Aviso
from .portales.base import PortalError

ZONA = ZoneInfo("America/Argentina/Buenos_Aires")
PORTALES = ["computrabajo", "bumeran", "zonajobs", "linkedin", "getonbrd", "weremoto", "indeed"]
NOMBRE = {"bumeran": "Bumeran", "zonajobs": "ZonaJobs", "computrabajo": "Computrabajo", "indeed": "Indeed",
          "getonbrd": "Get on Board", "weremoto": "WeRemoto", "linkedin": "LinkedIn"}


def hoy() -> dt.date:
    return dt.datetime.now(ZONA).date()


def _fabricar(portal: str, bq: dict, persona: personas_mod.Persona, modo: str):
    http.MODO = modo
    if portal == "bumeran":
        from .portales.bumeran import Bumeran
        return Bumeran()
    if portal == "zonajobs":
        from .portales.bumeran import ZonaJobs
        return ZonaJobs()
    if portal == "computrabajo":
        from .portales.computrabajo import Computrabajo
        return Computrabajo()
    if portal == "getonbrd":
        from .portales.getonbrd import GetOnBoard
        return GetOnBoard()
    if portal == "weremoto":
        from .portales.weremoto import Weremoto
        wr = bq.get("weremoto") or {}
        return Weremoto(wr.get("categorias"), persona.palabras_clave or wr.get("palabras_clave"))
    if portal == "linkedin":
        from .portales.linkedin import LinkedIn
        return LinkedIn()
    if portal == "indeed":
        from .portales.indeed import Indeed
        ind = bq.get("indeed") or {}
        return Indeed(ind.get("ubicaciones"), ind.get("incluir_remotos", True))
    raise ValueError(f"portal desconocido: {portal}")


def _es_bloqueo(e: Exception, inst) -> bool:
    txt = str(e).lower()
    return (getattr(inst, "bloqueado", False) or isinstance(e, RespuestaBloqueada)
            or any(m in txt for m in ("bloque", "cloudflare", "http 403", "http 429", "http 503", "verificaci")))


def _cerrar(inst) -> None:
    cerrar = getattr(getattr(inst, "s", None), "close", None)
    if cerrar:
        try:
            cerrar()
        except Exception:  # noqa: BLE001
            pass


def buscar(portal: str, persona: personas_mod.Persona, bq: dict, desde: dt.datetime, info: dict) -> list[Aviso]:
    modo = (bq.get("lectura") or {}).get(portal, "directa")
    inst = _fabricar(portal, bq, persona, "navegador" if modo == "navegador" else "directa")
    info["lectura"] = "navegador" if modo == "navegador" else "directa"
    vistos = bandeja.cargar_vistos(persona.id)
    ya_vistos = {bandeja.id_link(v.get("link")) for v in vistos.values()}

    crudos: list[Aviso] = []
    pendientes_roles = list(persona.roles)
    while pendientes_roles:
        termino = pendientes_roles[0]
        try:
            res = inst.buscar(termino, desde)
            crudos.extend(res)
            info["encontrados"] += len(res)
            print(f"[ok] {portal} / {termino}: {len(res)}")
            pendientes_roles.pop(0)
        except Exception as e:  # noqa: BLE001
            if modo == "auto" and info["lectura"] == "directa" and _es_bloqueo(e, inst):
                print(f"[auto] {portal} bloqueó la lectura directa ({e}): sigo con navegador.")
                info["nota"] = f"la lectura directa bloqueó ({str(e)[:100]}): se leyó con navegador"
                _cerrar(inst)
                inst = _fabricar(portal, bq, persona, "navegador")
                info["lectura"] = "navegador"
                continue                                  # reintenta el mismo rol con navegador
            info["errores"].append(f"{termino}: {str(e)[:200]}")
            print(f"[warn] {portal} / {termino}: {e}")
            pendientes_roles.pop(0)
            if getattr(inst, "bloqueado", False):
                info["errores"].append("el portal bloqueó: se cortó la búsqueda")
                break

    info["encontrados"] = len({a.url for a in crudos})     # únicos (un mismo aviso sale en varios roles)

    # LinkedIn: los que quedaron sin abrir la vez anterior
    if portal == "linkedin":
        for p in bandeja.cargar_pendientes(persona.id, portal):
            crudos.append(Aviso(**{k: v for k, v in p.items() if k in Aviso.__dataclass_fields__}))

    # filtro por título, ventana, duplicados de esta corrida y ya mandados
    candidatos: list[Aviso] = []
    links: set[str] = set()
    claves: set[str] = set()
    for a in crudos:
        k = bandeja.clave(a.empresa, a.titulo)
        if a.url in links or k in claves:
            continue
        links.add(a.url)
        claves.add(k)
        if not persona.titulo_relevante(a.titulo):
            info["fuera_de_tema"] += 1
            continue
        if bandeja.id_link(a.url) in ya_vistos or k in vistos:
            info["ya_mandados"] += 1
            continue
        if a.fecha_publicacion and portal != "linkedin":      # LinkedIn ya filtra por fecha en la búsqueda
            try:
                if dt.datetime.fromisoformat(a.fecha_publicacion) < desde:
                    info["viejos"] += 1
                    continue
            except ValueError:
                pass
        a.capturado = a.capturado or dt.datetime.now().isoformat(timespec="seconds")
        candidatos.append(a)

    # abrir cada aviso (descripción completa) y verificar el link
    def a_navegador(viejo):
        """Modo auto: si el portal bloquea también al abrir los avisos, se sigue con navegador."""
        if modo != "auto" or info["lectura"] != "directa":
            return None
        _cerrar(viejo)
        info["lectura"] = "navegador"
        info["nota"] = "la lectura directa bloqueó al abrir los avisos: se siguió con navegador"
        print(f"[auto] {portal} bloqueó al abrir avisos: sigo con navegador.")
        return _fabricar(portal, bq, persona, "navegador")

    listos, inst = _abrir_y_verificar(portal, inst, candidatos, bq, persona, info, a_navegador)
    _cerrar(inst)
    return listos


def _abrir_y_verificar(portal, inst, candidatos, bq, persona, info, a_navegador=None):
    from . import vigencia

    listos: list[Aviso] = []
    pendientes: list[Aviso] = []
    if portal == "linkedin":
        li = bq.get("linkedin") or {}
        tope = int(li.get("max_avisos_por_corrida", 60))
        pausa = li.get("pausa_segundos", [4, 8])
        candidatos.sort(key=lambda a: a.fecha_publicacion or a.capturado, reverse=True)
        abiertos = 0
        i = 0
        while i < len(candidatos):
            a = candidatos[i]
            if a.descripcion and a.vigente:
                listos.append(a)
                i += 1
                continue
            if abiertos >= tope:
                pendientes.extend(candidatos[i:])
                break
            try:
                abiertos += 1
                (listos if inst.abrir(a) or a.vigente is False else pendientes).append(a)
            except Exception as e:  # noqa: BLE001
                nuevo = a_navegador(inst) if a_navegador and _es_bloqueo(e, inst) else None
                if nuevo is not None:
                    inst = nuevo
                    abiertos -= 1
                    continue                                  # reintenta el mismo aviso con navegador
                info["errores"].append(f"abrir avisos: {str(e)[:150]}")
                pendientes.extend(candidatos[i:])
                break
            i += 1
            time.sleep(random.uniform(*pausa))
        info["sin_abrir_quedan_para_manana"] = len(pendientes)
        if not info.get("prueba"):
            bandeja.guardar_pendientes(persona.id, portal, [
                {k: v for k, v in a.to_dict().items() if k in Aviso.__dataclass_fields__} for a in pendientes])
    else:
        ctx: dict = {}
        if portal not in ("bumeran", "zonajobs"):
            ctx["sesion"] = inst.s
        for a in candidatos:
            if hasattr(inst, "abrir"):                         # Bumeran / ZonaJobs: la ficha del aviso
                try:
                    if inst.abrir(a):
                        a.vigente = True
                except Exception as e:  # noqa: BLE001
                    info.setdefault("errores_al_abrir", 0)
                    info["errores_al_abrir"] += 1
                time.sleep(random.uniform(0.3, 0.8))
            if a.vigente is None:
                a.vigente = vigencia.esta_abierto(a.url, portal, ctx)
                time.sleep(random.uniform(0.3, 0.7))
            listos.append(a)

    out = []
    for a in listos:
        if a.vigente is False:
            info["link_vencido_o_404"] += 1
            continue
        if a.vigente is None:
            info["link_sin_verificar"] += 1
        out.append(a)
    return out, inst



def correr(portal: str, solo_persona: str | None = None, prueba: bool = False) -> dict:
    bq = config.busquedas()
    if not (bq.get("portales") or {}).get(portal):
        print(f"{portal} está apagado en config/busquedas.yml: no se busca.")
        return {}
    if prueba:
        bandeja.BANDEJA = bandeja.RAIZ / "salida" / "bandeja"
    dias = int(bq.get("ventana_dias", 3))
    desde = dt.datetime.now() - dt.timedelta(days=dias)
    fecha = hoy()
    resultado = {}
    personas = [p for p in personas_mod.activas() if not solo_persona or p.id == solo_persona]
    if not personas:
        print("No hay personas activas en config/personas/.")
    for persona in personas:
        info = {"persona": persona.id, "portal": portal, "fecha": fecha.isoformat(),
                "inicio": dt.datetime.now(ZONA).isoformat(timespec="seconds"), "estado": "ok",
                "lectura": None, "encontrados": 0, "fuera_de_tema": 0, "ya_mandados": 0, "viejos": 0,
                "link_vencido_o_404": 0, "link_sin_verificar": 0, "errores": [], "prueba": prueba}
        avisos: list[Aviso] = []
        try:
            avisos = buscar(portal, persona, bq, desde, info)
        except Exception as e:  # noqa: BLE001 - se anota y el archivo se escribe igual
            traceback.print_exc()
            info["errores"].append(f"falla general: {str(e)[:300]}")
        info["entregados"] = len(avisos)
        if info["errores"]:
            info["estado"] = "error" if not avisos and not info["encontrados"] else "parcial"
        info["fin"] = dt.datetime.now(ZONA).isoformat(timespec="seconds")
        info.pop("prueba", None)
        p = bandeja.dejar(persona.id, portal, fecha, {**info, "avisos": [a.to_dict() for a in avisos]})
        print(f"\n{NOMBRE.get(portal, portal)} para {persona.id}: {info['estado']} — "
              f"{info['encontrados']} leídos, {len(avisos)} a la bandeja ({p.relative_to(bandeja.RAIZ)}).")
        if info["errores"]:
            print("  errores: " + " | ".join(info["errores"][:5]))
        resultado[persona.id] = info
    return resultado


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("portal", choices=PORTALES)
    ap.add_argument("--persona")
    ap.add_argument("--prueba", action="store_true")
    args = ap.parse_args(argv)
    correr(args.portal, args.persona, args.prueba)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        sys.exit(1)
