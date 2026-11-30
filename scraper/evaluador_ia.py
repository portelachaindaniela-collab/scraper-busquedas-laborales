"""Segunda opinión con Claude Haiku — APAGADA por defecto.

Sólo corre si en el perfil está `ia.activada: true` Y existe el secret
ANTHROPIC_API_KEY. Revisa únicamente los avisos que ya pasaron las reglas
(veredicto VA), con un tope por corrida (`ia.max_avisos_por_corrida`).
Puede confirmar el VA o cambiarlo a NO VA, y corrige huecos y CV.

Costo estimado con claude-haiku-5-5 ($0,10 / $0,50 por millón de tokens):
~US$0,0006 por aviso -> 100 avisos ≈ US$0,06 por corrida.
"""
from __future__ import annotations

import json
import os

from .evaluador import NO_VA, VA, Evaluacion
from .modelo import Aviso

_ESQUEMA = {
    "type": "object",
    "properties": {
        "veredicto": {"type": "string", "enum": [VA, NO_VA]},
        "motivo": {"type": "string"},
        "huecos": {"type": "array", "items": {"type": "string"}},
        "cv": {"type": "string", "enum": ["Marketing", "Medios", "Datos", "IA", "Operativo", "EN"]},
    },
    "required": ["veredicto", "motivo", "huecos", "cv"],
    "additionalProperties": False,
}

_REGLAS = """Sos una persona que evalúa avisos de trabajo para la candidata del perfil. Leé el aviso COMPLETO.
Veredicto binario: VA o NO VA (nunca "tal vez").
- Si las responsabilidades incluyen prospectar, captar clientes o sponsors, generar oportunidades comerciales, cerrar ventas, negociar con clientes, setter/closer, BDR, SDR o account executive: es venta, NO VA (aunque el título diga marketing o comunicación).
- NO VA si el puesto principal es community manager o social media manager. Moderar redes como una tarea más dentro de un puesto de marketing sí va.
- NO VA si implica aparecer en cámara o hacer contenido tipo vlog. Trabajar con avatares de IA sí va.
- Excluyentes que no cumple (título específico de otro campo, herramientas que no tiene, sector específico, edad, años de experiencia muy por encima): NO VA.
- El inglés NO descarta: va como hueco. La distancia NO descarta.
- No descartes por no haber tenido el cargo exacto si hizo el trabajo.
- huecos: requisitos que piden y no cumple (vacío si cumple todo).
- cv: Marketing (marketing digital, contenidos, campañas, comunicación), Medios (periodismo, prensa, producción, transmisiones), Datos (análisis, control de calidad, operaciones, reporting), IA (IA generativa, automatización, producto digital), Operativo (administración, recepción, atención al cliente, data entry), EN (aviso en inglés o empresa del exterior).
- motivo: una oración en español."""


def activo(perfil: dict) -> bool:
    ia = perfil.get("ia") or {}
    return bool(ia.get("activada")) and bool(os.environ.get("ANTHROPIC_API_KEY"))


def revisar(pares: list[tuple[Aviso, Evaluacion]], perfil: dict, log: dict) -> None:
    """Revisa in-place los avisos con veredicto VA, hasta el tope."""
    import anthropic  # import tardío: sólo si está activada

    ia = perfil.get("ia") or {}
    modelo = ia.get("modelo") or "claude-haiku-5-5"
    tope = int(ia.get("max_avisos_por_corrida") or 100)
    client = anthropic.Anthropic()
    system = [{
        "type": "text",
        "text": _REGLAS + "\n\nPERFIL:\n" + (ia.get("resumen_perfil") or ""),
        "cache_control": {"type": "ephemeral"},
    }]

    revisados = errores = cambiados = 0
    entrada = salida = 0
    for aviso, ev in pares:
        if ev.veredicto != VA:
            continue
        if revisados >= tope:
            break
        texto = (
            f"Puesto: {aviso.titulo}\nEmpresa: {aviso.empresa or 'Confidencial'}\n"
            f"Ubicación: {aviso.ubicacion or 's/d'} · {aviso.modalidad or ''}\n\n"
            f"{(aviso.descripcion or '')[:12000]}\n\n"
            f"Evaluación previa por reglas: huecos detectados = {ev.huecos}"
        )
        try:
            r = client.messages.create(
                model=modelo,
                max_tokens=2000,
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": _ESQUEMA}},
                system=system,
                messages=[{"role": "user", "content": texto}],
            )
            revisados += 1
            entrada += r.usage.input_tokens + (r.usage.cache_read_input_tokens or 0)
            salida += r.usage.output_tokens
            if r.stop_reason == "refusal":
                continue
            data = json.loads(next(b.text for b in r.content if b.type == "text"))
        except Exception as e:  # noqa: BLE001 - la IA es opcional: si falla queda lo de las reglas
            errores += 1
            log.setdefault("errores", []).append(f"{aviso.url}: {e}")
            continue

        if data["veredicto"] == NO_VA:
            cambiados += 1
            ev.veredicto, ev.cv, ev.huecos = NO_VA, None, []
        else:
            ev.cv = data["cv"]
            ev.huecos = list(dict.fromkeys(data["huecos"]))
        ev.motivo = data["motivo"]
        ev.revisado_por = f"reglas + {modelo}"

    log.update({
        "modelo": modelo, "revisados": revisados, "pasados_a_no_va": cambiados, "errores_n": errores,
        "tokens_entrada": entrada, "tokens_salida": salida,
        "costo_usd_aprox": round(entrada * 0.10 / 1e6 + salida * 0.50 / 1e6, 4),
    })
