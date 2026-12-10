"""--solo-va-sin-ia: qué avisos entran en la re-evaluación."""
import json

from scraper import almacenamiento as store
from scraper import cifrado, reevaluar


def test_va_sin_ia(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DOCS", tmp_path)
    monkeypatch.setenv("RADAR_WEB_PASSWORD", "k")
    avisos = [
        {"link": "https://ar.computrabajo.com/ofertas-de-trabajo/viejo-ABC", "veredicto": "VA", "evaluado": "2026-11-30T21:01:02",
         "portal": "Computrabajo", "puesto": "Supervisor de Trade Marketing (AMBA e Interior)", "empresa": "Startia", "zona": "CABA", "modalidad": "Presencial"},
        {"link": "https://www.weremoto.com/job-posts/nuevo-con-ia", "veredicto": "VA", "evaluado": "2026-12-05T10:00:00", "portal": "WeRemoto", "puesto": "B"},
        {"link": "https://www.weremoto.com/job-posts/nuevo-sin-ia", "veredicto": "VA", "evaluado": "2026-12-05T10:00:00", "portal": "WeRemoto", "puesto": "C"},
        {"link": "https://www.linkedin.com/jobs/view/x-123456", "veredicto": "VA", "evaluado": "2026-11-29T10:00:00", "portal": "LinkedIn", "puesto": "D"},
        {"link": "https://www.weremoto.com/job-posts/no-va", "veredicto": "NO VA", "evaluado": "2026-11-29T10:00:00", "portal": "WeRemoto", "puesto": "E"},
    ]
    (tmp_path / "avisos.json").write_text(json.dumps(avisos))
    (tmp_path / "detalle.json").write_text(json.dumps(cifrado.cifrar({"avisos": {
        "https://www.weremoto.com/job-posts/nuevo-con-ia": {}, "https://www.linkedin.com/jobs/view/x-123456": {}}}, "k")))
    monkeypatch.setattr(reevaluar.sheets, "_post", lambda url, cuerpo: {"ok": True, "estados": {
        "linkedin.com/jobs/view/x-123456": {"estado": "Postulada 03/12"}}})
    filas = reevaluar._va_sin_ia("2026-12-02", "u", "t")
    links = [f["Link o contacto"] for f in filas]
    assert links == ["https://ar.computrabajo.com/ofertas-de-trabajo/viejo-ABC", "https://www.weremoto.com/job-posts/nuevo-sin-ia"]
    a = reevaluar._aviso_desde_fila(filas[0])
    assert a.portal == "computrabajo" and a.titulo.startswith("Supervisor") and a.modalidad == "presencial"
