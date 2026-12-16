"""¿Siguen abiertos los avisos que van? Los cerrados salen de la web y en la planilla quedan «Cerrado dd/mm».

Sólo se da por cerrado un aviso cuando el portal lo dice (404/410, la página de «ya no está
disponible», LinkedIn «ya no acepta solicitudes»). Si no se puede leer (bloqueo, error, timeout)
queda como está: es preferible mostrar uno cerrado que esconder uno abierto.
"""
from __future__ import annotations

import random
import re
import time

from . import almacenamiento as store
from .http import RespuestaBloqueada, crear_sesion, get
from .portales.base import PortalError

TOPE_LINKEDIN = 30          # LinkedIn bloquea si se le piden muchos seguidos: se rotan entre días

_CERRADO_TXT = re.compile(
    r"ya no est[aá] disponible|empleo no encontrado|oferta (ya )?no (est[aá] )?disponible|"
    r"(oferta|aviso|b[uú]squeda) (ha )?(finalizad|expirad|cerrad|caducad)|ya no se aceptan (solicitudes|postulaciones)|"
    r"no longer (available|accepting applications)|this job (is|has been) (closed|filled|expired)|job (has )?expired",
    re.I)


def parece_cerrado(html: str) -> bool:
    """¿La página del aviso dice que ya no está disponible / venció?"""
    return bool(_CERRADO_TXT.search(_visible(html)))


_SCRIPTS = re.compile(r"<(script|style|template|noscript)\b[^>]*>.*?</\1\s*>", re.I | re.S)


def _visible(html: str) -> str:
    """El texto sin <script>/<style>: algunas páginas (WeRemoto, Next.js) traen escondido el cartel
    de "ya no está disponible" en un script aunque el aviso esté abierto."""
    return _SCRIPTS.sub(" ", html or "")


def _por_texto(r) -> bool | None:
    if r.status_code in (404, 410):
        return False
    if r.status_code != 200:
        return None
    return not parece_cerrado(r.text or "")


def esta_abierto(link: str, portal: str, ctx: dict) -> bool | None:
    """True abierto · False cerrado · None no se pudo saber."""
    try:
        if m := re.search(r"(bumeran|zonajobs)\.com\.ar/.*?(\d{6,})\.html", link):
            sesion = ctx.setdefault("bumeran", None)
            if sesion is None:
                from .portales.bumeran import Bumeran
                sesion = ctx["bumeran"] = Bumeran().s
            codigos = []
            for host in ("https://www.bumeran.com.ar", "https://www.zonajobs.com.ar"):
                r = get(sesion, host + "/api/candidates/fichaAvisoNormalizada/" + m.group(2))
                if r.status_code == 200 and ((r.json() or {}).get("aviso") or {}).get("descripcion"):
                    return True
                codigos.append(r.status_code)
            return False if all(c in (404, 410) for c in codigos) else None
        if m := re.search(r"linkedin\.com/jobs/view/(?:[^/?#]*-)?(\d{6,})", link):
            li = ctx.get("linkedin")
            if li is None:
                from .portales.linkedin import LinkedIn
                li = ctx["linkedin"] = LinkedIn()
            if li.bloqueado or ctx.get("li_n", 0) >= TOPE_LINKEDIN:
                return None
            ctx["li_n"] = ctx.get("li_n", 0) + 1
            from .portales.linkedin import DETALLE
            r = li._get(DETALLE.format(id=m.group(1)))
            time.sleep(random.uniform(3, 6))
            return _por_texto(r)
        s = ctx.setdefault("sesion", crear_sesion())
        r = get(s, link)
        if "computrabajo" in link and r.status_code == 200 and "oferta-de-trabajo" not in str(r.url):
            return False                                   # redirigió al listado: la oferta ya no existe
        return _por_texto(r)
    except (PortalError, RespuestaBloqueada):
        return None
    except Exception as e:  # noqa: BLE001 - un aviso que falla no corta el resto
        print(f"[warn] vigencia {link[:80]}: {e}")
        return None


def revisar(publicados: list[dict], pausa: float = 0.6) -> dict:
    """Revisa los que van. Devuelve {"cerrados": [links], "abiertos": n, "sin_dato": n}."""
    va = [a for a in publicados if a.get("veredicto") == "VA"]
    random.shuffle(va)                                      # así LinkedIn rota entre corridas
    ctx: dict = {}
    res = {"cerrados": [], "abiertos": 0, "sin_dato": 0}
    for a in va:
        estado = esta_abierto(a["link"], a.get("portal", ""), ctx)
        if estado is False:
            res["cerrados"].append(a["link"])
        elif estado:
            res["abiertos"] += 1
        else:
            res["sin_dato"] += 1
        if "linkedin" not in a["link"]:
            time.sleep(pausa)
    return res


def publicados() -> list[dict]:
    return [a for a in store._leer(store.DOCS / "avisos.json", []) if "veredicto" in a]
