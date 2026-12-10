"""Segundo filtro OBLIGATORIO con Gemini (nivel GRATIS), sobre los avisos que las reglas dejaron en VA.

- Sólo se mandan los que las reglas dejaron en VERDE o AMARILLO (los NEGRO no).
- Gemini recibe la descripción COMPLETA del aviso y un perfil ANÓNIMO (sin nombre, mail,
  teléfono ni dirección; sin nombres de empleadores) y chequea en orden: edad, título
  excluyente, años, community manager, ventas, cámara y rubro.
- Resultado final (ver Evaluacion.semaforo):
    VERDE     sólo si las reglas dicen VERDE y Gemini dice VA
    NEGRO     si Gemini dice NO VA (con su motivo)
    AMARILLO  si las reglas dicen AMARILLO, o si Gemini falla / se corta / da límite (429) /
              no hay key ("Sin revisión IA"): nunca VERDE sin revisión.
- Nivel gratis (límites por proyecto, AI Studio dic 2026): Flash 5/min y 20/día; Flash-Lite
  15/min y 500/día. Los mejores 18 del día van a Flash; el resto a Flash-Lite. Un pedido a la vez
  con pausa; ante un 429/503 espera y reintenta UNA vez. Nunca usa facturación.
- Key: secret GEMINI_API_KEY. Modelo: GEMINI_MODEL o `ia.modelo` del perfil, si no
  "gemini-3.8-flash" (Flash estable más nuevo con nivel gratis según ai.google.dev, dic 2026).
"""
from __future__ import annotations

import json
import os
import re
import time

from .evaluador import NO_VA, VA, Evaluacion
from .modelo import Aviso

MODELO_POR_DEFECTO = "gemini-3.8-flash"
MODELOS_RESPALDO = ["gemini-3.6-flash"]   # estable, nivel gratis (ai.google.dev, dic 2026)
MODELO_LITE = "gemini-3.5-flash-lite"      # nivel gratis: 15 pedidos/min y 500/día (AI Studio, dic 2026)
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
Tiene licencia (registro) de conducir: si el aviso la pide, la cumple.
No descartes por no haber tenido el cargo exacto si hizo el trabajo.

