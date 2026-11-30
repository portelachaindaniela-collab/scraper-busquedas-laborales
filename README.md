# Radar Laboral

Un buscador de avisos de trabajo que **corre solo una vez por día**, revisa varios
portales de empleo, **abre cada aviso completo y lo evalúa como lo haría una persona**:
lee responsabilidades y requisitos, y da un veredicto **VA / NO VA**. Para los que van
sugiere qué CV usar y qué requisitos no cumplís (huecos).

- La **web pública** (GitHub Pages) muestra sólo el veredicto y el link de cada aviso.
- El **detalle** (motivo, huecos, CV) va a una **hoja privada de Google Sheets**.
- Tus datos personales (perfil, herramientas, años de experiencia) **no se suben al
  repo**: viven en un secret de GitHub.

Ejemplo funcionando: <https://portelachaindaniela-collab.github.io/scraper-busquedas-laborales/>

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
| `GOOGLE_SERVICE_ACCOUNT_JSON` | clave JSON de una cuenta de servicio de Google con acceso de Editor a tu planilla | no: sin él no se escribe la planilla |
| `ANTHROPIC_API_KEY` | segunda opinión con Claude Haiku (pago, ~US$0,06 por corrida) | no: además está apagado en el perfil (`ia.activada: false`) |

### Planilla de Google

La corrida agrega filas al final de la hoja indicada en el perfil (`google_sheet.hoja`,
por defecto **Radar**). Si la hoja no existe, la crea con las columnas
`Fecha | Puesto | Empresa | Zona / Modalidad | Fuente | Link o contacto | Semaforo | Por que | Estado | CV a usar`.
No toca otras hojas ni filas existentes, y no repite un link que ya esté.

Para conectarla:

1. En <https://console.cloud.google.com/> creá un proyecto, activá **Google Sheets API**,
   y en *IAM y administración → Cuentas de servicio* creá una cuenta de servicio.
2. En esa cuenta: *Claves → Agregar clave → JSON*. Se descarga un archivo.
3. En tu planilla: **Compartir** → pegá el mail de la cuenta de servicio
   (`…@….iam.gserviceaccount.com`) como **Editor**.
4. En GitHub creá el secret `GOOGLE_SERVICE_ACCOUNT_JSON` y pegá el contenido completo del archivo.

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
