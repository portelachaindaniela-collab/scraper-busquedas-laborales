"""Evaluador por reglas: lee el aviso completo y da un veredicto binario.

    VA     -> con CV sugerido y huecos (requisitos que piden y no cumplís)
    NO VA  -> con el motivo

Las reglas genéricas viven en config/reglas.yml; los datos personales
(herramientas, años, zonas, CVs) en el perfil (ver scraper/perfil.py).
Todo el matching se hace en minúsculas y sin acentos.
"""
from __future__ import annotations

import dataclasses
import re
from typing import Optional

from .modelo import Aviso, normalizar_texto

VA = "VA"
NO_VA = "NO VA"


@dataclasses.dataclass
class Evaluacion:
    veredicto: str                    # "VA" | "NO VA"
    motivo: str                       # una línea
    huecos: list[str]
    cv: Optional[str]                 # sólo si VA
    zona_tipo: str                    # "CABA / zona norte" | "Remoto" | "Resto"
    prioridad: int                    # 1, 2, 3 (según zona_tipo)
    area: str                         # para ordenar dentro de la zona
    sueldo: Optional[str]
    responsabilidades: Optional[str]
    requisitos: Optional[str]
    en_ingles: bool
    revisado_por: str = "reglas"
    # huecos con su etiqueta: [{"texto": ..., "tipo": "requisito" | "se valora" | "lo usa el puesto" | "nota"}]
    huecos_detalle: list = dataclasses.field(default_factory=list)
    alertas: list = dataclasses.field(default_factory=list)
    sueldo_neto: Optional[str] = None     # "≈ $X neto estimado" si se convirtió de bruto
    sueldo_rango: Optional[str] = None    # "bajo" | "ok" | "alto" | None (dólares, monotributo, sin dato)
    revision_ia: Optional[str] = None     # "VA" | "NO VA" | "sin revisión" | None (no se mandó)

    @property
    def semaforo(self) -> str:
        if self.veredicto == NO_VA:
            return "NEGRO"
        if self.revision_ia != VA:
            return "AMARILLO"          # nunca VERDE sin la revisión de IA
        return "AMARILLO" if self.huecos else "VERDE"

    def to_dict(self) -> dict:
        d = dataclasses.asdict(self)
        d["semaforo"] = self.semaforo
        return d


# ─────────────────────────── utilidades ───────────────────────────

def _rx(p: str) -> re.Pattern:
    return re.compile(p, re.IGNORECASE)


def _lista(ps) -> list[re.Pattern]:
    return [_rx(p) for p in (ps or [])]


def _buscar(pats: list[re.Pattern], texto: str) -> Optional[re.Match]:
    for p in pats:
        m = p.search(texto)
        if m:
            return m
    return None


def _recorte(texto: str, n: int = 90) -> str:
    texto = texto.strip(" -•·*:;,.")
    return texto if len(texto) <= n else texto[: n - 1].rstrip() + "…"


_PARTIR = re.compile(r"(?<=[.;!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡•\-])|\s+[•·▪►✓✔]\s*|\s+-\s+(?=[A-ZÁÉÍÓÚÑa-z])")


def partir_lineas(texto: str) -> list[str]:
    """Líneas del aviso (una por ítem/oración), con el texto original."""
    lineas: list[str] = []
    for bloque in (texto or "").split("\n"):
        for parte in _PARTIR.split(bloque):
            parte = parte.strip()
            if parte:
                lineas.append(parte)
    return lineas


# ─────────────────────────── evaluador ───────────────────────────

