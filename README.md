# Radar Laboral

Un buscador de avisos de trabajo que **corre solo de lunes a viernes** (una rutina por portal
y una rutina final que junta todo; ver *Rutinas por portal*), revisa varios
portales de empleo, **abre cada aviso completo y lo evalúa como lo haría una persona**:
lee responsabilidades y requisitos, y da un veredicto **VA / NO VA**. Para los que van
sugiere qué CV usar y qué requisitos no cumplís (huecos).

- La **web** (GitHub Pages) muestra el veredicto y el link de cada aviso. El **análisis
  completo** (semáforo, motivo, huecos, CV, sueldo y alertas) se publica **cifrado** y
  la web lo descifra en el navegador con una contraseña.
- El mismo detalle va también a una **hoja privada de Google Sheets**.
- Tus datos personales (perfil, herramientas, años de experiencia) **no se suben al
  repo**: viven en un secret de GitHub.

Ejemplo funcionando: <https://portelachaindaniela-collab.github.io/scraper-busquedas-laborales/>

---

## Rutinas por portal (cómo corre desde ahora)

De **lunes a viernes**, una rutina por portal, escalonadas, y una rutina final:

| Hora (Argentina) | Workflow | Qué hace |
|---|---|---|
| 8:03 | `portal-computrabajo` | lee Computrabajo (directo; si Cloudflare bloquea, con navegador) |
| 8:10 | `portal-bumeran` | lee Bumeran (directo, API) |
| 8:17 | `portal-zonajobs` | lee ZonaJobs (directo, API) |
| 8:24 | `portal-linkedin` | lee LinkedIn (directo; si bloquea, con navegador) |
| 8:31 | `portal-getonbrd` | lee Get on Board (directo, API) |
| 8:38 | `portal-weremoto` | lee WeRemoto (directo) |
| — | `portal-indeed` | **apagado** (bloquea con verificación anti-bots); se prende en `busquedas.yml` |
| 9:47 | `consolidar` | junta todo, saca duplicados, filtra, escribe la planilla y manda el resumen |

GitHub puede demorar los horarios programados. Si un portal termina después de la rutina
final, su archivo queda en la bandeja y entra en el resumen del día siguiente.

**Perfil por persona:** `config/personas/<persona>.yml` (roles, palabras clave, zonas en
orden, modalidad, piso de sueldo, si acepta sábados y las frases que descartan). Todas las
rutinas leen de ahí. Para sumar a alguien: copiar `config/personas/plantilla.yml`,
completarlo y poner `activo: true`. El repo es público: no poner mail, teléfono ni dirección.

**Cómo lee cada portal** (`lectura` en `config/busquedas.yml`): `directa` (pedido HTTP),
`navegador` (Chromium headless con Playwright) o `auto` (directa y, si el portal bloquea,
navegador). El navegador no resuelve captchas: si el portal pide verificación, queda como falla.

**Filtros:** avisos de los últimos `ventana_dias` (3); el título tiene que tener alguna
palabra clave; el link tiene que abrir el aviso (404 o "ya no está disponible" no entran);
se descarta lo que diga alguna frase de `descartar_si_dice` (roles comerciales: prospectar,
vendedor/a, ejecutivo/a de ventas, asesor/a comercial…; "venta" sola no descarta), la
modalidad no aceptada y los sábados si `acepta_sabados: false`. Sin sueldo en el aviso:
«no indica remuneración» (nunca se inventa).

**Roles secundarios** (`roles_secundarios` / `palabras_clave_secundarias`: deportes, prensa,
eventos, producción, medios): se buscan y entran, pero van después de los principales en la
planilla, y el top 5 del resumen los usa sólo si no alcanzan los principales.

**Piso de sueldo:** el valor NO está en el repo (es público). Va en el secret de GitHub
`PISO_SUELDO` (neto mensual en pesos; el perfil sólo nombra el secret en `piso_sueldo_secret`).
Si el aviso dice "neto" / "en mano" se compara contra ese valor; si dice "bruto" o no aclara,
contra valor ÷ 0,83 (17% de descuentos de ley), redondeado para abajo a miles. Si el secret
no está cargado, no se filtra por sueldo.

**Bandeja y duplicados:** cada rutina deja `data/bandeja/<persona>/<fecha>_<portal>.json`
(aunque falle, con el error). La rutina final saca duplicados por **empresa + puesto**
normalizados (minúsculas, sin tildes, sin espacios dobles), no por link, y contra lo ya
mandado (`data/vistos/<persona>.json`, 90 días).

