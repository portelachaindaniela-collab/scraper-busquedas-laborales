"""Pruebas del evaluador. Correr con:  pytest

Usan el perfil de EJEMPLO (config/perfil.ejemplo.yml), no el personal.
"""
from __future__ import annotations

import pytest
import yaml

from scraper import config
from scraper.evaluador import NO_VA, VA, Evaluador, partir_lineas
from scraper.modelo import Aviso
from scraper.portales.base import limpiar_html


@pytest.fixture(scope="module")
def ev() -> Evaluador:
    perfil = yaml.safe_load((config.CONFIG_DIR / "perfil.ejemplo.yml").read_text(encoding="utf-8"))
    return Evaluador(config.reglas(), perfil)


def _a(titulo: str, html: str, ubicacion="Capital Federal, Buenos Aires", modalidad="presencial") -> Aviso:
    return Aviso("test", "1", titulo, "Empresa", ubicacion, modalidad, None, None, "http://x", limpiar_html(html))


def test_venta_en_tareas_aunque_el_titulo_diga_marketing(ev):
    e = ev.evaluar(_a("Analista de Marketing",
                      "<p>Responsabilidades:</p><ul><li>Prospectar y captar sponsors</li></ul>"))
    assert e.veredicto == NO_VA and "venta" in e.motivo.lower()


def test_objetivos_comerciales_no_es_venta(ev):
    e = ev.evaluar(_a("Responsable de Marketing",
                      "<p>Tareas:</p><ul><li>Traducir objetivos comerciales en campañas</li></ul>"))
    assert e.veredicto == VA


def test_community_manager_principal(ev):
    assert ev.evaluar(_a("Community Manager", "<p>Gestionar redes</p>")).veredicto == NO_VA


def test_redes_como_tarea_de_marketing_va(ev):
    e = ev.evaluar(_a("Analista de Marketing Digital & Social Media",
                      "<p>Tareas:</p><ul><li>Campañas en Meta Ads</li><li>Moderar redes sociales</li></ul>"))
    assert e.veredicto == VA


def test_camara_no_va_pero_avatares_si(ev):
    assert ev.evaluar(_a("Creador de contenido", "<p>Que te guste salir en cámara</p>")).veredicto == NO_VA
    e = ev.evaluar(_a("Creador de contenido con IA", "<p>Videos con avatares de IA, sin salir en cámara: el avatar habla.</p>"))
    assert e.veredicto == VA


def test_herramienta_excluyente_no_va_y_deseable_es_hueco(ev):
    e = ev.evaluar(_a("Analista de Datos", "<p>Requisitos excluyentes:</p><ul><li>Power BI</li></ul>"))
    assert e.veredicto == NO_VA and "Power BI" in e.motivo
    e = ev.evaluar(_a("Analista de Datos", "<p>Requisitos:</p><ul><li>Power BI (deseable)</li></ul>"))
    assert e.veredicto == VA and "Power BI (se valora)" in e.huecos and e.semaforo == "AMARILLO"


def test_lo_que_se_valora_no_cuenta_para_el_tope(ev):
    # 5 herramientas que no tenés, pero bajo "Se valorará": VA con huecos, no NO VA.
    html = ("<p>Requisitos:</p><ul><li>Experiencia en marketing digital</li></ul>"
            "<p>Se valorará:</p><ul><li>GA4</li><li>Looker Studio</li><li>Power BI</li><li>Tableau</li><li>Figma</li></ul>")
    e = ev.evaluar(_a("Analista de Marketing", html))
    assert e.veredicto == VA and e.semaforo == "AMARILLO"
    # Las mismas 5 como requisitos obligatorios: NO VA.
    html = "<p>Requisitos:</p><ul><li>GA4</li><li>Looker Studio</li><li>Power BI</li><li>Tableau</li><li>Figma</li></ul>"
    assert ev.evaluar(_a("Analista de Marketing", html)).veredicto == NO_VA


def test_ingles_nunca_descarta(ev):
    e = ev.evaluar(_a("Analista de Marketing", "<p>Requisitos:</p><ul><li>Inglés avanzado excluyente</li></ul>"))
    assert e.veredicto == VA and any(h.startswith("Inglés") for h in e.huecos)


def test_anios_muy_por_encima(ev):
    e = ev.evaluar(_a("Gerente de Marketing", "<p>Requisitos:</p><ul><li>Mínimo ocho años de experiencia liderando equipos</li></ul>"))
    assert e.veredicto == NO_VA


def test_anios_de_la_empresa_no_cuentan(ev):
    e = ev.evaluar(_a("Analista de Marketing", "<p>Somos una empresa con más de 30 años de experiencia.</p>"))
    assert e.veredicto == VA


