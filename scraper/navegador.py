"""Lectura con navegador headless (Chromium vía Playwright), para los portales que
bloquean la lectura directa.

Expone una "sesión" con la misma forma que la de curl_cffi (`.get()` devuelve algo con
`status_code`, `text`, `url` y `.json()`), así los portales no cambian: sólo cambia
de dónde sale la sesión (ver http.crear_sesion y la clave `lectura` de busquedas.yml).

Es un navegador común: no resuelve captchas ni se hace pasar por otra cosa. Si el
portal pide verificación, el pedido falla y el portal queda como fallido en el resumen.

En GitHub Actions el navegador se instala con `python -m playwright install --with-deps chromium`.
Para usar un Chromium ya instalado: variable PLAYWRIGHT_CHROMIUM_PATH.
"""
from __future__ import annotations

import json
import os
import urllib.parse

ESPERA_DESAFIO_MS = 15000      # una página de "un momento…" se resuelve sola en un navegador común
_DESAFIO = ("just a moment", "un momento", "attention required")


class Respuesta:
    def __init__(self, status_code: int, text: str, url: str) -> None:
        self.status_code = status_code
        self.text = text
        self.url = url

    def json(self):
        t = self.text.strip()
        if t.startswith("<"):                     # Chromium envuelve el JSON en <pre>
            from bs4 import BeautifulSoup
            t = BeautifulSoup(t, "lxml").get_text()
        return json.loads(t)


class SesionNavegador:
    """Se abre al primer pedido y se cierra con .close() (o al terminar el proceso)."""

    def __init__(self, timeout: int = 45) -> None:
        self.headers: dict[str, str] = {"Accept-Language": "es-AR,es;q=0.9,en;q=0.5"}
        self.timeout_ms = timeout * 1000
        self._pw = self._browser = self._page = None

    def _abrir(self):
        if self._page is not None:
            return self._page
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        opciones: dict = {"headless": True}
        if ruta := os.environ.get("PLAYWRIGHT_CHROMIUM_PATH"):
            opciones["executable_path"] = ruta
        if proxy := (os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")):
            opciones["proxy"] = {"server": proxy}
        self._browser = self._pw.chromium.launch(**opciones)
        ctx = self._browser.new_context(locale="es-AR", extra_http_headers={
            k: v for k, v in self.headers.items() if k.lower() in ("accept-language", "referer")})
        self._page = ctx.new_page()
        return self._page

    def get(self, url: str, params: dict | None = None, **_kw) -> Respuesta:
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        page = self._abrir()
        r = page.goto(url, timeout=self.timeout_ms, wait_until="domcontentloaded")
        status = r.status if r else 0
        try:
            if any(m in (page.title() or "").lower() for m in _DESAFIO):
                page.wait_for_function(
                    "() => !/just a moment|un momento|attention required/i.test(document.title)",
                    timeout=ESPERA_DESAFIO_MS)
                status = 200
        except Exception:  # noqa: BLE001 - no se resolvió: queda el status original
            pass
        try:
            texto = page.content()
        except Exception:  # noqa: BLE001
            texto = r.text() if r else ""
        return Respuesta(status, texto, page.url)

    def post(self, *_a, **_kw):
        raise NotImplementedError("el modo navegador sólo lee páginas (GET)")

    def close(self) -> None:
        for cerrar in (getattr(self._browser, "close", None), getattr(self._pw, "stop", None)):
            try:
                if cerrar:
                    cerrar()
            except Exception:  # noqa: BLE001
                pass
        self._pw = self._browser = self._page = None
