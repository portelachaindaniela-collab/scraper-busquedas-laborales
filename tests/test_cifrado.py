"""Cifrado del detalle publicado y su guardado acumulativo."""
from __future__ import annotations

import json

import pytest

from scraper import almacenamiento as store
from scraper import cifrado


def test_ida_y_vuelta():
    obj = {"https://a": {"motivo": "Va: ñandú", "huecos": [{"texto": "GA4", "tipo": "se valora"}]}}
    sobre = cifrado.cifrar(obj, "clave")
    assert "ñandú" not in json.dumps(sobre) and "GA4" not in json.dumps(sobre)
    assert cifrado.descifrar(sobre, "clave") == obj


def test_contrasena_incorrecta():
    with pytest.raises(cifrado.ContrasenaIncorrecta):
        cifrado.descifrar(cifrado.cifrar({"x": 1}, "buena"), "mala")


def test_guardar_detalle_acumula_y_poda(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DOCS", tmp_path)
    assert "sin contraseña" in store.guardar_detalle({"a": {}}, {"a"}, "")
    assert not (tmp_path / "detalle.json").exists()

    store.guardar_detalle({"a": {"m": 1}, "b": {"m": 2}}, {"a", "b"}, "pw")
    store.guardar_detalle({"c": {"m": 3}}, {"b", "c"}, "pw")          # "a" ya no está en la web
    sobre = json.loads((tmp_path / "detalle.json").read_text())
    assert cifrado.descifrar(sobre, "pw") == {"avisos": {"b": {"m": 2}, "c": {"m": 3}}, "app": {}}

    estado = store.guardar_detalle({"d": {"m": 4}}, {"b", "d"}, "otra")  # cambió la contraseña
    assert "cambió" in estado
    assert cifrado.descifrar(json.loads((tmp_path / "detalle.json").read_text()), "otra")["avisos"] == {"d": {"m": 4}}

    # la URL y el token de la web viajan SÓLO dentro del cifrado
    store.guardar_detalle({"e": {}}, {"e"}, "otra", {"url": "https://script.google.com/x/exec", "token": "TOKEN-SECRETO"})
    crudo = (tmp_path / "detalle.json").read_text()
    assert "TOKEN-SECRETO" not in crudo and "script.google.com" not in crudo
    assert cifrado.descifrar(json.loads(crudo), "otra")["app"]["token"] == "TOKEN-SECRETO"
