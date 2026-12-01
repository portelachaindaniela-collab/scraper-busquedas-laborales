"""Segundo filtro OBLIGATORIO con Claude Haiku, sobre los avisos que las reglas dejaron en VA.

- Sólo se mandan los que las reglas dejaron en VERDE o AMARILLO (los NEGRO no).
- Haiku recibe la descripción COMPLETA del aviso y el perfil, y chequea en orden:
  edad, título excluyente, años, community manager, ventas, cámara y rubro.
- Resultado final (ver Evaluacion.semaforo):
    VERDE     sólo si las reglas dicen VERDE y Haiku dice VA
    NEGRO     si Haiku dice NO VA (con su motivo)
    AMARILLO  si las reglas dicen AMARILLO, o si Haiku falla / se corta / no hay key
              ("Sin revisión IA"): nunca VERDE sin revisión.
- Corre si existe el secret ANTHROPIC_API_KEY. Modelo, esfuerzo y tope por corrida en el
  bloque `ia` del perfil.

Costo con claude-haiku-5-5 ($0,10 / $0,50 por millón de tokens de entrada / salida):
~2.400 tokens de entrada + ~800 de salida por aviso ≈ US$0,0006 -> 90 avisos ≈ US$0,06.
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor

from .evaluador import NO_VA, VA, Evaluacion
from .modelo import Aviso

SIN_REVISION = "Sin revisión IA"
ALERTAS_IA = ["sueldo bajo", "contrato temporal", "fines de semana", "lejos"]

_ESQUEMA = {
    "type": "object",
    "properties": {
        "veredicto": {"type": "string", "enum": [VA, NO_VA]},
        "motivo": {"type": "string"},
        "alertas": {"type": "array", "items": {"type": "string", "enum": ALERTAS_IA}},
    },
    "required": ["veredicto", "motivo", "alertas"],
    "additionalProperties": False,
}

_INSTRUCCIONES = """Sos una persona que lee avisos de trabajo COMPLETOS para decidir si le sirven a la candidata del perfil.
Veredicto binario: "VA" o "NO VA" (nunca "tal vez"). Chequeá en este orden y frená en el primero que falle:

1. EDAD: si el aviso pone un rango o límite de edad que excluye la edad de la candidata, esté donde esté
   (descripción, "Requerimientos del aviso", "Requisitos del formulario"): NO VA.
2. TÍTULO EXCLUYENTE: si exige una carrera específica que ella no tiene y NO dice "o afines" / "carreras afines" /
   "similares": NO VA. (Su formación: ver perfil. Una licenciatura en curso no es título completo.)
3. AÑOS DE EXPERIENCIA: si piden 5 años o más en un tipo de puesto que ella no hizo (por ejemplo trade marketing,
   gerencia, performance / paid media): NO VA.
4. COMMUNITY MANAGER / SOCIAL MEDIA MANAGER como tarea PRINCIPAL del puesto (aunque el título diga otra cosa,
   por ejemplo "Responsable de Comunicación y Redes" donde casi todo es gestionar redes o atender mensajes): NO VA.
   Moderar redes como UNA tarea más dentro de un puesto de marketing o comunicación sí va.
5. VENTAS: si las tareas incluyen prospectar, captar clientes, generar oportunidades comerciales, cerrar ventas,
   "perfil comercial", objetivos o cuotas de venta, o copywriting de respuesta directa para vender: NO VA.
6. CÁMARA: si implica aparecer en cámara, hacer vlogs o contenido donde ella sea la cara: NO VA.
   Trabajar con avatares de IA sí va.
7. RUBRO: el puesto tiene que ser de marketing, comunicación, contenidos, prensa, producción audiovisual,
   eventos, datos o IA. Metalurgia, taller, operaciones de planta o logística, administración pura,
   atención al cliente, gastronomía, etc.: NO VA.

NO son motivo de descarte: el inglés (es sólo un hueco) ni la distancia (se puede mudar).
No descartes por no haber tenido el cargo exacto si hizo el trabajo.

