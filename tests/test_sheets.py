"""Cliente de la aplicación web de Apps Script, contra un servidor local que imita a Google
(POST /exec -> 302 -> GET con el resultado)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from scraper import sheets

TOKEN = "token-de-prueba"


class _Falso(BaseHTTPRequestHandler):
    resultado = b""
    recibido: dict = {}

    def do_POST(self):  # noqa: N802
        cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Falso.recibido = cuerpo
        if cuerpo.get("token") != TOKEN:
            _Falso.resultado = json.dumps({"ok": False, "error": "token inválido"}).encode()
        else:
            _Falso.resultado = json.dumps({"ok": True, "agregadas": len(cuerpo["filas"]), "repetidas": 0}).encode()
        self.send_response(302)
        self.send_header("Location", "/echo")
        self.end_headers()

    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()
        self.wfile.write(_Falso.resultado if self.path == "/echo" else b"<html>login</html>")

    def log_message(self, *a):
        pass


@pytest.fixture
def servidor(monkeypatch):
    # El servidor es local: que urllib no lo mande por un proxy del entorno.
    for var in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    srv = HTTPServer(("127.0.0.1", 0), _Falso)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture
def https_local(monkeypatch):
    # El cliente exige https; para el test se deja pasar http local.
    real = sheets.escribir

    def escribir(filas):
        import os
        url = os.environ["SHEETS_WEBAPP_URL"]
        os.environ["SHEETS_WEBAPP_URL"] = "https://x"  # pasa el chequeo
        try:
            monkeypatch.setattr(sheets, "_post", lambda _u, c, _p=sheets._post: _p(url, c))
            return real(filas)
        finally:
            os.environ["SHEETS_WEBAPP_URL"] = url
    return escribir


FILAS = [["30/11/2026", "Analista de Marketing", "X", "CABA", "Bumeran", "https://a", "VERDE", "ok", "Va", "Marketing"]]


def test_sin_secrets_no_escribe(monkeypatch):
    monkeypatch.delenv("SHEETS_WEBAPP_URL", raising=False)
    monkeypatch.delenv("SHEETS_WEBAPP_TOKEN", raising=False)
    with pytest.raises(sheets.SheetsNoConfigurado):
        sheets.escribir(FILAS)


def test_escribe_siguiendo_el_redirect(servidor, https_local, monkeypatch):
    monkeypatch.setenv("SHEETS_WEBAPP_URL", servidor + "/exec")
    monkeypatch.setenv("SHEETS_WEBAPP_TOKEN", TOKEN)
    assert https_local(FILAS) == 1
    assert _Falso.recibido["filas"] == FILAS


def test_token_incorrecto_es_error(servidor, https_local, monkeypatch):
    monkeypatch.setenv("SHEETS_WEBAPP_URL", servidor + "/exec")
    monkeypatch.setenv("SHEETS_WEBAPP_TOKEN", "otro")
    with pytest.raises(sheets.SheetsError, match="token inválido"):
        https_local(FILAS)


def test_rechaza_url_sin_https(monkeypatch):
    monkeypatch.setenv("SHEETS_WEBAPP_URL", "http://ejemplo")
    monkeypatch.setenv("SHEETS_WEBAPP_TOKEN", TOKEN)
    with pytest.raises(sheets.SheetsError):
        sheets.escribir(FILAS)