class Evaluador:
    def __init__(self, reglas: dict, perfil: dict) -> None:
        r, p = reglas, perfil
        self.p = p
        self.venta = _lista(r.get("venta"))
        self.venta_titulo = _lista(r.get("venta_titulo"))
        self.cm_titulo = _rx(r["cm_titulo"])
        self.otros_roles = _rx(r["otros_roles_titulo"])
        self.camara = _lista(r.get("camara"))
        self.camara_titulo = _rx(r["camara_titulo"])
        self.exc_camara = _rx(r.get("excepcion_camara") or "avatar")
        self.ajenos = _lista(r.get("puestos_ajenos"))
        self.prod_titulo = _rx(r["produccion_titulo"])
        self.prod_industrial = _rx(r["produccion_industrial"])
        self.prod_audiovisual = _rx(r["produccion_audiovisual"])
        self.marca_exc = _rx(r["marca_excluyente"])
        self.marca_no_exc = _rx(r["marca_no_excluyente"])
        self.titulo_linea = _rx(r["titulo_linea"])
        self.titulo_univ = _rx(r["titulo_universitario"])
        self.titulo_completo = _rx(r["titulo_completo"])
        self.titulo_en_curso = _rx(r["titulo_acepta_en_curso"])
        self.anios = _lista(r.get("anios_experiencia"))
        self.liderazgo = _rx(r["contexto_liderazgo"])
        self.ctx_empresa = _rx(r["contexto_empresa"])
        self.edad = _lista(r.get("edad"))
        self.ingles = _rx(r["ingles"])
        self.ingles_niveles = [(k, _rx(v)) for k, v in (r.get("ingles_niveles") or {}).items()]
        self.otros_duros = _rx(r["otros_duros"])
        self.remoto_fuerte = _rx(r["remoto_fuerte"])
        self.encabezados = {
            sec: sorted((normalizar_texto(x) for x in xs), key=len, reverse=True)
            for sec, xs in (r.get("encabezados") or {}).items()
        }

        f = p.get("formacion") or {}
        self.f = f
        self.areas = _rx(f.get("areas") or r"(?!x)x")
        self.areas_ajenas = _rx(f.get("areas_ajenas") or r"(?!x)x")
        self.herramientas = {k: _rx(v) for k, v in (p.get("herramientas_no_tengo") or {}).items()}
        self.sectores = _rx(p.get("sectores_sin_experiencia") or r"(?!x)x")
        self.zonas = _rx(p.get("zonas_prioritarias") or r"(?!x)x")
        self.cvs = {k: [normalizar_texto(w) for w in ws] for k, ws in (p.get("cvs") or {}).items()}
        self.orden_area = p.get("orden_area") or {}
        niveles = [k for k, _ in self.ingles_niveles]
        mio = p.get("idioma_ingles") or "intermedio"
        self.nivel_ingles = niveles.index(mio) if mio in niveles else 1

    # ── secciones ──
    def secciones(self, aviso: Aviso) -> tuple[list[tuple[str, str, bool]], Optional[str], Optional[str]]:
        """Devuelve (lineas, responsabilidades, requisitos).

        lineas: [(texto_original, seccion, bloque)] donde seccion es
        "intro" | "responsabilidades" | "requisitos" | "otro", y bloque es
        "exc" (bajo "Requisitos excluyentes"), "soft" (bajo "Se valorará", "Deseable", "Plus") o "".
        """
        texto = aviso.descripcion or ""
        if aviso.responsabilidades or aviso.requisitos:
            # El portal ya las trae separadas (Get on Board): se arman con encabezados.
            partes = []
            if aviso.responsabilidades:
                partes.append("Responsabilidades:\n" + aviso.responsabilidades)
            if aviso.requisitos:
                partes.append("Requisitos:\n" + aviso.requisitos)
            resto = texto
            for x in (aviso.responsabilidades, aviso.requisitos):
                if x:
                    resto = resto.replace(x, "")
            texto = "\n".join(partes + [resto])

        salida: list[tuple[str, str, str]] = []
        seccion, bloque = "intro", ""
        for linea in partir_lineas(texto):
            n = normalizar_texto(linea).strip(" -•·*")
            enc = self._encabezado(n, linea.strip(" -•·*"))
            if enc:
                seccion, resto = enc
                # "Requisitos excluyentes:" -> exc; "Se valorará:" / "Deseable:" / "Plus:" -> soft
                bloque = "soft" if self.marca_no_exc.search(n) else "exc" if self.marca_exc.search(n) else ""
                if not resto:
                    continue
                linea = resto
            salida.append((linea, seccion, bloque))

        resp = "\n".join(l for l, s, _ in salida if s == "responsabilidades") or None
        req = "\n".join(l for l, s, _ in salida if s == "requisitos") or None
        return salida, resp, req

    def _encabezado(self, n: str, original: str) -> Optional[tuple[str, str]]:
        for seccion, claves in self.encabezados.items():
            for k in claves:
                if not n.startswith(k):
                    continue
                cola = n[len(k):]
                if cola and cola[0].isalnum():      # "perfilamiento" no es "perfil"
                    continue
                if ":" in cola:                     # "Tareas a realizar: ..." / "Requisitos: ..."
                    if len(cola.split(":", 1)[0].strip()) <= 25:
                        return seccion, original.split(":", 1)[1].strip() if ":" in original else ""
                    continue
                if len(cola.strip(" -")) <= 22 and len(n) <= 45:   # "Requisitos excluyentes"
                    return seccion, ""
        return None

    # ── evaluación ──
    def evaluar(self, aviso: Aviso) -> Evaluacion:
        titulo = normalizar_texto(aviso.titulo)
        lineas, resp, req = self.secciones(aviso)
        todo = normalizar_texto(" ".join(l for l, _, _ in lineas))
        en_ingles = _es_ingles(aviso.titulo + " " + (aviso.descripcion or ""))
        zona_tipo, prioridad = self._zona(aviso, todo)
        cv, area = self._cv(titulo, todo, en_ingles)
        sueldo = limpiar_sueldo(aviso.salario or _sueldo(lineas))

        def no_va(motivo: str) -> Evaluacion:
            return Evaluacion(NO_VA, motivo, [], None, zona_tipo, prioridad, area, sueldo, resp, req, en_ingles)

        # 1. Venta (responsabilidades + título)
        if m := _buscar(self.venta_titulo, titulo):
            return no_va(f"Es venta: el puesto es comercial («{m.group(0)}» en el título).")
        # Tareas; si el aviso no tiene esa sección, la introducción (nunca requisitos ni beneficios).
        alcance = [normalizar_texto(l) for l, s, _ in lineas if s == "responsabilidades"]
        if not alcance:
            alcance = [normalizar_texto(l) for l, s, _ in lineas if s == "intro"]
        for l in alcance:
            if m := _buscar(self.venta, l):
                return no_va(f"Es venta: en las tareas dice «{_recorte(m.group(0), 50)}».")

        # 2. Puesto de otro rubro / producción industrial
        if m := _buscar(self.ajenos, titulo):
            return no_va(f"Puesto de otro rubro («{m.group(0)}»).")
        if self.prod_titulo.search(titulo) and not self.prod_audiovisual.search(titulo + " " + todo[:1500]):
            que = "industrial/operativa" if self.prod_industrial.search(todo) else "de otro rubro"
            return no_va(f"Producción {que}, no audiovisual ni de contenidos.")

        # 2b. El título es una herramienta que no tenés ("Google Ads Manager", "Analista Power BI")
        for nombre, p in self.herramientas.items():
            if p.search(titulo):
                return no_va(f"El puesto es de {nombre}, que no tenés.")

        # 3. Community manager / social media como puesto principal
        if self._es_cm(titulo):
            return no_va("El puesto principal es community manager / social media.")

        # 4. Cámara / vlog (avatares de IA sí van)
        if m := self.camara_titulo.search(titulo):
            return no_va(f"Implica estar en cámara («{m.group(0)}»).")
        for l, _, _ in lineas:
            n = normalizar_texto(l)
            if (m := _buscar(self.camara, n)) and not self.exc_camara.search(n):
                return no_va(f"Implica aparecer en cámara: «{_recorte(l, 70)}».")

        # 5. Requisitos: excluyentes y huecos
        h = _Huecos()
        for l, sec, bloque in lineas:
            if sec == "otro":
                continue
            n = normalizar_texto(l)
            soft = bloque == "soft" or bool(self.marca_no_exc.search(n))
            exc = (bloque == "exc" or bool(self.marca_exc.search(n))) and not soft
            es_req = sec == "requisitos" or exc
            # tipo de hueco: "req" (requisito obligatorio), "valora" (deseable/plus) o "tarea" (lo usa el puesto)
            tipo = ("valora" if soft else "req") if es_req else "tarea"
            motivo = self._linea(l, n, exc, tipo, h)
            if motivo:
                return no_va(motivo)

        if not (aviso.descripcion or "").strip():
            h.add("El aviso no trae descripción: leelo antes de postular", "otro")
        if en_ingles and not h.tiene_ingles():
            h.add("Inglés (el aviso está en inglés)", "otro")

        # Sólo cuentan los requisitos OBLIGATORIOS (no "se valorará", "deseable", "plus", "suma",
        # ni herramientas que sólo aparecen en las tareas).
        requeridos = h.requeridos()
        tope = self.p.get("max_huecos_tecnicos")
        if tope is not None and len(requeridos) > int(tope):
            return no_va(f"Le faltan {len(requeridos)} requisitos obligatorios del puesto: " + "; ".join(requeridos[:5]) + ".")
        huecos = h.lista()
        exp = (self.p.get("experiencia_por_cv") or {}).get(cv, "")
        motivo = f"{_AREA_TXT.get(area, area)}: encaja con {exp}." if exp else f"{_AREA_TXT.get(area, area)}."
        if not huecos:
            motivo += " Cumplís todos los requisitos que pide."
        ev = Evaluacion(VA, motivo, huecos, cv, zona_tipo, prioridad, area, sueldo, resp, req, en_ingles)
        ev.huecos_detalle = h.detalle()
        return ev

    def _linea(self, l: str, n: str, exc: bool, tipo: str, h: "_Huecos") -> Optional[str]:
        """Revisa una línea. Devuelve motivo de NO VA o agrega huecos."""
        corto = _recorte(l, 80)
        n = _numeros(n)

        # Edad (siempre es filtro duro)
        for p in self.edad:
            if ("experiencia" in n or "experience" in n) and "edad" not in n:
                break
            if m := p.search(n):
                nums = [int(x) for x in m.groups() if x]
                lo, hi = (nums[0], nums[1]) if len(nums) == 2 else (0, nums[0])
                mia = self.p.get("edad")
                if mia:
                    if not lo <= int(mia) <= hi:
                        return f"Pide edad {lo}–{hi} años y tenés {mia}." if lo else f"Pide hasta {hi} años y tenés {mia}."
                else:
                    h.add(f"Pide edad {lo}–{hi} años (cargá tu edad en el perfil)" if lo else f"Pide hasta {hi} años (cargá tu edad en el perfil)", "otro")
                break

        # Años de experiencia
        for p in self.anios:
            if self.ctx_empresa.search(n):
                break
            if (m := p.search(n)) and int(m.group(1)) <= 25:
                pide = int(m.group(1))
                lider = bool(self.liderazgo.search(n))
                tengo = int(self.p.get("liderazgo_anios" if lider else "experiencia_anios") or 0)
                margen = int(self.p.get("margen_anios") or 2)
                que = "liderando equipos" if lider else "de experiencia"
                if pide > tengo + margen:
                    return f"Pide {pide} años {que} y tenés ~{tengo}."
                if pide > tengo:
                    # los años son requisito aunque estén fuera de la sección "Requisitos"
                    h.add(f"Pide {pide} años {que} (tenés ~{tengo})", "req" if tipo == "tarea" else tipo)
                break

        # Inglés: nunca descarta
        if self.ingles.search(n):
            nivel = None
            for i, (nombre, p) in enumerate(self.ingles_niveles):
                if p.search(n):
                    nivel = (i, nombre)
            if nivel is None or nivel[0] > self.nivel_ingles:
                txt = nivel[1].replace("_", " ") if nivel else "nivel no especificado"
                # etiqueta según dónde aparece (requisito / se valora); nunca descarta ni cuenta para el tope
                h.add(f"Inglés {txt} (tenés intermedio)", "req" if tipo == "tarea" else tipo)

        if tipo == "tarea":
            # Fuera de requisitos sólo se anotan herramientas que se usan en el puesto.
            for nombre, p in self.herramientas.items():
                if p.search(n):
                    h.add(nombre, "tarea")
            return None

        # Herramientas
        for nombre, p in self.herramientas.items():
            if p.search(n):
                if exc:
                    return f"Pide {nombre} como excluyente y no lo tenés."
                h.add(nombre, tipo)

        # Título
        if self.titulo_linea.search(n):
            if (m := self.areas_ajenas.search(n)) and not self.areas.search(n):
                if exc:
                    return f"Exige título/formación en {m.group(0)}."
                h.add(f"Pide formación en {m.group(0)}", tipo)
            elif (
                self.titulo_univ.search(n) and self.titulo_completo.search(n)
                and not self.titulo_en_curso.search(n) and not self.f.get("universitario_completo")
            ):
                if exc:
                    return "Exige título universitario completo (tenés la técnica y la licenciatura en curso)."
                h.add("Pide título universitario completo (licenciatura en curso)", tipo)

        # Sector específico excluyente
        if exc and "experiencia" in n and (m := self.sectores.search(n)):
            return f"Exige experiencia en el sector {m.group(0)}."
        if not exc and "experiencia" in n and (m := self.sectores.search(n)):
            h.add(f"Experiencia en {m.group(0)}", tipo)

        # Otros requisitos duros que no se pueden chequear
        if exc and (m := self.otros_duros.search(n)):
            if m.group(0).startswith(("resid", "vivir", "domicilio")):
                h.add(f"Revisar excluyente: pide vivir en la zona («{corto}»); podrías mudarte", "req_info")
            else:
                h.add(f"Revisar excluyente: «{corto}»", "req_info")
        return None

    def _es_cm(self, titulo: str) -> bool:
        m = self.cm_titulo.search(titulo)
        if not m:
            return False
        otro = self.otros_roles.search(titulo)
        # "analista" y similares son genéricos: no cuentan como otro rol
        while otro and otro.group(0) in ("analista",):
            otro = self.otros_roles.search(titulo, otro.end())
        return otro is None or m.start() < otro.start()

    def _zona(self, aviso: Aviso, todo: str) -> tuple[str, int]:
        lugar = normalizar_texto(aviso.ubicacion or "")
        modalidad = normalizar_texto(aviso.modalidad or "")
        if modalidad != "remoto" and self.zonas.search(lugar):
            return "CABA / zona norte", 1
        if modalidad == "remoto" or self.remoto_fuerte.search(todo) or self.remoto_fuerte.search(lugar):
            return "Remoto", 2
        if self.zonas.search(lugar):
            return "CABA / zona norte", 1
        return "Resto", 3

    def _cv(self, titulo: str, todo: str, en_ingles: bool) -> tuple[str, str]:
        t, d = f" {titulo} ", f" {todo} "
        puntos = {
            cv: sum(3 * (w in t) + (w in d) for w in ws)
            for cv, ws in self.cvs.items()
        }
        area = max(puntos, key=lambda k: (puntos[k], -self.orden_area.get(k, 9))) if puntos else "Marketing"
        if not puntos or puntos[area] == 0:
            area = "Marketing"
        return ("EN" if en_ingles else area), area