**Planilla:** una pestaña por persona (`pestana` del perfil) con
`Fecha | Puesto | Empresa | Zona | Modalidad | Sueldo | Pide sábados | Portal | Link | Estado`.
«Pide sábados» es una casilla; Estado es un desplegable (nueva / vista / descartada). En las
descartadas, el motivo queda como nota en la celda Estado.

**Resumen diario:** un mail por persona, desde la cuenta dueña de la planilla (Apps Script,
gratis): cuántas nuevas, de qué portales, un top 5 variado y qué portal falló, trajo 0 o no
llegó. Si no hay nada nuevo y ningún portal falló, no se manda. Para mandarlo a otro mail:
propiedad del script `RESUMEN_MAIL_<PERSONA>` (ej. `RESUMEN_MAIL_DEBI`). Si la planilla o el
mail fallan, el workflow queda en rojo (GitHub avisa por mail) y la bandeja se reintenta.

**Radar de siempre:** con `radar_legado: true`, las ofertas nuevas siguen pasando también
por el evaluador VA / NO VA, la hoja «Radar» y la web, como hasta ahora.

Probar un portal o la rutina final sin tocar el repo ni la planilla:

```bash
python -m scraper.rutina_portal computrabajo --prueba
python -m scraper.consolidar --prueba
```

---

## Cómo funciona cada corrida

1. Busca cada término de `config/busquedas.yml` en cada portal activo.
2. Descarta duplicados: el mismo link ya evaluado (`data/historial.json`, 90 días) y
   el mismo aviso publicado en varios portales (empresa + título).
3. **Abre cada aviso completo** (en LinkedIn con pausas, tope de 60 por corrida y corte
   si bloquea; lo que falta queda en `data/pendientes.json` para la próxima).
4. Lo evalúa con las reglas de `config/reglas.yml` y tu perfil → VA / NO VA.
5. Escribe la hoja de la planilla, la web y el historial.

### Reglas (resumen)

| Regla | Resultado |
|---|---|
| Las tareas dicen prospectar, captar clientes/sponsors, cerrar ventas, SDR/BDR, setter/closer… (o el título es comercial) | NO VA |
| El puesto principal es community manager / social media (moderar redes como una tarea más sí va) | NO VA |
| Implica aparecer en cámara o hacer vlogs (avatares de IA sí van) | NO VA |
| Puesto de otro rubro (operario, gastronomía, IT, ingeniería…) o producción industrial | NO VA |
| Un requisito **excluyente** que no cumplís: herramienta, título de otro campo, sector, edad, años muy por encima | NO VA |
| Más de `max_huecos_tecnicos` requisitos técnicos que no tenés, aunque no digan "excluyente" | NO VA |
| Inglés | nunca descarta: es hueco |
| Distancia | nunca descarta: ordena (CABA/zona norte → remoto → resto) |

Semáforo de la planilla: **VERDE** (va y cumple todo), **AMARILLO** (va con huecos),
**NEGRO** (no va).

---

## Configuración

| Archivo | Qué tiene | ¿Se publica? |
|---|---|---|
| `config/busquedas.yml` | términos, portales activos, tope de LinkedIn | sí |
| `config/reglas.yml` | qué cuenta como venta, cámara, excluyente, etc. | sí |
| `config/perfil.ejemplo.yml` | modelo del perfil, con datos ficticios | sí |
| `config/perfil.yml` | **tu** perfil (copia local) | **no** (`.gitignore`) |

### Secrets de GitHub (Settings → Secrets and variables → Actions)

| Secret | Para qué | ¿Obligatorio? |
|---|---|---|
| `PERFIL_YML` | el contenido completo de tu `config/perfil.yml` | sí (sin él la corrida se frena) |
| `SHEETS_WEBAPP_URL` | URL de la aplicación web de Apps Script de tu planilla (termina en `/exec`) | no: sin ella no se escribe la planilla |
| `SHEETS_WEBAPP_TOKEN` | clave larga inventada por vos; la misma va en la propiedad `RADAR_TOKEN` del script | no: sin ella no se escribe la planilla |
| `RADAR_WEB_PASSWORD` | contraseña para ver el análisis en la web (se usa para cifrar el análisis y el texto de los avisos) | no: sin ella la web muestra sólo lo básico |
| `PISO_SUELDO` | piso de sueldo NETO mensual en pesos (sólo el número) para la rutina final | no: sin él no se filtra por sueldo |
| `GEMINI_API_KEY` | segundo filtro con Gemini, nivel gratis (sin facturación) | no: sin ella los avisos que pasan las reglas quedan AMARILLO "Sin revisión IA" |

