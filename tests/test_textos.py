"""Texto completo de los avisos que van: se publica cifrado en docs/textos.json."""
from scraper import almacenamiento as store
from scraper import cifrado
from scraper.modelo import Aviso
from scraper.salida import MAX_TEXTO, registro_texto


def _aviso(**kw):
    base = dict(portal="getonbrd", portal_id="1", titulo="Analista", empresa="Acme", ubicacion="CABA",
                modalidad="remoto", salario=None, fecha_publicacion=None, url="https://a.com/1", descripcion="Descripción.")
    base.update(kw)
    return Aviso(**base)


def test_registro_texto_suma_responsabilidades_y_requisitos_y_corta():
    t = registro_texto(_aviso(responsabilidades="Armar reportes.", requisitos="Excel."))
    assert "Descripción." in t and "Responsabilidades:\nArmar reportes." in t and "Requisitos:\nExcel." in t
    assert len(registro_texto(_aviso(descripcion="x" * (MAX_TEXTO + 500)))) == MAX_TEXTO
    # si la descripción ya los trae, no se repiten
    assert registro_texto(_aviso(descripcion="Hacer: Armar reportes.", responsabilidades="Armar reportes.")).count("Armar") == 1


def test_guardar_textos_cifra_suma_y_poda(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DOCS", tmp_path)
    assert "sin contraseña" in store.guardar_textos({"https://a.com/1": "x"}, {"https://a.com/1"}, "")
    assert not (tmp_path / "textos.json").exists()
    store.guardar_textos({"https://a.com/1": "uno"}, {"https://a.com/1"}, "clave")
    sobre = (tmp_path / "textos.json").read_text(encoding="utf-8")
    assert "uno" not in sobre                                     # va cifrado
    store.guardar_textos({"https://a.com/2": "dos"}, {"https://a.com/2"}, "clave")   # el 1 ya no está vigente
    import json
    assert cifrado.descifrar(json.loads((tmp_path / "textos.json").read_text()), "clave") == {"https://a.com/2": "dos"}


def test_rellenar_completa_los_que_faltan(tmp_path, monkeypatch):
    import json
    from scraper import rellenar_textos
    monkeypatch.setattr(store, "DOCS", tmp_path)
    (tmp_path / "avisos.json").write_text(json.dumps([
        {"link": "https://www.weremoto.com/job-posts/a", "veredicto": "VA"},
        {"link": "https://www.weremoto.com/job-posts/b", "veredicto": "VA"},
        {"link": "https://www.weremoto.com/job-posts/c", "veredicto": "NO VA"},
    ]))
    store.guardar_textos({"https://www.weremoto.com/job-posts/a": "ya estaba"}, {"https://www.weremoto.com/job-posts/a"}, "k")
    pedidos = []
    monkeypatch.setattr(rellenar_textos, "_generico", lambda s, link: pedidos.append(link) or "Texto bajado")
    monkeypatch.setattr(rellenar_textos.time, "sleep", lambda s: None)
    res = rellenar_textos.completar("k")
    assert res == {"faltaban": 1, "completados": 1, "fallidos": 0}
    assert pedidos == ["https://www.weremoto.com/job-posts/b"]          # ni el que ya estaba ni el que no va
    t = cifrado.descifrar(json.loads((tmp_path / "textos.json").read_text()), "k")
    assert t == {"https://www.weremoto.com/job-posts/a": "ya estaba", "https://www.weremoto.com/job-posts/b": "Texto bajado"}