Respondé SÓLO el JSON pedido.
"motivo": una línea en español. Si es NO VA, decí cuál de los 7 chequeos falló y por qué.
"alertas": las que correspondan, aunque el veredicto sea VA:
  "sueldo bajo" (el neto mensual estimado queda debajo del rango del perfil; bruto ≈ neto + 17%),
  "contrato temporal" (eventual, plazo fijo, reemplazo, por temporada),
  "fines de semana" (trabaja sábados o domingos),
  "lejos" (presencial o híbrido fuera de CABA y zona norte del GBA)."""

# ───────────────────────────── privacidad ─────────────────────────────

_MAIL = re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")
_TELEFONO = re.compile(r"(?<!\d)(\+?\d[\d\s\-().]{7,}\d)(?!\d)")


def _tel(m: re.Match) -> str:
    s = m.group(0)
    digitos = re.sub(r"\D", "", s)
    if len(digitos) < 8 or re.fullmatch(r"\d{4}\s*[-–]\s*\d{4}", s.strip()):
        return s                       # "2018-2021" es un rango de años, no un teléfono
    return "[teléfono]"


_ANIOS = re.compile(r"\b(?:19|20)\d{2}\s*[-–]\s*(?:19|20)\d{2}\b")


def anonimizar(texto: str) -> str:
    """Saca mails y teléfonos de un texto del perfil (por las dudas). Los rangos de años quedan."""
    anios: list[str] = []
    def guardar(m):
        anios.append(m.group(0))
        return f"\x00{len(anios) - 1}\x00"
    t = _ANIOS.sub(guardar, _MAIL.sub("[mail]", texto or ""))
    t = _TELEFONO.sub(_tel, t)
    return re.sub(r"\x00(\d+)\x00", lambda m: anios[int(m.group(1))], t)


def perfil_para_ia(perfil: dict) -> str:
    """Perfil ANÓNIMO para la IA: edad, zona, experiencia, estudios, herramientas y criterios.

    Nunca manda `resumen_perfil` (tiene nombres de empleadores); sólo `ia.resumen_anonimo`,
    que se escribe sin nombre, mail, teléfono, dirección ni empresas."""
    ia = perfil.get("ia") or {}
    f = perfil.get("formacion") or {}
    al = perfil.get("alertas") or {}
    lineas = [
        f"Edad: {perfil.get('edad') or 'sin dato'} años.",
        "Vive en: zona norte del GBA (Buenos Aires, Argentina); puede mudarse.",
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
    ]
    if ia.get("resumen_anonimo"):
        lineas += ["", anonimizar(str(ia["resumen_anonimo"]).strip())]
    return "\n".join(lineas)


def activo() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY", "").strip())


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


_TIPO_ALERTA = {   # alerta de la IA -> prefijos de las alertas de reglas que ya la cubren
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

# ───────────────────────────── Gemini ─────────────────────────────


class Limite(Exception):
    """429 (límite del nivel gratis) o 503 (modelo saturado): conviene esperar y reintentar.
    `espera` = segundos sugeridos por Google (si los dio)."""
    def __init__(self, espera: float | None = None, detalle: str = ""):
        super().__init__(detalle or "429")
        self.espera = espera
        self.detalle = detalle


def _cliente_gemini():
    from google import genai               # import tardío: sólo si hay key
    from google.genai import types
    return genai.Client(
        api_key=os.environ["GEMINI_API_KEY"].strip(),
        # sin reintentos automáticos: el reintento (uno solo) lo maneja este módulo
        http_options=types.HttpOptions(timeout=90_000, retry_options=types.HttpRetryOptions(attempts=1)),
    )


def _espera_429(err) -> float | None:
    """Lee el retryDelay ("30s") del error 429, si viene."""
    try:
        detalles = (getattr(err, "details", None) or {}).get("error", {}).get("details", [])
    except AttributeError:
        detalles = []
    for d in detalles or []:
        m = re.match(r"^(\d+(?:\.\d+)?)s$", str(d.get("retryDelay", "")))
        if m:
            return float(m.group(1))
    return None


def _pedir(cliente, modelo: str, system: str, texto: str) -> tuple[dict | str, tuple[int, int]]:
    """Un pedido a Gemini. Devuelve (dict con la respuesta | motivo de falla, (tokens_in, tokens_out)).
    Lanza Limite ante un 429."""
    from google.genai import errors, types
    try:
        r = cliente.models.generate_content(
            model=modelo,
            contents=texto,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=_ESQUEMA,
                max_output_tokens=8192,
            ),
        )
    except errors.APIError as e:
        if getattr(e, "code", None) in (429, 503):
            raise Limite(_espera_429(e), f"{e.code}: " + re.sub(r"\s+", " ", str(getattr(e, "message", "") or e))[:200]) from None
        msg = re.sub(r"\s+", " ", str(getattr(e, "message", "") or e))[:200]
        return f"error {getattr(e, 'code', '')} {getattr(e, 'status', '') or ''}: {msg}".strip(), (0, 0)
    except Exception as e:  # noqa: BLE001 - red, timeout: queda sin revisión
        return f"error {type(e).__name__}: {re.sub(r'\s+', ' ', str(e))[:200]}", (0, 0)

    u = getattr(r, "usage_metadata", None)
    uso = ((getattr(u, "prompt_token_count", 0) or 0),
           (getattr(u, "candidates_token_count", 0) or 0) + (getattr(u, "thoughts_token_count", 0) or 0))
    cand = (getattr(r, "candidates", None) or [None])[0]
    fin = str(getattr(cand, "finish_reason", "") or "")
    if "MAX_TOKENS" in fin:
        return "respuesta cortada", uso
    if fin and "STOP" not in fin and "FINISH_REASON_UNSPECIFIED" not in fin:
        return f"sin respuesta ({fin.split('.')[-1]})", uso
    try:
        data = json.loads(r.text or "")
        if not isinstance(data, dict) or data.get("veredicto") not in (VA, NO_VA):
            raise ValueError
    except (ValueError, TypeError):
        return "respuesta ilegible", uso
    return data, uso


def _anotar(log: dict, detalle: str) -> None:
    """Guarda hasta 4 errores distintos (sin datos personales) para diagnosticar."""
    errores = log.setdefault("errores", [])
    if detalle and detalle not in errores and len(errores) < 4:
        errores.append(detalle)


def revisar(pares: list[tuple[Aviso, Evaluacion]], perfil: dict, log: dict, cliente=None, dormir=time.sleep) -> None:
    """Revisa in-place los avisos que las reglas dejaron en VA. Siempre deja un resultado en cada uno.

    Reparto del nivel gratis (por proyecto: Flash 5/min y 20/día; Flash-Lite 15/min y 500/día):
      - los `cupo_flash` mejores (VERDE antes que AMARILLO; CABA/zona norte, remoto, resto) -> Flash
        (principal y, si está saturado, el de respaldo);
      - el resto, y lo que Flash no pudo revisar -> Flash-Lite;
      - si también falla -> AMARILLO "Sin revisión IA".
    """
    candidatos = [(a, e) for a, e in pares if e.veredicto == VA]
    log.update({"candidatos": len(candidatos), "revisados": 0, "va": 0, "no_va": 0, "sin_revision": 0,
                "limites_429": 0, "tokens_entrada": 0, "tokens_salida": 0, "costo_usd": 0, "por_modelo": {}})
    if not candidatos:
        return
    if cliente is None and not activo():
        for _, e in candidatos:
            _sin_revision(e, "falta GEMINI_API_KEY")
        log["sin_revision"] = len(candidatos)
        log["estado"] = "sin key: los VA quedan AMARILLO"
        return

    ia = perfil.get("ia") or {}
    principal = os.environ.get("GEMINI_MODEL", "").strip() or ia.get("modelo") or MODELO_POR_DEFECTO
    if not str(principal).startswith("gemini"):
        principal = MODELO_POR_DEFECTO          # un "claude-…" viejo en el perfil no aplica
    flash = [principal] + [m for m in (ia.get("modelos_respaldo") or MODELOS_RESPALDO)
                           if str(m).startswith("gemini") and m != principal]
    lite = str(ia.get("modelo_lite") or MODELO_LITE)
    cupo_flash = int(ia.get("cupo_flash", 18))
    tope = int(ia.get("max_avisos_por_corrida") or 150)
    pausa = {"flash": float(ia.get("pausa_flash", 13)), "lite": float(ia.get("pausa_lite", 5))}
    if cliente is None:
        cliente = _cliente_gemini()
    system = _INSTRUCCIONES + "\n\nPERFIL (anónimo) DE LA CANDIDATA:\n" + perfil_para_ia(perfil)

    # Los mejores primero: así el cupo de Flash va a los que más importan.
    orden = perfil.get("orden_area") or {}
    candidatos.sort(key=lambda p: (bool(p[1].huecos), p[1].prioridad, orden.get(p[1].area, 9)))

    estado = {"primera": True, "flash_usados": 0, "lite_429_seguidos": 0}

    def llamar(modelo: str, tipo: str, texto: str):
        """Un pedido con su pausa; ante 429/503 espera y reintenta UNA vez. None si no se pudo."""
        if not estado["primera"]:
            dormir(pausa[tipo])
        estado["primera"] = False
        for intento in (1, 2):
            try:
                return _pedir(cliente, modelo, system, texto)
            except Limite as lim:
                log["limites_429"] += 1
                _anotar(log, f"{modelo}: {lim.detalle}")
                if intento == 1:
                    dormir(min(max(lim.espera or 20, 5), 90))   # sin dato de Google (503): 20 s
        return None

    for n, (aviso, ev) in enumerate(candidatos):
        if n >= tope:
            _sin_revision(ev, f"superó el tope de {tope} avisos por corrida")
            log["sin_revision"] += 1
            continue
        texto = _texto_aviso(aviso, ev)
        res, uso, usado = None, (0, 0), None

        if estado["flash_usados"] < cupo_flash and flash:
            estado["flash_usados"] += 1
            while flash and res is None:
                r = llamar(flash[0], "flash", texto)
                if r is None:                        # saturado / sin cupo: no se insiste con ese modelo
                    log.setdefault("cambios_de_modelo", []).append(f"{flash[0]} -> {flash[1] if len(flash) > 1 else lite}")
                    flash.pop(0)
                else:
                    res, uso = r
                    usado = flash[0]

        if res is None:
            if estado["lite_429_seguidos"] >= 3:
                _sin_revision(ev, "límite del nivel gratis (429)")
                log["sin_revision"] += 1
                continue
            r = llamar(lite, "lite", texto)
            if r is None:
                estado["lite_429_seguidos"] += 1
                _sin_revision(ev, "límite del nivel gratis (429)")
                log["sin_revision"] += 1
                continue
            estado["lite_429_seguidos"] = 0
            res, uso = r
            usado = lite

        log["tokens_entrada"] += uso[0]
        log["tokens_salida"] += uso[1]
        if not isinstance(res, dict):
            _sin_revision(ev, res.split(":")[0])          # en la hoja, sólo el tipo de falla
            log["sin_revision"] += 1
            _anotar(log, f"{usado}: {res}")
            continue
        log["revisados"] += 1
        log["por_modelo"][usado] = log["por_modelo"].get(usado, 0) + 1
        _sumar_alertas(ev, res.get("alertas") or [])
        if res["veredicto"] == NO_VA:
            log["no_va"] += 1
            ev.veredicto, ev.cv, ev.huecos, ev.huecos_detalle = NO_VA, None, [], []
            ev.motivo = "Revisión IA: " + (str(res.get("motivo") or "no va")).strip()
            ev.revision_ia = NO_VA
        else:
            log["va"] += 1
            ev.revision_ia = VA
        ev.revisado_por = f"reglas + {usado}"
    log["modelo"] = principal
    log["modelo_lite"] = lite