class _Huecos:
    """Huecos de un aviso, cada uno con su tipo:
    req (requisito obligatorio) > valora (deseable / se valorará / plus) > tarea (lo usa el puesto) ; otro.
    Si el mismo hueco aparece con varios tipos, queda el más fuerte."""

    # req_info: requisito que se muestra como tal pero no cuenta para el tope (excluyentes a revisar)
    _FUERZA = {"req": 3, "req_info": 3, "valora": 2, "tarea": 1, "otro": 0}
    _ETIQUETA = {"valora": " (se valora)", "tarea": " (lo usa el puesto)"}

    def __init__(self) -> None:
        self.d: dict[str, str] = {}

    def add(self, texto: str, tipo: str) -> None:
        if texto not in self.d or self._FUERZA[tipo] > self._FUERZA[self.d[texto]]:
            self.d[texto] = tipo

    def tiene_ingles(self) -> bool:
        return any(k.startswith("Inglés") for k in self.d)

    def requeridos(self) -> list[str]:
        # el inglés nunca descarta: no cuenta para el tope
        return [k for k, t in self.d.items() if t == "req" and not k.startswith("Inglés")]

    _NOMBRE = {"req": "requisito", "req_info": "requisito", "valora": "se valora", "tarea": "lo usa el puesto", "otro": "nota"}

    def _orden(self) -> list[str]:
        # Inglés: un solo hueco (el nivel más alto que pida)
        ingles = [k for k in self.d if k.startswith("Inglés")]
        quitar = set()
        if len(ingles) > 1:
            mejor = next((k for k in ingles if "avanzado" in k), None) or next(
                (k for k in ingles if "alto" in k), None) or next((k for k in ingles if "en inglés" in k), ingles[0])
            quitar = set(ingles) - {mejor}
        return sorted((k for k in self.d if k not in quitar), key=lambda k: -self._FUERZA[self.d[k]])

    def lista(self) -> list[str]:
        return [k + self._ETIQUETA.get(self.d[k], "") for k in self._orden()]

    def detalle(self) -> list[dict]:
        return [{"texto": k, "tipo": self._NOMBRE[self.d[k]]} for k in self._orden()]


