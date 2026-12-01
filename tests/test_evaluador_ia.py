"""Revisión con Gemini: combinación con las reglas, límites del nivel gratis y privacidad
(sin red, con un cliente simulado). Si hay GEMINI_API_KEY, prueba real con los 10 casos."""
from __future__ import annotations

import json
import os
import pathlib
import types

import pytest
import yaml
from google.genai import errors

from scraper import config, evaluador_ia
from scraper.alertas import Alertas
from scraper.evaluador import NO_VA, VA, Evaluador
from scraper.modelo import Aviso

CASOS = json.loads((pathlib.Path(__file__).parent / "casos_reales.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def perfil():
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


def _caso(nombre):
    return next(c for c in CASOS if c["caso"].startswith(nombre))["aviso"]


def _err429(segundos="1s"):
    return errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota",
                                              "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": segundos}]}})


class _Gemini:
    """Imita client.models.generate_content. respuestas: clave en el texto -> lista de resultados
    (se consumen en orden): (finish_reason, dict) o una excepción."""
    def __init__(self, respuestas):
        self.respuestas, self.llamadas = {k: list(v) for k, v in respuestas.items()}, []
        self.models = types.SimpleNamespace(generate_content=self._gen)

    def _gen(self, *, model, contents, config):
        self.llamadas.append({"model": model, "contents": contents, "system": config.system_instruction,
                              "schema": config.response_json_schema, "mime": config.response_mime_type})
        for clave, lista in self.respuestas.items():
            if clave in contents:
                r = lista.pop(0) if len(lista) > 1 else lista[0]
                if isinstance(r, Exception):
                    raise r
                fin, cuerpo = r
                return types.SimpleNamespace(
                    text=json.dumps(cuerpo), candidates=[types.SimpleNamespace(finish_reason=f"FinishReason.{fin}")],
                    usage_metadata=types.SimpleNamespace(prompt_token_count=2000, candidates_token_count=80, thoughts_token_count=400))
        raise AssertionError("aviso inesperado")


def test_combinacion_con_las_reglas(perfil):
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora", "Stopcar", "Spazios", "Ref. 21596", "Jefe de Operaciones")]
    g = _Gemini({
        "SportClub": [("STOP", {"veredicto": "VA", "motivo": "Marketing y comunicación.", "alertas": ["lejos"]})],
        "IH CONSULTORA": [("STOP", {"veredicto": "VA", "motivo": "ok", "alertas": []})],
        "Stopcar": [("MAX_TOKENS", {"veredicto": "VA", "motivo": "", "alertas": []})],      # se cortó
        "Spazios": [RuntimeError("sin red")],                                                  # falló
        "ADN": [("STOP", {"veredicto": "NO VA", "motivo": "Chequeo 4: la tarea principal es atender redes.", "alertas": []})],
    })
    log = {}
    evaluador_ia.revisar(pares, perfil, log, cliente=g, dormir=lambda s: None)
    e = {p[0].empresa: p[1] for p in pares}

    assert len(g.llamadas) == 5, "el NEGRO de las reglas (Jefe de Operaciones) no se manda"
    assert g.llamadas[0]["model"].startswith("gemini") and g.llamadas[0]["mime"] == "application/json"
    assert "AVISO COMPLETO" in g.llamadas[0]["contents"]
    assert e["SportClub"].revision_ia == VA
    assert len([x for x in e["SportClub"].alertas if "lejos" in x.lower()]) == 1
    assert e["IH CONSULTORA"].semaforo == ("AMARILLO" if e["IH CONSULTORA"].huecos else "VERDE")
    assert e["Stopcar"].semaforo == "AMARILLO" and "Sin revisión IA" in e["Stopcar"].motivo
    spazios = next(v for k, v in e.items() if "Spazios" in (k or ""))
    assert spazios.semaforo == "AMARILLO" and "Sin revisión IA" in spazios.motivo
    adn = next(v for k, v in e.items() if "ADN" in (k or ""))
    assert adn.veredicto == NO_VA and adn.semaforo == "NEGRO" and adn.motivo.startswith("Revisión IA: Chequeo 4")
    assert log["no_va"] == 1 and log["sin_revision"] == 2 and log["costo_usd"] == 0


def test_429_espera_y_reintenta_una_vez(perfil):
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora")]
    g = _Gemini({
        "SportClub": [_err429("12s"), ("STOP", {"veredicto": "VA", "motivo": "ok", "alertas": []})],   # 429 y después bien
        "IH CONSULTORA": [_err429(), _err429()],                                                         # 429 dos veces
    })
    esperas, log = [], {}
    evaluador_ia.revisar(pares, perfil, log, cliente=g, dormir=esperas.append)
    (_, sport), (_, ih) = pares
    assert sport.revision_ia == VA, "después del 429 reintentó y anduvo"
    assert ih.semaforo == "AMARILLO" and "límite del nivel gratis" in ih.motivo
    assert 12 in esperas, "respetó el retryDelay que mandó Google"
    # IH: 429, reintento 429 -> pasa al modelo de respaldo -> 429 otra vez -> AMARILLO
    assert log["cambios_de_modelo"] == ["gemini-3.6-flash"]
    assert len(g.llamadas) == 5 and log["limites_429"] == 4


