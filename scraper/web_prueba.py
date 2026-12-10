"""Arma una copia local de la web (con el detalle cifrado) a partir de una corrida en modo prueba.

    python -m scraper.main --prueba                 # deja salida/evaluaciones.json
    RADAR_WEB_PASSWORD=... python -m scraper.web_prueba salida/evaluaciones.json /tmp/web
    python -m http.server 8000 --directory /tmp/web

No toca data/ ni docs/. Re-evalúa los avisos guardados con las reglas y el perfil actuales.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import shutil
import sys

from . import cifrado, config
from . import perfil as perfil_mod
from .alertas import Alertas
from .almacenamiento import DOCS
from .evaluador import VA, Evaluador
from .modelo import Aviso
from .salida import registro_detalle, registro_texto, registro_web


def main(argv: list[str]) -> None:
    origen, destino = pathlib.Path(argv[0]), pathlib.Path(argv[1])
    contrasena = os.environ.get("RADAR_WEB_PASSWORD", "")
    if not contrasena:
        sys.exit("Falta RADAR_WEB_PASSWORD en el entorno.")
    corrida = json.loads(argv[2]) if len(argv) > 2 else {}

    reglas = config.reglas()
    perfil, _ = perfil_mod.cargar()
    ev, al = Evaluador(reglas, perfil), Alertas(reglas, perfil)
    orden = perfil.get("orden_area") or {}
    ahora = dt.datetime.now()

    pares = []
    for x in json.loads(origen.read_text(encoding="utf-8")):
        datos = {k: v for k, v in x.items() if k in Aviso.__dataclass_fields__}
        a = Aviso(**datos)
        from .ubicacion import validar
        validar(a)
        e = ev.evaluar(a)
        e.alertas = al.calcular(a, e)
        pares.append((a, e))
    from . import evaluador_ia
    evaluador_ia.revisar(pares, perfil, {})   # sin GEMINI_API_KEY: los VA quedan AMARILLO

    publicos = [registro_web(a, e, orden, ahora) for a, e in pares]
    publicos.sort(key=lambda r: (r["veredicto"] != VA, r["prioridad"], r["orden_area"], -(_ts(r["fecha"]))))
    detalle = {a.url: registro_detalle(a, e) for a, e in pares}

    destino.mkdir(parents=True, exist_ok=True)
    shutil.copy(DOCS / "index.html", destino / "index.html")
    (destino / "avisos.json").write_text(json.dumps(publicos, ensure_ascii=False), encoding="utf-8")
    from .sheets import config_web
    app = config_web()   # en la prueba, SHEETS_WEBAPP_URL puede apuntar a un servidor local falso
    if not app and os.environ.get("SHEETS_WEBAPP_URL", "").startswith("http://localhost"):
        app = {"url": os.environ["SHEETS_WEBAPP_URL"], "token": os.environ.get("SHEETS_WEBAPP_TOKEN", "")}
    (destino / "detalle.json").write_text(
        json.dumps(cifrado.cifrar({"avisos": detalle, "app": app}, contrasena)), encoding="utf-8")
    textos = {a.url: registro_texto(a) for a, e in pares if e.veredicto == VA}
    (destino / "textos.json").write_text(json.dumps(cifrado.cifrar(textos, contrasena)), encoding="utf-8")
    corrida.setdefault("fin", ahora.isoformat(timespec="seconds"))
    (destino / "ultima_corrida.json").write_text(json.dumps(corrida, ensure_ascii=False), encoding="utf-8")
    van = sum(r["veredicto"] == VA for r in publicos)
    print(f"Web de prueba en {destino}: {len(publicos)} avisos ({van} van).")


def _ts(iso):
    try:
        return dt.datetime.fromisoformat(iso).timestamp() if iso else 0.0
    except ValueError:
        return 0.0


if __name__ == "__main__":
    main(sys.argv[1:])
