"""Revisión con Haiku: combinación con las reglas (sin red, con un cliente simulado)
y, si hay ANTHROPIC_API_KEY, prueba real con los 10 casos de tests/casos_reales.json."""
from __future__ import annotations

import json
import os
import pathlib
import types

import pytest
import yaml

from scraper import config, evaluador_ia
from scraper.alertas import Alertas
from scraper.evaluador import NO_VA, VA, Evaluador
from scraper.modelo import Aviso

CASOS = json.loads((pathlib.Path(__file__).parent / "casos_reales.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def perfil():
    # el perfil personal si está (local / secret), si no el de ejemplo
    texto = os.environ.get("PERFIL_YML", "")
    if texto:
        return yaml.safe_load(texto)
    local = config.CONFIG_DIR / "perfil.yml"
    return yaml.safe_load((local if local.exists() else config.CONFIG_DIR / "perfil.ejemplo.yml").read_text(encoding="utf-8"))


def _evaluar(perfil, aviso_dict):
    a = Aviso(**aviso_dict)
    e = Evaluador(config.reglas(), perfil).evaluar(a)
    e.alertas = Alertas(config.reglas(), perfil).calcular(a, e)
    return a, e


class _Cliente:
    """Imita client.messages.create devolviendo respuestas fijas por puesto."""
    def __init__(self, respuestas):
        self.respuestas, self.llamadas = respuestas, []
        self.messages = types.SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.llamadas.append(kw)
        texto = kw["messages"][0]["content"]
        for clave, r in self.respuestas.items():
            if clave in texto:
                if isinstance(r, Exception):
                    raise r
                stop, cuerpo = r
                return types.SimpleNamespace(stop_reason=stop, usage=types.SimpleNamespace(input_tokens=2000, output_tokens=500),
                                             content=[types.SimpleNamespace(type="text", text=json.dumps(cuerpo))])
        raise AssertionError("aviso inesperado")


def _caso(nombre):
    return next(c for c in CASOS if c["caso"].startswith(nombre))["aviso"]


def test_combinacion_con_las_reglas(perfil):
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora", "Stopcar", "Spazios", "Ref. 21596", "Jefe de Operaciones")]
    cliente = _Cliente({
        "SportClub": ("end_turn", {"veredicto": "VA", "motivo": "Marketing y comunicación.", "alertas": ["lejos"]}),
        "IH CONSULTORA": ("end_turn", {"veredicto": "VA", "motivo": "ok", "alertas": []}),
        "Stopcar": ("max_tokens", {"veredicto": "VA", "motivo": "", "alertas": []}),     # se cortó
        "Spazios": RuntimeError("sin red"),                                                 # falló
        "ADN": ("end_turn", {"veredicto": "NO VA", "motivo": "Chequeo 4: la tarea principal es atender redes.", "alertas": []}),
    })
    log = {}
    evaluador_ia.revisar(pares, perfil, log, cliente=cliente)
    e = {p[0].empresa: p[1] for p in pares}

    assert len(cliente.llamadas) == 5, "el NEGRO de las reglas (Jefe de Operaciones) no se manda"
    assert "Spazios" not in cliente.llamadas[0]["system"] and "AVISO COMPLETO" in cliente.llamadas[0]["messages"][0]["content"]
    assert e["SportClub"].semaforo in ("VERDE", "AMARILLO") and e["SportClub"].revision_ia == VA
    lejos = [x for x in e["SportClub"].alertas if "lejos" in x.lower()]
    assert len(lejos) == 1, "la alerta «lejos» de la IA no se duplica con la de las reglas"
    assert e["IH CONSULTORA"].semaforo == ("AMARILLO" if e["IH CONSULTORA"].huecos else "VERDE")
    assert e["Stopcar"].semaforo == "AMARILLO" and "Sin revisión IA" in e["Stopcar"].motivo        # cortado
    spazios = next(v for k, v in e.items() if "Spazios" in (k or ""))
    assert spazios.semaforo == "AMARILLO" and "Sin revisión IA" in spazios.motivo                  # error
    adn = next(v for k, v in e.items() if "ADN" in (k or ""))
    assert adn.veredicto == NO_VA and adn.semaforo == "NEGRO" and adn.motivo.startswith("Revisión IA: Chequeo 4")
    assert log["no_va"] == 1 and log["sin_revision"] == 2


def test_sin_key_nunca_verde(perfil, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora")]
    evaluador_ia.revisar(pares, perfil, {})
    for _, e in pares:
        assert e.veredicto == VA and e.semaforo == "AMARILLO" and "Sin revisión IA" in e.motivo


def test_tope_por_corrida(perfil):
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora", "Stopcar")]
    perfil2 = {**perfil, "ia": {**(perfil.get("ia") or {}), "max_avisos_por_corrida": 1}}
    cliente = _Cliente({"SportClub": ("end_turn", {"veredicto": "VA", "motivo": "ok", "alertas": []})})
    evaluador_ia.revisar(pares, perfil2, {}, cliente=cliente)
    assert len(cliente.llamadas) == 1
    assert all("tope" in e.motivo for _, e in pares[1:])


@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="prueba real con Haiku: necesita ANTHROPIC_API_KEY")
@pytest.mark.parametrize("caso", CASOS, ids=[c["caso"][:40] for c in CASOS])
def test_casos_reales_con_haiku(perfil, caso):
    a, e = _evaluar(perfil, caso["aviso"])
    evaluador_ia.revisar([(a, e)], perfil, {})
    assert e.veredicto == caso["esperado"], f"{caso['caso']}: {e.veredicto} — {e.motivo}"
    if caso["esperado"] == VA:
        assert e.revision_ia == VA