def test_titulo_de_otro_campo_excluyente(ev):
    e = ev.evaluar(_a("Analista de Marketing", "<p>Requisitos:</p><ul><li>Título de Contador (excluyente)</li></ul>"))
    assert e.veredicto == NO_VA


def test_produccion_industrial_vs_audiovisual(ev):
    assert ev.evaluar(_a("Jefe de Producción", "<p>Planta industrial, turnos rotativos</p>")).veredicto == NO_VA
    assert ev.evaluar(_a("Asistente de Producción", "<p>Producción audiovisual para TV</p>")).veredicto == VA


def test_distancia_no_descarta_y_ordena(ev):
    lejos = ev.evaluar(_a("Analista de Marketing", "<p>Campañas</p>", ubicacion="Córdoba, Córdoba"))
    remoto = ev.evaluar(_a("Analista de Marketing", "<p>Campañas</p>", ubicacion="Argentina", modalidad="remoto"))
    caba = ev.evaluar(_a("Analista de Marketing", "<p>Campañas</p>"))
    assert lejos.veredicto == remoto.veredicto == caba.veredicto == VA
    assert (caba.prioridad, remoto.prioridad, lejos.prioridad) == (1, 2, 3)


def test_cv_segun_el_aviso(ev):
    assert ev.evaluar(_a("Periodista deportivo", "<p>Cobertura de prensa</p>")).cv == "Medios"
    assert ev.evaluar(_a("Analista de Datos", "<p>Reportes y control de calidad</p>")).cv == "Datos"


def test_partir_lineas():
    assert partir_lineas("Requisitos:\nExcel avanzado. Inglés intermedio.") == ["Requisitos:", "Excel avanzado.", "Inglés intermedio."]


def test_alertas(ev):
    from scraper.alertas import Alertas
    perfil = yaml.safe_load((config.CONFIG_DIR / "perfil.ejemplo.yml").read_text(encoding="utf-8"))
    al = Alertas(config.reglas(), perfil)
    a = _a("Asistente de Marketing",
           "<p>Contrato eventual por 3 meses. Trabajo sábados y domingos. Comisiones por objetivos.</p>",
           ubicacion="Rosario, Santa Fe")
    a.salario = "$400.000 bruto por mes"            # ≈ $332.000 neto < $500.000
    e = ev.evaluar(a)
    txt = " | ".join(al.calcular(a, e))
    for clave in ("Sueldo bajo", "Temporario", "Fines de semana", "Presencial lejos", "Comisiones"):
        assert clave in txt, txt
    limpio = _a("Asistente de Marketing", "<p>Campañas en Meta Ads.</p>")
    assert al.calcular(limpio, ev.evaluar(limpio)) == []


def test_huecos_con_etiqueta(ev):
    e = ev.evaluar(_a("Analista de Marketing",
                      "<p>Requisitos:</p><ul><li>Power BI</li></ul><p>Se valorará:</p><ul><li>Figma</li></ul>"))
    assert {"texto": "Power BI", "tipo": "requisito"} in e.huecos_detalle
    assert {"texto": "Figma", "tipo": "se valora"} in e.huecos_detalle


def test_sueldos_de_relleno():
    from scraper.evaluador import limpiar_sueldo as l
    for basura in ("$ 1.111.111", "$ 1.111.109", "$1–$2", "$ 2.000"):
        assert l(basura) is None, basura
    for real in ("$ 1.000.000", "$ 800.000", "$500.000–$650.000 bruto por mes", "USD 1500 / mes"):
        assert l(real) == real



@pytest.mark.parametrize("sueldo,descripcion,neto,rango", [
    ("$500.000–$650.000 bruto por mes", "", "≈ $415.000–$539.500 neto estimado", "ok"),
    ("$ 3.000.000", "", "≈ $2.490.000 neto estimado, si es bruto", "alto"),
    ("$ 3.000.000", "<p>Salario: $3.000.000 neto</p>", None, "alto"),
    ("$ 550.000 de bolsillo", "", None, "ok"),
    ("$ 450.000 neto", "", None, "bajo"),
    ("$ 800.000", "<p>Contratación como monotributista</p>", None, None),
    ("USD 1500 / mes", "", None, None),
])
def test_sueldo_neto(ev, sueldo, descripcion, neto, rango):
    from scraper.alertas import Alertas
    perfil = {"alertas": {"sueldo_neto_min": 500000, "sueldo_neto_max": 2200000, "descuento_bruto_a_neto": 0.17}}
    a = _a("Analista de Marketing", descripcion or "<p>Campañas</p>")
    a.salario = sueldo
    e = ev.evaluar(a)
    alertas = Alertas(config.reglas(), perfil).calcular(a, e)
    assert (e.sueldo_neto, e.sueldo_rango) == (neto, rango)
    assert any(x.startswith("Sueldo bajo") for x in alertas) == (rango == "bajo")