_AREA_TXT = {
    "Marketing": "Marketing / contenidos",
    "Medios": "Medios / prensa / producción",
    "Datos": "Datos / calidad / operaciones",
    "IA": "IA / producto digital",
    "Operativo": "Puesto operativo / administrativo",
}

_NUMEROS = {
    "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
    "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "doce": 12, "quince": 15,
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10,
}
_RE_NUM = re.compile(r"\b(" + "|".join(_NUMEROS) + r")\b(?=\s*\(?\d*\)?\s*\+?\s*(anos|years))")


def _numeros(n: str) -> str:
    """'cinco años' -> '5 años' (sólo delante de años/years); 'dos (2) años' -> '2 años'."""
    n = re.sub(r"\s*\(\d{1,2}\)", "", n)
    return _RE_NUM.sub(lambda m: str(_NUMEROS[m.group(1)]), n)


_EN = {"the", "and", "you", "with", "our", "we", "will", "to", "of", "for", "your", "are", "is", "experience", "team"}
_ES = {"de", "la", "el", "que", "y", "con", "para", "los", "las", "en", "experiencia", "equipo", "por", "una", "un"}


def _es_ingles(texto: str) -> bool:
    palabras = re.findall(r"[a-záéíóúñ']+", (texto or "").lower())
    en = sum(w in _EN for w in palabras)
    es = sum(w in _ES for w in palabras)
    return en > 8 and en > es * 1.5


