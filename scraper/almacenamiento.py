"""Lectura/escritura de archivos.

Se suben al repo (públicos, SIN motivos/huecos/CV):
  data/historial.json      link -> {fecha, clave, portal}: avisos ya evaluados (no se repiten)
  data/pendientes.json     avisos de LinkedIn listados pero todavía sin abrir
  docs/avisos.json         lo que muestra la web: puesto, empresa, zona, veredicto y link
  docs/ultima_corrida.json log de la corrida
  docs/detalle.json        motivo, huecos, CV, alertas, semáforo y sueldo de cada aviso,
                           CIFRADO con la contraseña RADAR_WEB_PASSWORD (ver scraper/cifrado.py)
  docs/textos.json         texto completo de los avisos que VAN (para preparar la postulación),
                           CIFRADO igual; la web lo baja sólo al tocar «Preparar postulación»

NO se suben (salida/ está en .gitignore):
  salida/radar.csv         mismas columnas que la planilla, con motivo, huecos y CV
  salida/evaluaciones.json detalle completo de la última corrida
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parent.parent
DATA = RAIZ / "data"
DOCS = RAIZ / "docs"
SALIDA = RAIZ / "salida"

RETENCION_HISTORIAL_DIAS = 90   # cuánto recordamos un aviso evaluado para no repetirlo
RETENCION_WEB_DIAS = 14         # cuánto queda un aviso en la web
RETENCION_PENDIENTES_DIAS = 7   # un aviso de LinkedIn sin abrir se abandona después de esto


def _leer(p: pathlib.Path, default):
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            return default
    return default


def _escribir(p: pathlib.Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _corte(dias: int) -> str:
    return (dt.datetime.now() - dt.timedelta(days=dias)).isoformat()


# ── historial ──
def cargar_historial() -> dict:
    return _leer(DATA / "historial.json", {})


def guardar_historial(h: dict) -> None:
    corte = _corte(RETENCION_HISTORIAL_DIAS)
    _escribir(DATA / "historial.json", {k: v for k, v in h.items() if v.get("fecha", "") >= corte})


# ── pendientes (LinkedIn) ──
def cargar_pendientes() -> list[dict]:
    corte = _corte(RETENCION_PENDIENTES_DIAS)
    return [p for p in _leer(DATA / "pendientes.json", []) if p.get("capturado", "") >= corte]


def guardar_pendientes(pendientes: list[dict]) -> None:
    _escribir(DATA / "pendientes.json", pendientes)


# ── web pública ──
def guardar_web(nuevos: list[dict], corrida: dict, cerrados: set[str] | None = None) -> set[str]:
    """Escribe la lista pública (sin los avisos cerrados). Devuelve los links que quedan publicados."""
    corte = _corte(RETENCION_WEB_DIAS)
    cerrados = cerrados or set()
    previos = [a for a in _leer(DOCS / "avisos.json", []) if "veredicto" in a]
    links = {a["link"] for a in nuevos}
    todos = [a for a in nuevos if a["link"] not in cerrados] + [
        a for a in previos if a["link"] not in links and a["link"] not in cerrados and a.get("evaluado", "") >= corte]
    todos.sort(key=lambda a: (a["veredicto"] != "VA", a["prioridad"], a.get("orden_area", 9),
                              _neg(a.get("fecha") or a.get("evaluado") or "")))
    _escribir(DOCS / "avisos.json", todos)
    _escribir(DOCS / "ultima_corrida.json", corrida)
    return {a["link"] for a in todos}


def guardar_corrida(corrida: dict) -> None:
    _escribir(DOCS / "ultima_corrida.json", corrida)


def guardar_detalle(nuevos: dict[str, dict], vigentes: set[str], contrasena: str,
                    app: dict | None = None) -> str:
    """Suma el detalle nuevo al publicado (descifrándolo), deja sólo los links vigentes y lo cifra.

    El sobre cifrado tiene la forma {"avisos": {link: detalle}, "app": {...}}. "app" lleva la
    URL de la aplicación web de Apps Script y el token de la web (para marcar «visto» y leer
    los estados): por eso va adentro del cifrado y nunca en texto plano.
    Devuelve un texto corto para el log. Sin contraseña no escribe nada."""
    from . import cifrado  # import tardío: la dependencia sólo hace falta si hay contraseña

    if not contrasena:
        return "sin contraseña (secret RADAR_WEB_PASSWORD): no se publica el detalle"
    previo: dict = {}
    estado = "ok"
    sobre = _leer(DOCS / "detalle.json", None)
    if sobre:
        try:
            previo = cifrado.descifrar(sobre, contrasena)
            if isinstance(previo, dict) and isinstance(previo.get("avisos"), dict):
                previo = previo["avisos"]           # formato nuevo
        except cifrado.ContrasenaIncorrecta:
            estado = "la contraseña cambió: se rehízo el detalle sólo con esta corrida"
        except (KeyError, ValueError):
            estado = "detalle anterior ilegible: se rehízo"
    avisos = {k: v for k, v in {**previo, **nuevos}.items() if k in vigentes}
    _escribir(DOCS / "detalle.json", cifrado.cifrar({"avisos": avisos, "app": app or {}}, contrasena))
    return f"{estado} ({len(avisos)} avisos{', con conexión a la planilla' if app else ''})"


def guardar_textos(nuevos: dict[str, str], vigentes: set[str], contrasena: str) -> str:
    """Igual que guardar_detalle, para el texto completo de los avisos que van. Sin contraseña no escribe."""
    from . import cifrado

    if not contrasena:
        return "sin contraseña: no se publican los textos"
    previo: dict = {}
    sobre = _leer(DOCS / "textos.json", None)
    if sobre:
        try:
            previo = cifrado.descifrar(sobre, contrasena)
        except (cifrado.ContrasenaIncorrecta, KeyError, ValueError):
            previo = {}
    textos = {k: v for k, v in {**(previo if isinstance(previo, dict) else {}), **nuevos}.items() if k in vigentes and v}
    _escribir(DOCS / "textos.json", cifrado.cifrar(textos, contrasena))
    return f"ok ({len(textos)} avisos)"


def _neg(s: str) -> str:
    # ordena fechas ISO de más nueva a más vieja dentro de un sort ascendente
    return "".join(chr(0x10FFFF - ord(c)) for c in s)


# ── salida privada ──
def guardar_salida_local(filas: list[list[str]], encabezado: list[str], detalle: list[dict]) -> pathlib.Path:
    SALIDA.mkdir(parents=True, exist_ok=True)
    csv_path = SALIDA / "radar.csv"
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(encabezado)
        w.writerows(filas)
    _escribir(SALIDA / "evaluaciones.json", detalle)
    return csv_path
