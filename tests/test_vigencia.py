"""Avisos cerrados: sólo se dan por cerrados cuando el portal lo dice."""
from types import SimpleNamespace

from scraper import almacenamiento as store
from scraper import vigencia


def _r(code=200, text="", url="https://x"):
    return SimpleNamespace(status_code=code, text=text, url=url, json=lambda: {})


def test_por_texto():
    assert vigencia._por_texto(_r(404)) is False
    assert vigencia._por_texto(_r(200, "<h1>Esta oferta ya no está disponible</h1>")) is False
    assert vigencia._por_texto(_r(200, "No longer accepting applications")) is False
    assert vigencia._por_texto(_r(200, "<h1>Analista de Marketing</h1> Postulate")) is True
    assert vigencia._por_texto(_r(503)) is None          # no se sabe: no se toca


def test_esta_abierto_generico_y_computrabajo(monkeypatch):
    respuestas = {
        "https://www.weremoto.com/job-posts/a": _r(200, "ESTA OFERTA YA NO ESTÁ DISPONIBLE"),
        "https://www.weremoto.com/job-posts/b": _r(200, "Marketing Manager remote"),
        "https://ar.computrabajo.com/ofertas-de-trabajo/oferta-de-trabajo-de-x": _r(200, "ok", url="https://ar.computrabajo.com/empleos-de-marketing"),
    }
    monkeypatch.setattr(vigencia, "get", lambda s, url, **kw: respuestas[url])
    monkeypatch.setattr(vigencia, "crear_sesion", lambda: object())
    ctx = {}
    assert vigencia.esta_abierto("https://www.weremoto.com/job-posts/a", "weremoto", ctx) is False
    assert vigencia.esta_abierto("https://www.weremoto.com/job-posts/b", "weremoto", ctx) is True
    assert vigencia.esta_abierto("https://ar.computrabajo.com/ofertas-de-trabajo/oferta-de-trabajo-de-x", "computrabajo", ctx) is False


def test_guardar_web_saca_los_cerrados(tmp_path, monkeypatch):
    import datetime as dt
    import json
    monkeypatch.setattr(store, "DOCS", tmp_path)
    hoy = dt.datetime.now().isoformat()
    base = {"veredicto": "VA", "prioridad": 1, "evaluado": hoy}
    (tmp_path / "avisos.json").write_text(json.dumps([dict(base, link="a"), dict(base, link="b")]))
    vig = store.guardar_web([dict(base, link="c")], {}, {"a"})
    assert vig == {"b", "c"}
