"""Escritura en Google Sheets a través de una aplicación web de Apps Script.

No usa la Sheets API ni cuentas de servicio. El script (apps_script/Radar.gs)
vive en la planilla, corre con tu cuenta y agrega las filas al final de la
hoja "Radar" (la crea si no existe) sin repetir links.

Necesita dos secrets de GitHub:
  SHEETS_WEBAPP_URL    la URL de la aplicación web (termina en /exec)
  SHEETS_WEBAPP_TOKEN  el mismo texto que pusiste en RADAR_TOKEN dentro del script

Si falta alguno, se lanza SheetsNoConfigurado y la corrida sigue sin escribir.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

TIMEOUT = 90          # segundos
LOTE = 500            # filas por pedido (el script acepta hasta 2000)


class SheetsNoConfigurado(Exception):
    pass


class SheetsError(Exception):
    pass


def configurado() -> bool:
    return bool(os.environ.get("SHEETS_WEBAPP_URL", "").strip() and os.environ.get("SHEETS_WEBAPP_TOKEN", "").strip())


def escribir(filas: list[list[str]]) -> int:
    """Manda las filas a la aplicación web. Devuelve cuántas agregó (las repetidas se saltean)."""
    url = normalizar_url(os.environ.get("SHEETS_WEBAPP_URL", ""))
    token = os.environ.get("SHEETS_WEBAPP_TOKEN", "").strip().strip('"\'`')
    if not (url and token):
        raise SheetsNoConfigurado("faltan los secrets SHEETS_WEBAPP_URL y/o SHEETS_WEBAPP_TOKEN")
    if not url.startswith("https://"):
        raise SheetsError("SHEETS_WEBAPP_URL tiene que empezar con https://")

    agregadas = 0
    for i in range(0, len(filas), LOTE):
        resp = _post(url, {"token": token, "filas": filas[i:i + LOTE]})
        if not resp.get("ok"):
            raise SheetsError(f"la aplicación web respondió: {resp.get('error') or resp}")
        agregadas += int(resp.get("agregadas") or 0)
    return agregadas


def marcar_cerrados(links: list[str], fecha: str) -> dict:
    """Pone «Cerrado dd/mm» en las filas de Radar de esos links (si no estaban postuladas)."""
    url = normalizar_url(os.environ.get("SHEETS_WEBAPP_URL", ""))
    token = os.environ.get("SHEETS_WEBAPP_TOKEN", "").strip().strip('"\'`')
    if not (url and token and links):
        return {"ok": False, "error": "sin planilla o sin cerrados"}
    try:
        return _post(url, {"token": token, "accion": "actualizar",
                           "cambios": [{"link": l, "estado": f"Cerrado {fecha}"} for l in links]})
    except Exception as e:  # noqa: BLE001 - la planilla no debe tirar la corrida
        return {"ok": False, "error": str(e)[:200]}


def config_web() -> dict:
    """URL + token que usa la web (dentro del paquete cifrado) para marcar «visto» y leer estados.

    Usa SHEETS_WEBAPP_WEB_TOKEN si existe (recomendado: sólo puede marcar vistos y leer
    estados, no agregar filas); si no, el mismo SHEETS_WEBAPP_TOKEN. Vacío si falta algo."""
    url = normalizar_url(os.environ.get("SHEETS_WEBAPP_URL", ""))
    token = (os.environ.get("SHEETS_WEBAPP_WEB_TOKEN", "").strip()
             or os.environ.get("SHEETS_WEBAPP_TOKEN", "").strip()).strip('"\'`')
    return {"url": url, "token": token} if url.startswith("https://") and token else {}


def normalizar_url(valor: str) -> str:
    """Tolera lo que se suele pegar de más en el secret: espacios, comillas, "URL:",
    o sólo el ID de implementación (AKfy...) en lugar de la URL completa."""
    v = valor.strip().strip('"\'`<> ')
    if ":" in v and not v.lower().startswith("http"):
        v = v.split(":", 1)[1].strip().strip('"\'`<> ')      # "URL: https://..."
    i = v.find("https://")
    if i > 0:
        v = v[i:]
    if v and "/" not in v and v.startswith("AKfy"):
        v = f"https://script.google.com/macros/s/{v}/exec"   # pegaron el ID de implementación
    return v.split()[0] if v else v


def _post(url: str, cuerpo: dict) -> dict:
    datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
    pedido = urllib.request.Request(
        url, data=datos, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    # Apps Script responde al POST con un redirect (302) a script.googleusercontent.com,
    # donde está el resultado: urllib lo sigue con GET, que es lo que corresponde.
    try:
        with urllib.request.urlopen(pedido, timeout=TIMEOUT) as r:
            texto = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raise SheetsError(f"HTTP {e.code} al escribir en la planilla") from None
    except urllib.error.URLError as e:
        raise SheetsError(f"no se pudo conectar con la aplicación web: {e.reason}") from None
    try:
        return json.loads(texto)
    except ValueError:
        # Típico cuando la implementación no es "Cualquier persona": Google devuelve una página de login.
        raise SheetsError(
            "la aplicación web no devolvió JSON (¿está implementada con acceso «Cualquier persona»?)"
        ) from None


# ───────────── pestaña por persona y resumen diario (rutina final: scraper.consolidar) ─────────────

COLUMNAS_OFERTAS = ["Fecha", "Puesto", "Empresa", "Zona", "Modalidad", "Sueldo",
                    "Pide sábados", "Portal", "Link", "Estado"]


def _credenciales() -> tuple[str, str]:
    url = normalizar_url(os.environ.get("SHEETS_WEBAPP_URL", ""))
    token = os.environ.get("SHEETS_WEBAPP_TOKEN", "").strip().strip('"\'`')
    if not (url and token):
        raise SheetsNoConfigurado("faltan los secrets SHEETS_WEBAPP_URL y/o SHEETS_WEBAPP_TOKEN")
    if not url.startswith("https://"):
        raise SheetsError("SHEETS_WEBAPP_URL tiene que empezar con https://")
    return url, token


def escribir_ofertas(pestana: str, filas: list[list], notas: list[str] | None = None) -> int:
    """Agrega las filas (COLUMNAS_OFERTAS) al final de la pestaña de la persona (la crea si no está).
    `notas`: una por fila, va como nota en la celda Estado (p. ej. por qué se descartó).
    Devuelve cuántas agregó (un link que ya está en la pestaña no se repite)."""
    url, token = _credenciales()
    notas = notas or [""] * len(filas)
    agregadas = 0
    for i in range(0, len(filas), LOTE):
        resp = _post(url, {"token": token, "accion": "ofertas", "pestana": pestana,
                           "filas": filas[i:i + LOTE], "notas": notas[i:i + LOTE]})
        if not resp.get("ok"):
            raise SheetsError(f"la aplicación web respondió: {resp.get('error') or resp}")
        agregadas += int(resp.get("agregadas") or 0)
    return agregadas


def enviar_resumen(asunto: str, cuerpo: str, persona: str) -> dict:
    """Manda el resumen por mail desde la cuenta dueña de la planilla (Apps Script, MailApp: gratis).
    Va a esa misma cuenta, o al mail de la propiedad RESUMEN_MAIL_<PERSONA> del script si existe."""
    url, token = _credenciales()
    resp = _post(url, {"token": token, "accion": "resumen", "persona": persona,
                       "asunto": asunto, "cuerpo": cuerpo})
    if not resp.get("ok"):
        raise SheetsError(f"la aplicación web respondió: {resp.get('error') or resp}")
    return resp