_RE_PLATA = re.compile(r"(?:\$|ars|usd|u\$s|us\$)\s?\d[\d.,]*(?:\s*(?:mil|k))?(?:\s*(?:a|-|–)\s*(?:\$|usd)?\s?\d[\d.,]*(?:\s*(?:mil|k))?)?", re.I)
_RE_SUELDO_CTX = re.compile(r"sueldo|salario|remuneraci|bruto|neto|paga|honorarios|compensaci|salary", re.I)


def limpiar_sueldo(s: Optional[str]) -> Optional[str]:
    """Descarta montos de relleno que cargan algunas empresas: "$1–$2", "$ 1.111.111", "$ 9.999.999"."""
    if not s:
        return None
    nums = [n.replace(".", "").replace(",", "") for n in re.findall(r"\d[\d.,]*", s)]
    nums = [n for n in nums if n.isdigit()]
    def relleno(n: str) -> bool:   # "1111111", "1111109", "9999999" (pero no "1000000" ni "800000")
        if int(n) < 1000:
            return True
        nz = n.replace("0", "")
        return len(nz) >= 4 and max(nz.count(c) for c in set(nz)) >= len(nz) - 1
    if nums and all(relleno(n) for n in nums):
        return None
    en_dolares = re.search(r"usd|u\$s|us\$|dolar|eur", s, re.I)
    if nums and not en_dolares and all(int(n) < 50_000 for n in nums):
        return None   # "$ 2.000" por mes no es un sueldo real en pesos

    return s


def _sueldo(lineas: list[tuple[str, str, bool]]) -> Optional[str]:
    for l, _, _ in lineas:
        if _RE_SUELDO_CTX.search(l) and (m := _RE_PLATA.search(l)):
            return m.group(0).strip()
    return None
