from __future__ import annotations

import re

from bs4 import BeautifulSoup


class PortalError(Exception):
    """Falla recuperable de un portal: se registra en el log y se sigue con los demás."""


_TAGS_HTML = re.compile(r"<[^>]+>")
_ESPACIOS = re.compile(r"[ \t\r\f\v\xa0]+")
_BLOQUES = ["p", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "ul", "ol", "section"]
_SALTOS = re.compile(r"\s*\n\s*")


def limpiar_html(html: str | None) -> str | None:
    """Texto plano del HTML. Conserva un salto de línea por bloque/ítem de lista:
    el evaluador lo usa para separar requisitos y responsabilidades."""
    if not html:
        return None
    try:
        soup = BeautifulSoup(html, "lxml")
        for br in soup.find_all("br"):
            br.replace_with("\n")
        for tag in soup.find_all(_BLOQUES):
            tag.insert_before("\n")
            tag.insert_after("\n")
        texto = soup.get_text("")
    except Exception:  # noqa: BLE001
        texto = _TAGS_HTML.sub("\n", html)
    texto = _ESPACIOS.sub(" ", texto)
    texto = _SALTOS.sub("\n", texto).strip()
    return texto or None