"motivo": una línea en español. Si es NO VA, decí cuál de los 7 chequeos falló y por qué.
"alertas": las que correspondan, aunque el veredicto sea VA:
  "sueldo bajo" (el neto mensual estimado queda debajo del rango del perfil; bruto ≈ neto + 17%),
  "contrato temporal" (eventual, plazo fijo, reemplazo, por temporada),
  "fines de semana" (trabaja sábados o domingos),
  "lejos" (presencial o híbrido fuera de CABA y zona norte del GBA)."""


def perfil_para_ia(perfil: dict) -> str:
    """Texto del perfil para Haiku (sin las expresiones regulares del YAML)."""
    ia = perfil.get("ia") or {}
    f = perfil.get("formacion") or {}
    al = perfil.get("alertas") or {}
    lineas = [
        f"Edad: {perfil.get('edad') or 'sin dato'} años.",
        f"Experiencia total: ~{perfil.get('experiencia_anios')} años; liderando equipos: ~{perfil.get('liderazgo_anios')} años.",
        "Formación: " + ", ".join(x for x in (
            "terciario completo" if f.get("terciario_completo") else None,
            "universitario completo" if f.get("universitario_completo") else "universitario NO completo",
            "universitario en curso" if f.get("universitario_en_curso") else None) if x) + ".",
        "Herramientas que NO tiene: " + ", ".join((perfil.get("herramientas_no_tengo") or {}).keys()) + ".",
        f"Inglés: {perfil.get('idioma_ingles') or 'sin dato'}.",
        "Rango de sueldo NETO mensual: " + (
            f"${int(al['sueldo_neto_min']):,} a ${int(al['sueldo_neto_max']):,}".replace(",", ".")
            if al.get("sueldo_neto_min") and al.get("sueldo_neto_max") else "sin dato") + ".",
        "Zona preferida: CABA y zona norte del GBA.",
        "",
        (ia.get("resumen_perfil") or "").strip(),
    ]
    return "\n".join(lineas)


def activo() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _texto_aviso(aviso: Aviso, ev: Evaluacion) -> str:
    return (
        f"PUESTO: {aviso.titulo}\nEMPRESA: {aviso.empresa or 'Confidencial'}\n"
        f"UBICACIÓN: {aviso.ubicacion or 'sin dato'} · MODALIDAD: {aviso.modalidad or 'sin dato'}\n"
        f"SUELDO: {ev.sueldo or 'no informa'}" + (f" ({ev.sueldo_neto})" if ev.sueldo_neto else "") + "\n\n"
        f"AVISO COMPLETO:\n{(aviso.descripcion or '(el aviso no trae descripción)')[:30000]}"
    )


def _sin_revision(ev: Evaluacion, porque: str) -> None:
    ev.revision_ia = "sin revisión"
    if SIN_REVISION not in ev.motivo:
        ev.motivo = f"{ev.motivo} {SIN_REVISION} ({porque})."


_TIPO_ALERTA = {   # alerta de Haiku -> prefijos de las alertas de reglas que ya la cubren
    "sueldo bajo": ("Sueldo bajo",),
    "contrato temporal": ("Temporario",),
    "fines de semana": ("Fines de semana",),
    "lejos": ("Presencial lejos", "Híbrido lejos", "Ubicación dudosa"),
}
_TEXTO_ALERTA = {"sueldo bajo": "Sueldo bajo (según IA)", "contrato temporal": "Temporario / plazo fijo (según IA)",
                 "fines de semana": "Fines de semana (según IA)", "lejos": "Lejos (según IA)"}


def _sumar_alertas(ev: Evaluacion, alertas_ia: list[str]) -> None:
    for a in alertas_ia:
        if a in _TIPO_ALERTA and not any(x.startswith(_TIPO_ALERTA[a]) for x in ev.alertas):
            ev.alertas.append(_TEXTO_ALERTA[a])


def revisar(pares: list[tuple[Aviso, Evaluacion]], perfil: dict, log: dict, cliente=None) -> None:
    """Revisa in-place los avisos que las reglas dejaron en VA. Siempre deja un resultado en cada uno."""
    candidatos = [(a, e) for a, e in pares if e.veredicto == VA]
    log.update({"candidatos": len(candidatos), "revisados": 0, "va": 0, "no_va": 0, "sin_revision": 0,
                "tokens_entrada": 0, "tokens_salida": 0})
    if not candidatos:
        return
    if cliente is None and not activo():
        for _, e in candidatos:
            _sin_revision(e, "falta ANTHROPIC_API_KEY")
        log["sin_revision"] = len(candidatos)
        log["estado"] = "sin key: todos quedan AMARILLO"
        return

    ia = perfil.get("ia") or {}
    modelo = ia.get("modelo") or "claude-haiku-5-5"
    esfuerzo = ia.get("esfuerzo") or "medium"
    tope = int(ia.get("max_avisos_por_corrida") or 100)
    if cliente is None:
        import anthropic  # import tardío: sólo si hay key
        cliente = anthropic.Anthropic(timeout=90.0, max_retries=2)
    system = _INSTRUCCIONES + "\n\nPERFIL DE LA CANDIDATA:\n" + perfil_para_ia(perfil)

    def una(par):
        aviso, ev = par
        try:
            r = cliente.messages.create(
                model=modelo,
                max_tokens=4000,
                output_config={"effort": esfuerzo, "format": {"type": "json_schema", "schema": _ESQUEMA}},
                system=system,
                messages=[{"role": "user", "content": _texto_aviso(aviso, ev)}],
            )
        except Exception as e:  # noqa: BLE001 - red, límites, etc.: queda sin revisión
            return par, None, f"error: {type(e).__name__}"
        uso = (getattr(r.usage, "input_tokens", 0) or 0, getattr(r.usage, "output_tokens", 0) or 0)
        if r.stop_reason == "max_tokens":
            return par, uso, "respuesta cortada"
        if r.stop_reason == "refusal":
            return par, uso, "el modelo no respondió"
        try:
            data = json.loads(next(b.text for b in r.content if b.type == "text"))
            if data.get("veredicto") not in (VA, NO_VA):
                raise ValueError
        except (StopIteration, ValueError, TypeError):
            return par, uso, "respuesta ilegible"
        return par, uso, data

    with ThreadPoolExecutor(max_workers=4) as pool:
        resultados = list(pool.map(una, candidatos[:tope]))

    for (aviso, ev), uso, res in resultados:
        if uso:
            log["tokens_entrada"] += uso[0]
            log["tokens_salida"] += uso[1]
        if not isinstance(res, dict):
            _sin_revision(ev, res)
            log["sin_revision"] += 1
            continue
        log["revisados"] += 1
        _sumar_alertas(ev, res.get("alertas") or [])
        if res["veredicto"] == NO_VA:
            log["no_va"] += 1
            ev.veredicto, ev.cv, ev.huecos, ev.huecos_detalle = NO_VA, None, [], []
            ev.motivo = "Revisión IA: " + (res.get("motivo") or "no va").strip()
            ev.revision_ia = NO_VA
        else:
            log["va"] += 1
            ev.revision_ia = VA
        ev.revisado_por = f"reglas + {modelo}"
    for _, ev in candidatos[tope:]:
        _sin_revision(ev, f"superó el tope de {tope} avisos por corrida")
        log["sin_revision"] += 1

    log["modelo"] = modelo
    log["costo_usd_aprox"] = round(log["tokens_entrada"] * 0.10 / 1e6 + log["tokens_salida"] * 0.50 / 1e6, 4)