### Web con análisis cifrado

La web se puede **instalar como app** en el celular (tiene manifiesto, ícono y
service worker): en Android, menú ⋮ → *Instalar app*; en iPhone, Safari → *Compartir*
→ *Agregar a pantalla de inicio*. Sin conexión muestra lo último que cargó.

`docs/detalle.json` tiene, por cada aviso, semáforo, motivo, huecos (con su etiqueta:
requisito / se valora / lo usa el puesto), CV, sueldo y alertas. Se cifra con
**AES-256-GCM** y una clave derivada de `RADAR_WEB_PASSWORD` con **PBKDF2-SHA256**
(600.000 iteraciones). La web pide la contraseña y descifra en el navegador
(Web Crypto); puede recordarla en ese dispositivo. Sin contraseña se ve sólo la lista básica.

Alertas a la vista (no cambian el veredicto): sueldo bajo, contrato temporario o a
plazo fijo, fines de semana, presencial lejos y comisiones.

El sueldo se compara en **neto mensual** contra el rango del perfil
(`alertas.sueldo_neto_min` / `sueldo_neto_max`): si el aviso dice "bruto" (o no lo
aclara) se estima el neto restando `descuento_bruto_a_neto` (17%: jubilación, obra
social y PAMI); "neto" o "de bolsillo" se usa tal cual. Debajo del mínimo: alerta
roja; arriba del máximo: etiqueta verde "paga más de tu rango". En dólares o
monotributo no hay alerta. La tarjeta muestra el sueldo como figura y, si se
convirtió, el neto estimado entre paréntesis. Las frases están en `config/reglas.yml`.

Para ver la web completa sin tocar el repo:

```bash
python -m scraper.main --prueba
RADAR_WEB_PASSWORD=una-clave python -m scraper.web_prueba salida/evaluaciones.json /tmp/web
python -m http.server 8000 --directory /tmp/web
```

### Segundo filtro con IA (Gemini, nivel gratis)