def test_tres_429_seguidos_cortan(perfil):
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora", "Spazios", "Stopcar")]
    g = _Gemini({k: [_err429()] for k in ("SportClub", "IH CONSULTORA", "Spazios", "Stopcar")})
    evaluador_ia.revisar(pares, perfil, {}, cliente=g, dormir=lambda s: None)
    assert len(g.llamadas) == 7, "1º aviso: 2 intentos + 1 con el respaldo; 2º y 3º: 2 c/u; el 4º ya no se manda"
    assert all(e.semaforo == "AMARILLO" for _, e in pares)


def test_modelo_saturado_pasa_al_respaldo(perfil):
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora")]
    err503 = errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "high demand"}})
    usados = []
    class G(_Gemini):
        def _gen(self, *, model, contents, config):
            usados.append(model)
            if model == "gemini-3.8-flash":
                raise err503
            return super()._gen(model=model, contents=contents, config=config)
    g = G({"SportClub": [("STOP", {"veredicto": "VA", "motivo": "ok", "alertas": []})],
           "IH CONSULTORA": [("STOP", {"veredicto": "NO VA", "motivo": "Chequeo 5: ventas.", "alertas": []})]})
    log = {}
    evaluador_ia.revisar(pares, {**perfil, "ia": {**(perfil.get("ia") or {}), "modelo": "gemini-3.8-flash"}}, log,
                         cliente=g, dormir=lambda s: None)
    assert usados == ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.6-flash"]
    assert pares[0][1].revision_ia == VA and pares[1][1].veredicto == NO_VA
    assert log["modelo"] == "gemini-3.6-flash" and any("503" in e for e in log["errores"])


def test_sin_key_nunca_verde(perfil, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora")]
    evaluador_ia.revisar(pares, perfil, {})
    for _, e in pares:
        assert e.veredicto == VA and e.semaforo == "AMARILLO" and "Sin revisión IA" in e.motivo


def test_tope_por_corrida(perfil):
    pares = [_evaluar(perfil, _caso(n)) for n in ("SportClub", "IH Consultora", "Stopcar")]
    perfil2 = {**perfil, "ia": {**(perfil.get("ia") or {}), "max_avisos_por_corrida": 1}}
    g = _Gemini({"SportClub": [("STOP", {"veredicto": "VA", "motivo": "ok", "alertas": []})]})
    evaluador_ia.revisar(pares, perfil2, {}, cliente=g, dormir=lambda s: None)
    assert len(g.llamadas) == 1 and all("tope" in e.motivo for _, e in pares[1:])


def test_privacidad_perfil_anonimo(perfil):
    """A Gemini no le llega nombre, mail, teléfono ni el resumen con empleadores."""
    p = {**perfil, "nombre": "Ana Pérez",
         "ia": {**(perfil.get("ia") or {}),
                "resumen_perfil": "Ana Pérez, ana.perez@gmail.com, trabajó en Empresa Secreta SA",
                "resumen_anonimo": "Experiencia en marketing. Contacto: ana.perez@gmail.com / +54 9 11 5555-1234. 2018-2021."}}
    pares = [_evaluar(p, _caso("SportClub"))]
    g = _Gemini({"SportClub": [("STOP", {"veredicto": "VA", "motivo": "ok", "alertas": []})]})
    evaluador_ia.revisar(pares, p, {}, cliente=g, dormir=lambda s: None)
    enviado = g.llamadas[0]["system"] + g.llamadas[0]["contents"]
    for prohibido in ("Ana Pérez", "ana.perez@gmail.com", "5555-1234", "Empresa Secreta"):
        assert prohibido not in enviado, prohibido
    assert "37" in enviado or "Edad" in enviado
    assert "2018-2021" in enviado, "los años no se confunden con teléfonos"


@pytest.mark.skipif(not os.environ.get("GEMINI_API_KEY"), reason="prueba real con Gemini: necesita GEMINI_API_KEY")
@pytest.mark.parametrize("caso", CASOS, ids=[c["caso"][:40] for c in CASOS])
def test_casos_reales_con_gemini(perfil, caso):
    a, e = _evaluar(perfil, caso["aviso"])
    evaluador_ia.revisar([(a, e)], perfil, {})
    assert e.veredicto == caso["esperado"], f"{caso['caso']}: {e.veredicto} — {e.motivo}"