Los avisos que las reglas dejan en VERDE o AMARILLO se mandan a Gemini (`gemini-3.8-flash`,
nivel gratis) con la descripción **completa** y un perfil **anónimo** (sin nombre, mail,
teléfono, dirección ni empresas: sólo `ia.resumen_anonimo` y campos como edad o años). Chequea en orden: edad, título excluyente (sin "o
afines"), años de experiencia, community manager como tarea principal, ventas, cámara y
rubro; el inglés y la distancia no descartan. Resultado:

| Reglas | Gemini | Final |
|---|---|---|
| VERDE | VA | **VERDE** |
| AMARILLO | VA | AMARILLO |
| cualquiera | NO VA | **NEGRO** (motivo "Revisión IA: …") |
| cualquiera | falla / se corta / 429 / sin key / tope | AMARILLO ("Sin revisión IA") |

Se prende con el secret `GEMINI_API_KEY` (nivel gratis, sin facturación). Reparto para
entrar en el cupo gratis: los `ia.cupo_flash` (18) mejores avisos del día (VERDE primero,
CABA/zona norte, remoto, resto) van a Flash (`ia.modelo`, con `ia.modelos_respaldo`), con
13 s entre pedidos; el resto, y lo que Flash no pudo revisar, a Flash-Lite (`ia.modelo_lite`)
con 5 s. Ante un 429/503 espera y reintenta una vez; con tres fallas seguidas de Flash-Lite
(cuota del día) el resto queda AMARILLO. Ojo: en el nivel gratis Google puede usar
el contenido enviado para mejorar sus productos; por eso el perfil va anónimo.
Workflows manuales: **probar-ia** (10 casos reales, `tests/casos_reales.json`) y
**reevaluar** (vuelve a abrir y evaluar toda la hoja "Radar"; deja sólo cantidades en
`data/reevaluacion.json`).

### Seguimiento: visto y postulado (automático)

- **Visto:** al tocar un aviso en la web, se registra (fecha y hora) y se manda al
  Apps Script: en la hoja "Radar", «Va - postular…» pasa a «Visto dd/mm». Sin conexión
  queda en cola y se manda solo después. En la web los vistos se ven atenuados.
- **Postulado (Gmail, cada 1 hora):** el Apps Script lee tus mails de LinkedIn «Tu
  solicitud para el puesto de X en Y» y tus mails enviados a contactos de Radar o
  Postulaciones, y marca «Postulada dd/mm». Nunca pisa RECHAZADA ni entrevista.
  Usa Gmail en **solo lectura** (y sólo los encabezados: asunto y destinatarios).
- **Web:** postulados en celeste (de Radar y, por link, de Postulaciones: postulada,
  rechazada o entrevista). Filtro «Sin ver / Vistos / Postulados».

La URL de la aplicación web y su token viajan **dentro** del detalle cifrado: la web
los obtiene sólo después de poner la contraseña. Recomendado: un token aparte sólo
para la web (`SHEETS_WEBAPP_WEB_TOKEN` en GitHub = `RADAR_WEB_TOKEN` en el script),
que puede marcar vistos y leer estados pero no agregar filas.

### Mis postulaciones y seguimiento

Los estados salen **sólo de la planilla**: lo que marca el Gmail (Postulada) y lo que escribís
vos en la columna Estado (Entrevista, RECHAZADA, Oferta…). La web no los cambia.

Arriba de la lista, **Mis postulaciones** junta todas las activas de las hojas «Radar» y
«Postulaciones» (tengan link o no). Cadencia de seguimiento (tomada de career-ops):
a los **7 días** de postularte, o a los **5** de una entrevista sin novedades, aparece
**Hacer seguimiento**. Si mandás un mail a ese contacto 3 días o más después, el Gmail lo
anota solo (` · seguimiento dd/mm`) y el contador vuelve a cero; después de 2 seguimientos
sin respuesta deja de insistir. Filtros: *Hacer seguimiento*, *Entrevistas* y
*Rechazados / descartados*.

### Preparar postulación (CV adaptado, carta, respuestas, entrevista)

Idea tomada de [career-ops](https://github.com/santifer/career-ops), adaptada al Radar y
gratis: el botón **Preparar postulación** de cada aviso que va le pide al Apps Script de la
planilla que arme, con Gemini (nivel gratis) y en un solo pedido:

| Pestaña | Qué tiene |
|---|---|
| **CV** | Tu CV base reordenado y reformulado para el aviso, **sin inventar**: un Google Doc nuevo (editable) y su PDF. Abajo, qué cambió y por qué. |
| **Carta** | 200–300 palabras para mandar por mail o pegar en el formulario, con logros reales del CV. |
| **Respuestas** | 5 preguntas típicas de formulario respondidas; lo que sólo vos sabés (pretensión, fecha de inicio) queda como `[COMPLETAR: …]`. Podés pegar las preguntas del formulario y las responde. |
| **Entrevista** | 8 preguntas probables con qué experiencia tuya usar, cómo encarar lo que te falta y 3 preguntas para hacerles. |
| **Seguimiento** | El mensaje para mandar a la semana, con la fecha en que te postulaste. |

Reglas (de career-ops): empresa, cargo y fechas se copian tal cual; los bullets se reordenan
y se reformulan sin cambiar números; lo que el aviso pide y no tenés va a "huecos", nunca al
CV. Un **chequeo de hechos** compara el CV adaptado con el base y avisa en rojo cualquier
número, empresa, cargo o fecha que no esté en el base. Igual: leé el CV antes de mandarlo.

Queda guardado en la hoja **«Preparación»** (una fila por aviso): la segunda vez se abre al
instante y no gasta cupo. *Rehacer con IA* lo vuelve a armar.

**Privacidad:** a Gemini va tu CV **sin** nombre, mail, teléfono ni LinkedIn (el script los
saca y los vuelve a poner al armar el Doc). Los nombres de empresas sí van, porque son parte
del CV. En el nivel gratis Google puede usar lo enviado para mejorar sus productos.

**Cupo:** un pedido por aviso. La corrida diaria usa casi todo el cupo de Flash del día
(20), así que la preparación suele caer en Flash-Lite (500/día). Si querés que use Flash,
creá la key en **otro proyecto** de Google AI Studio: cada proyecto tiene su propio cupo.

El texto completo de cada aviso que va se publica **cifrado** en `docs/textos.json` (misma
contraseña) y la web lo baja sólo al tocar *Preparar postulación*.

**Configuración** (en el Apps Script de la planilla, además de lo de abajo):

1. Pegá la versión nueva de `apps_script/Radar.gs` y guardá.
2. **Propiedades de la secuencia de comandos**:
   - `GEMINI_API_KEY`: tu key de [Google AI Studio](https://aistudio.google.com/apikey).
   - `CV_DOCS`: qué Google Doc usar para cada CV del Radar, por ejemplo
     `{"Marketing": "https://docs.google.com/document/d/…/edit", "Datos": "…", "Medios": "…", "IA": "…", "Operativo": "…", "EN": "…"}`.
     Las claves son los nombres de `cvs` del perfil. Si falta uno, usa Marketing.
     El Doc tiene que empezar con tu nombre en la primera línea y tus datos de contacto en una de las siguientes.
   - `GEMINI_MODELOS` (opcional): modelos separados por comas, en orden de preferencia.
3. **Implementar → Administrar implementaciones → editar → Versión: Nueva versión.** Google
   va a pedir permisos nuevos: Google Docs (para leer tu CV y crear el adaptado) y
   conectarse a un servicio externo (Gemini).

### Planilla de Google (sin cuenta de servicio)

La planilla se escribe con un **Google Apps Script** que vive dentro de la propia
planilla (`apps_script/Radar.gs`), implementado como aplicación web. No hace falta
la Sheets API ni claves de cuenta de servicio.

El script agrega filas al final de la hoja **Radar** (si no existe, la crea con las
columnas `Fecha | Puesto | Empresa | Zona / Modalidad | Fuente | Link o contacto | Semaforo | Por que | Estado | CV a usar`),
no toca otras hojas ni filas existentes, no repite un link que ya esté, y rechaza
cualquier pedido que no traiga el token.

1. Inventá un token largo (por ejemplo, 40 letras y números al azar).
2. En la planilla: **Extensiones → Apps Script**. Borrá lo que haya en `Código.gs`,
   pegá el contenido de `apps_script/Radar.gs` y guardá.
3. **Configuración del proyecto** (engranaje) → **Propiedades de la secuencia de comandos**
   → agregá `RADAR_TOKEN` con el token.
4. **Implementar → Nueva implementación** → tipo **Aplicación web** →
   *Ejecutar como*: **Yo** · *Quién tiene acceso*: **Cualquier persona** → **Implementar**
   → autorizá los permisos → copiá la **URL de la aplicación web** (termina en `/exec`).
5. En GitHub creá los secrets `SHEETS_WEBAPP_URL` (la URL) y `SHEETS_WEBAPP_TOKEN` (el token).

Para la pestaña por persona y el resumen por mail no hace falta nada más que publicar la
versión nueva del script (Google va a pedir permiso para **enviar mails como vos**).

Si cambiás el script, hay que publicar una versión nueva:
**Implementar → Administrar implementaciones → editar (lápiz) → Versión: Nueva versión**.
Así la URL no cambia.

---

## Portales

| Portal | Cómo lo lee | Nota |
|---|---|---|
| **Bumeran** / **ZonaJobs** | API interna (JSON) + ficha completa de cada aviso | Estable. La ficha trae también edad, experiencia, estudios y sueldo cargados en el formulario. |
| **Computrabajo** | HTML del listado + JSON-LD de cada aviso | Tiene Cloudflare; si bloquea, se anota y se sigue. |
| **Get on Board** | API pública | Trae responsabilidades y requisitos separados. Mucho remoto LatAm. |
| **WeRemoto** | HTML (descripción completa en el listado) | Remoto; muchos en inglés (inglés = hueco, no descarte). |
| **LinkedIn** | endpoint público sin login + apertura de cada aviso | Frágil: bloquea por IP (429). Tope de 60 avisos por corrida; si bloquea se corta y sigue la próxima. |
| **Indeed** | — | **Apagado**: bloquea el scraping (HTTP 403, Cloudflare). |

---

## Desde la terminal

```bash
pip install -r requirements.txt
cp config/perfil.ejemplo.yml config/perfil.yml   # y completalo
python -m scraper.main --portales bumeran --ventana-horas 168 --prueba
pytest
```

`--prueba` no toca `data/`, `docs/` ni la planilla: deja el detalle en
`salida/radar.csv` y `salida/evaluaciones.json` (carpeta ignorada por git).

En Windows, `correr.bat` hace lo mismo con doble clic (necesita `config/perfil.yml`).

## Licencia

MIT — usalo, copialo y modificalo libremente. Ver [LICENSE](LICENSE).
