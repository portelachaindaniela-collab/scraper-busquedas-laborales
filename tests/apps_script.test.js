// Prueba del Apps Script (apps_script/Radar.gs) con una planilla y un Gmail simulados.
// Correr con:  node tests/apps_script.test.js
const fs = require("fs"), path = require("path"), vm = require("vm");

let fallas = 0;
const ok = (c, m) => { console.log((c ? "OK    " : "FALLA ") + m); if (!c) fallas++; };

function Hoja(filas) { this.d = filas.map(f => f.slice()); }
Hoja.prototype.getLastRow = function () { return this.d.length; };
Hoja.prototype.setFrozenRows = function () {};
Hoja.prototype.getRange = function (r, c, nr, nc) {
  const h = this;
  return {
    getDisplayValues() { return this.getValues().map(f => f.map(x => String(x))); },
    getValues() { const o = []; for (let i = 0; i < nr; i++) { const f = []; for (let j = 0; j < nc; j++) f.push((h.d[r - 1 + i] || [])[c - 1 + j] ?? ""); o.push(f); } return o; },
    setValues(v) { v.forEach((f, i) => { h.d[r - 1 + i] = h.d[r - 1 + i] || []; f.forEach((x, j) => h.d[r - 1 + i][c - 1 + j] = x); }); return this; },
    setFontWeight() { return this; },
  };
};

function cargar({ radar, postulaciones, mails, props }) {
  const enc = ["Fecha", "Puesto", "Empresa", "Zona / Modalidad", "Fuente", "Link o contacto", "Semaforo", "Por que", "Estado", "CV a usar"];
  const hojas = { Radar: new Hoja([enc, ...radar]), Postulaciones: new Hoja([enc, ...postulaciones]) };
  const enviados = [];
  const propsObj = Object.assign({ RADAR_TOKEN: "completo", RADAR_WEB_TOKEN: "web" }, props || {});
  const ctx = {
    SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: n => hojas[n] || null, insertSheet: n => (hojas[n] = new Hoja([])) }) },
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => propsObj[k] ?? null, setProperty: (k, v) => { propsObj[k] = v; } }) },
    LockService: { getScriptLock: () => ({ tryLock: () => true, releaseLock() {} }) },
    ContentService: { MimeType: { JSON: "json" }, createTextOutput: s => ({ setMimeType() { return JSON.parse(s); } }) },
    Utilities: { formatDate: (d, tz, f) => { const p = new Intl.DateTimeFormat("es-AR", { timeZone: tz, day: "2-digit", month: "2-digit" }).formatToParts(d); return p.find(x => x.type === "day").value.padStart(2, "0") + "/" + p.find(x => x.type === "month").value.padStart(2, "0"); } },
    ScriptApp: { getProjectTriggers: () => [], newTrigger: () => ({ timeBased: () => ({ everyHours: () => ({ create() {} }) }) }) },
    Gmail: { Users: { Messages: {
      list: (u, o) => ({ messages: mails.filter(m => o.q.includes(m.tipo === "linkedin" ? "from:linkedin.com" : m.tipo === "portal" ? "from:computrabajo.com" : "in:sent")).map(m => ({ id: m.tipo + mails.filter(x => x.tipo === m.tipo).indexOf(m) })) }),
      get: (u, id) => { const tipo = id.replace(/\d+$/, ""), m = mails.filter(x => x.tipo === tipo)[+id.match(/\d+$/)[0]];
        return { internalDate: String(m.fecha), snippet: m.snippet || "", payload: { headers: Object.entries(m.headers).map(([name, value]) => ({ name, value })) } }; },
    } } },
    Session: { getEffectiveUser: () => ({ getEmail: () => "duena@ejemplo.com" }) },
    MailApp: { sendEmail: (para, asunto, cuerpo) => enviados.push({ para, asunto, cuerpo }) },
    JSON, Date, String, Number, Array, Math, Object, RegExp, Intl, Error, encodeURIComponent,
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "apps_script", "Radar.gs"), "utf8"), ctx);
  const post = b => ctx.doPost({ postData: { contents: JSON.stringify(b) } });
  return { ctx, hojas, post, props: propsObj, enviados };
}

const F = (puesto, empresa, link, estado) => ["01/12/2026", puesto, empresa, "CABA", "Bumeran", link, "VERDE", "ok", estado, "Marketing"];
const dia = (d, m) => Date.UTC(2026, m - 1, d, 15);   // 12:00 en Argentina

// ── visto ──
let t = cargar({
  radar: [
    F("Analista de Marketing", "Acme", "https://www.bumeran.com.ar/empleos/a-1.html", "Va - postular en Bumeran"),
    F("Asistente", "Beta", "https://x.com/b", "Postulada 30/11"),
    F("Ventas", "Gamma", "https://x.com/c", "Descartado"),
  ], postulaciones: [], mails: [],
});
let r = t.post({ token: "malo", accion: "visto", vistos: [] });
ok(!r.ok && r.error === "token inválido", "token incorrecto rechazado");
r = t.post({ token: "web", filas: [F("x", "y", "https://z", "Va")] });
ok(!r.ok && /no puede/.test(r.error), "el token de la web NO puede agregar filas");
r = t.post({ token: "web", accion: "visto", vistos: [
  { link: "https://bumeran.com.ar/empleos/a-1.html?utm=x", ts: dia(1, 12) },   // misma clave, otra forma
  { link: "https://x.com/b", ts: dia(1, 12) }, { link: "https://x.com/c", ts: dia(1, 12) }] });
ok(r.ok && r.marcados === 1 && r.recibidos.length === 3, "visto: marca 1 (los otros ya tenían otro estado) -> " + JSON.stringify(r));
ok(t.hojas.Radar.d[1][8] === "Visto 01/12", "Va - postular -> «Visto 01/12»");
ok(t.hojas.Radar.d[2][8] === "Postulada 30/11" && t.hojas.Radar.d[3][8] === "Descartado", "no pisa Postulada ni Descartado");

// ── estado ──
t = cargar({
  radar: [F("A", "B", "https://x.com/1", "Visto 01/12"), F("C", "D", "https://x.com/2", "Va - postular en Bumeran"),
          F("E", "F", "https://x.com/3", "Postulada 30/11")],
  postulaciones: [F("E", "F", "https://x.com/3/", "RECHAZADA 05/12"), F("G", "H", "rrhh@empresa.com", "POSTULADA - sin respuesta"),
                  F("I", "J", "https://otra.com/9", "POSTULADA - sin respuesta")],
  mails: [],
});
r = t.post({ token: "web", accion: "estado" });
ok(r.ok && r.estados["x.com/1"].estado === "Visto 01/12", "estado: Visto de Radar");
ok(!r.estados["x.com/2"], "estado: «Va - postular» no se manda");
ok(r.estados["x.com/3"].estado === "RECHAZADA 05/12", "estado: Postulaciones manda sobre Radar para el mismo link");
ok(r.estados["otra.com/9"] && !Object.keys(r.estados).some(k => k.includes("@")), "estado: incluye links de Postulaciones, no mails sueltos");

// ── Gmail ──
t = cargar({
  radar: [
    F("Analista de Marketing Digital", "Acme S.A.", "https://x.com/1", "Va - postular en LinkedIn"),
    F("Coordinador de Eventos", "Beta", "https://x.com/2", "Visto 01/12"),
    F("Analista de Marketing Digital", "Acme", "https://x.com/3", "RECHAZADA 02/12"),
    F("Responsable de Comunicación", "Gamma", "rrhh@gamma.com.ar", "Va - postular en Computrabajo"),
  ],
  postulaciones: [
    F("Redactora", "Delta", "seleccion@delta.com", "Pendiente"),
    F("Productora", "Epsilon", "talentos@epsilon.com", "Entrevista 03/12"),
  ],
  mails: [
    { tipo: "linkedin", fecha: dia(2, 12), headers: { Subject: "Tu solicitud para el puesto de Analista de Marketing Digital en Acme fue enviada" } },
    { tipo: "linkedin", fecha: dia(2, 12), headers: { Subject: "Tu solicitud para el puesto de Coordinador de Eventos en Beta" } },
    { tipo: "linkedin", fecha: dia(2, 12), headers: { Subject: "Nuevos empleos para vos" } },
    { tipo: "enviado", fecha: dia(3, 12), headers: { To: "RRHH Gamma <RRHH@gamma.com.ar>" } },
    { tipo: "enviado", fecha: dia(3, 12), headers: { To: "seleccion@delta.com", Cc: "talentos@epsilon.com" } },
    { tipo: "enviado", fecha: dia(3, 12), headers: { To: "amiga@gmail.com" } },
  ],
});
r = t.ctx.instalarDisparador();
const R = t.hojas.Radar.d, P = t.hojas.Postulaciones.d;
ok(R[1][8] === "Postulada 02/12", "LinkedIn: «Acme S.A.» coincide con «Acme» -> Postulada 02/12");
ok(R[2][8] === "Postulada 02/12", "LinkedIn: Visto -> Postulada");
ok(R[3][8] === "RECHAZADA 02/12", "LinkedIn: NUNCA pisa RECHAZADA");
ok(R[4][8] === "Postulada 03/12", "Enviados: mail al contacto de Radar -> Postulada 03/12");
ok(P[1][8] === "Postulada 03/12", "Enviados: mail al contacto de Postulaciones -> Postulada");
ok(P[2][8] === "Entrevista 03/12", "Enviados: NUNCA pisa una entrevista");
ok(r.ok && r.resultado.linkedin === 2 && r.resultado.marcadas === 4, "resumen: " + JSON.stringify(r.resultado));
ok(Number(t.props.GMAIL_DESDE) > 0, "guarda desde cuándo revisar la próxima vez");

// ── filas (el robot) sigue igual ──
t = cargar({ radar: [F("A", "B", "https://x.com/1", "Va")], postulaciones: [], mails: [] });
r = t.post({ token: "completo", filas: [F("A", "B", "https://x.com/1", "Va"), F("=C()", "D", "https://x.com/2", "Va")] });
ok(r.ok && r.agregadas === 1 && r.repetidas === 1 && t.hojas.Radar.d[2][1] === "'=C()", "filas: agrega sin repetir y sin fórmulas");

// ── listar / actualizar (re-evaluación) ──
t = cargar({ radar: [
  F("A", "B", "https://x.com/1", "Va - postular en Bumeran"), F("C", "D", "https://x.com/2", "Visto 01/12"),
  F("E", "F", "https://x.com/3", "Descartado"), F("G", "H", "https://x.com/4", "RECHAZADA 02/12")], postulaciones: [], mails: [] });
r = t.post({ token: "web", accion: "listar" });
ok(!r.ok, "el token de la web NO puede listar");
r = t.post({ token: "web", accion: "actualizar", cambios: [] });
ok(!r.ok, "el token de la web NO puede actualizar");
r = t.post({ token: "completo", accion: "listar" });
ok(r.ok && r.filas.length === 4 && r.filas[1]["Estado"] === "Visto 01/12", "listar devuelve las filas con sus columnas");
r = t.post({ token: "completo", accion: "actualizar", cambios: [
  { link: "https://x.com/1", semaforo: "NEGRO", por_que: "Revisión IA: venta.", cv: "", estado: "Descartado" },
  { link: "https://x.com/2", semaforo: "NEGRO", por_que: "Revisión IA: edad.", cv: "", estado: "Descartado" },
  { link: "https://x.com/3", semaforo: "VERDE", por_que: "ok", cv: "Marketing", estado: "Va - postular en Bumeran" },
  { link: "https://x.com/4", semaforo: "NEGRO", por_que: "x", cv: "", estado: "Descartado" }] });
const RR = t.hojas.Radar.d;
ok(r.ok && r.actualizadas === 4 && r.estados_cambiados === 2, "actualizar: " + JSON.stringify(r));
ok(RR[1][6] === "NEGRO" && RR[1][8] === "Descartado", "Va - postular -> NEGRO y Descartado");
ok(RR[2][6] === "NEGRO" && RR[2][8] === "Visto 01/12", "Visto: cambia el semáforo pero NO el estado");
ok(RR[3][6] === "VERDE" && RR[3][8] === "Va - postular en Bumeran" && RR[3][9] === "Marketing", "Descartado -> Va - postular");
ok(RR[4][8] === "RECHAZADA 02/12", "RECHAZADA no se toca");


// ── marcar (lo que marcás vos desde la web) ──
t = cargar({
  radar: [
    F("Analista de Marketing", "Acme", "https://www.bumeran.com.ar/empleos/a-1.html", "Visto 01/12"),
    F("Redactora", "Delta", "https://x.com/d", "RECHAZADA 02/12"),
  ],
  postulaciones: [["01/11/2026", "Coordinadora", "Epsilon", "", "Mail", "rrhh@epsilon.com", "", "", "POSTULADA - sin respuesta", ""]],
  mails: [],
});
r = t.post({ token: "web", accion: "marcar", link: "https://bumeran.com.ar/empleos/a-1.html?x=1", estado: "postulada" });
ok(r.ok && /^Postulada \d\d\/\d\d$/.test(t.hojas.Radar.d[1][8]), "marcar postulada por link (sin www ni parámetros)");
r = t.post({ token: "web", accion: "marcar", link: "https://www.bumeran.com.ar/empleos/a-1.html", estado: "seguimiento" });
ok(r.ok && /^Postulada \d\d\/\d\d · seguimiento \d\d\/\d\d$/.test(t.hojas.Radar.d[1][8]), "seguimiento se agrega al estado");
r = t.post({ token: "web", accion: "marcar", link: "https://x.com/d", estado: "seguimiento" });
ok(!r.ok, "no se puede hacer seguimiento de una rechazada");
r = t.post({ token: "web", accion: "marcar", link: "https://x.com/d", estado: "entrevista" });
ok(r.ok && /^Entrevista/.test(t.hojas.Radar.d[2][8]), "marcar a mano pisa RECHAZADA (lo decidís vos)");
r = t.post({ token: "web", accion: "marcar", hoja: "Postulaciones", fila: 2, puesto: "Coordinadora", estado: "oferta" });
ok(r.ok && /^Oferta/.test(t.hojas.Postulaciones.d[1][8]), "fila sin link: por hoja + fila + puesto");
r = t.post({ token: "web", accion: "marcar", hoja: "Postulaciones", fila: 2, puesto: "Otra cosa", estado: "oferta" });
ok(!r.ok, "si el puesto de esa fila no coincide, no toca nada");
r = t.post({ token: "web", accion: "marcar", link: "https://nuevo.com/z", estado: "postulada", aviso: { puesto: "Nuevo", empresa: "Zeta", portal: "LinkedIn" } });
ok(r.ok && r.agregada && t.hojas.Postulaciones.d[2][1] === "Nuevo" && t.hojas.Postulaciones.d[2][5] === "https://nuevo.com/z", "link desconocido: se agrega en Postulaciones");
r = t.post({ token: "web", accion: "marcar", link: "https://x.com/d", estado: "cualquiera" });
ok(!r.ok, "estado desconocido rechazado");
r = t.post({ token: "web", accion: "estado" });
ok(r.ok && r.postulaciones.filter(p => p.activa).length === 4 && r.postulaciones.some(p => p.puesto === "Coordinadora" && !p.link && p.mail === "rrhh@epsilon.com"), "estado: lista Mis postulaciones (con y sin link, con mail)");
ok(r.estados["x.com/d"] && /^Entrevista/.test(r.estados["x.com/d"].estado), "estado: entrevista por link");

// ── preparar (Gemini y Docs simulados) ──
const CV = ["DANIELA EJEMPLO", "MARKETING · CONTENIDOS", "Vicente López · dani@mail.com · +54 11 1234-5678 · linkedin.com/in/dani",
  "PERFIL", "Marketing con 8 años.", "EXPERIENCIA", "CLUB X | Responsable de Comunicación 04/2016 – 06/2019",
  "Alcance +170% (165.400 cuentas)", "Equipo de 7 personas", "OTRA | Analista 07/2024 – 05/2026"].join("\n");
const paqueteOk = {
  idioma: "es",
  cv: { titular: "Marketing", perfil: "Marketing con 8 años y 99 campañas.", experiencia: [
    { empresa: "CLUB X", cargo: "Responsable de Comunicación", fechas: "04/2016 – 06/2019", bullets: ["Alcance +170% (165.400 cuentas)"] },
    { empresa: "Zeta SA", cargo: "Gerente", fechas: "2020", bullets: ["Hice 05 campañas"] }],
    proyectos: [], competencias: [{ grupo: "X", items: ["Equipo de 7 personas", "PowerPoint"] }], educacion: [], idiomas: "Inglés" },
  cambios: ["x"], carta: "Hola", respuestas: [], entrevista: { preguntas: [], huecos: [], para_preguntar: [] }, seguimiento: "s",
};
let enviados = [], respuestasGemini = [];
t = cargar({ radar: [], postulaciones: [], mails: [], props: { GEMINI_API_KEY: "k", CV_DOCS: JSON.stringify({ Marketing: "https://docs.google.com/document/d/ABCDEFGHIJKLMNOPQRSTUVWX/edit", Datos: "ZZZZZZZZZZZZZZZZZZZZZZZZ" }) } });
t.ctx.DocumentApp = { openById: id => ({ getBody: () => ({ getText: () => (id === "ABCDEFGHIJKLMNOPQRSTUVWX" ? CV : "") }) }) };
t.ctx.UrlFetchApp = { fetch: (url, o) => {
  enviados.push({ url, cuerpo: JSON.parse(o.payload) });
  const [codigo, datos] = respuestasGemini.shift();
  return { getResponseCode: () => codigo, getContentText: () => JSON.stringify(codigo === 200 ? { candidates: [{ finishReason: "STOP", content: { parts: [{ text: JSON.stringify(datos) }] } }] } : { error: { message: "x" } }) };
} };
t.ctx.crearDocCV_ = (cv, base) => { t.base = base; return { id: "DOC1234567890ABCDEFGHIJK", url: "https://docs.google.com/document/d/DOC1234567890ABCDEFGHIJK/edit", pdf: "https://docs.google.com/document/d/DOC1234567890ABCDEFGHIJK/export?format=pdf" }; };
const aviso = { puesto: "Analista", empresa: "Acme", descripcion: "Buscamos analista de marketing con experiencia en redes y contenidos para marca deportiva. ".repeat(3) };
respuestasGemini = [[429, null], [200, paqueteOk]];
r = t.post({ token: "web", accion: "preparar", link: "https://a.com/1", cv: "marketing", aviso });
ok(r.ok && !r.guardado && r.modelo === "gemini-3.6-flash", "preparar: ante 429 pasa al modelo siguiente");
const mandado = enviados[1].cuerpo.contents[0].parts[0].text;
ok(!/DANIELA|EJEMPLO|dani@mail|1234-5678|linkedin\.com\/in/i.test(mandado) && /165\.400/.test(mandado), "a Gemini NO van nombre, mail, teléfono ni LinkedIn (sí los logros)");
ok(t.base.nombre === "DANIELA EJEMPLO" && /dani@mail\.com/.test(t.base.contacto), "nombre y contacto quedan para armar el Doc");
ok(r.paquete.advertencias.some(a => /"99"/.test(a)) && r.paquete.advertencias.some(a => /Zeta SA/.test(a)) && !r.paquete.advertencias.some(a => /165/.test(a)) && r.paquete.advertencias.some(a => /"05"/.test(a)) && r.paquete.advertencias.some(a => /PowerPoint/.test(a)) && !r.paquete.advertencias.some(a => /Equipo de 7/.test(a)),
  "chequeo de hechos: avisa números y empresas que no están en el CV base");
ok(t.hojas["Preparación"] && t.hojas["Preparación"].d.length === 2, "se guarda en la hoja Preparación");
r = t.post({ token: "web", accion: "preparar", link: "https://a.com/1?utm=x", cv: "marketing", aviso });
ok(r.ok && r.guardado && r.doc.id === "DOC1234567890ABCDEFGHIJK" && enviados.length === 2, "la segunda vez devuelve lo guardado sin llamar a Gemini");
r = t.post({ token: "web", accion: "estado" });
ok(r.preparados["a.com/1"] && /DOC1234567890ABCDEFGHIJK/.test(r.preparados["a.com/1"].doc), "estado: marca los avisos ya preparados");
respuestasGemini = [[200, { respuestas: [{ pregunta: "¿Pretensión?", respuesta: "[COMPLETAR: monto]" }] }]];
r = t.post({ token: "web", accion: "responder", link: "https://a.com/1", preguntas: "¿Pretensión?" });
ok(r.ok && r.paquete.respuestas[0].formulario && t.hojas["Preparación"].d.length === 2, "responder: suma respuestas al mismo paquete");
r = t.post({ token: "web", accion: "preparar", link: "https://a.com/2", cv: "marketing", aviso: { puesto: "x", descripcion: "corta" } });
ok(!r.ok && /no pude leer el aviso/.test(r.error), "sin descripción y sin poder bajarla: no prepara");
// aviso viejo de Computrabajo: baja el JobPosting de la página
const jd = "Buscamos Analista de Marketing para gestionar campañas en Meta Ads y contenidos para redes sociales de la marca.";
respuestasGemini = [[200, paqueteOk]];
const fetchGemini = t.ctx.UrlFetchApp.fetch;
t.ctx.UrlFetchApp.fetch = (url, o) => /computrabajo/.test(url)
  ? { getResponseCode: () => 200, getContentText: () => '<html><script type="application/ld+json">' + JSON.stringify({ "@type": "JobPosting", description: "<p>" + jd + "</p>" }) + '</script></html>' }
  : fetchGemini(url, o);
r = t.post({ token: "web", accion: "preparar", link: "https://ar.computrabajo.com/ofertas-de-trabajo/oferta-de-trabajo-de-x-ABC123", cv: "marketing", aviso: { puesto: "Analista", empresa: "Acme" } });
ok(r.ok && enviados[enviados.length - 1].cuerpo.contents[0].parts[0].text.includes(jd), "aviso sin texto guardado: lo baja del portal (JSON-LD)");
t.ctx.UrlFetchApp.fetch = fetchGemini;
respuestasGemini = [[429, null], [429, null], [503, null]];
r = t.post({ token: "web", accion: "preparar", link: "https://a.com/3", cv: "marketing", aviso });
ok(!r.ok && /no pudo/.test(r.error), "sin cupo en ningún modelo: error claro");
t.props.GEMINI_API_KEY = "";
r = t.post({ token: "web", accion: "preparar", link: "https://a.com/4", cv: "marketing", aviso });
ok(!r.ok && /GEMINI_API_KEY/.test(r.error), "sin key: lo dice");


// ── seguimiento automático por mail enviado ──
t = cargar({
  radar: [F("Analista", "Rho", "rrhh@rho.com", "Postulada 01/12"), F("Asistente", "Tau", "tau@tau.com", "Postulada 01/12")],
  postulaciones: [], mails: [
    { tipo: "enviado", fecha: dia(9, 12), headers: { To: "rrhh@rho.com" } },
    { tipo: "enviado", fecha: dia(2, 12), headers: { To: "tau@tau.com" } },
  ],
});
t.ctx.revisarGmail();
ok(/^Postulada 01\/12 · seguimiento 09\/12$/.test(t.hojas.Radar.d[1][8]), "mail enviado 8 días después = seguimiento");
ok(t.hojas.Radar.d[2][8] === "Postulada 01/12", "mail al día siguiente no cuenta como seguimiento");
t.ctx.revisarGmail();
ok(t.hojas.Radar.d[1][8].split("seguimiento").length === 2, "no se anota dos veces el mismo seguimiento");


// ── mails de los portales al postularte ──
t = cargar({
  radar: [
    ["01/12/2026", "Analista de Marketing – Marketing Distribución", "DIFFUPAR S.A.", "CABA", "Bumeran", "https://www.bumeran.com.ar/empleos/x-1118694360.html", "VERDE", "", "Va - postular en Bumeran", "Marketing"],
    ["01/12/2026", "Asistente de Marketing", "Stopcar", "Morón", "Computrabajo", "https://ar.computrabajo.com/ofertas-de-trabajo/x-1", "AMARILLO", "", "Va - postular en Computrabajo", "Marketing"],
    ["01/12/2026", "Asistente de Marketing", "Otra", "CABA", "Bumeran", "https://www.bumeran.com.ar/empleos/y-2.html", "VERDE", "", "Va - postular en Bumeran", "Marketing"],
    ["01/12/2026", "Jefa de Comunicación", "Z", "CABA", "LinkedIn", "https://ar.linkedin.com/jobs/view/1", "VERDE", "", "Va - postular en LinkedIn", "Marketing"],
  ], postulaciones: [], mails: [
    { tipo: "portal", fecha: dia(10, 12), headers: { Subject: "Ya recibieron tu postulación", From: "Bumeran <no_reply@bumeran.com>" },
      snippet: "bumeran Ya estás un paso más cerca de tu nuevo trabajo Te postulaste a Analista de Marketing – Marketing Distribución Ver postulación Te acercamos" },
    { tipo: "portal", fecha: dia(9, 12), headers: { Subject: "Seguimiento de tu postulación para el puesto Asistente de Marketing", From: "postulaciones@computrabajo.com" } },
    { tipo: "portal", fecha: dia(9, 12), headers: { Subject: "Postulación en Indeed: Jefa de Comunicación", From: "indeedapply@indeed.com" } },
  ],
});
t.ctx.revisarGmail();
ok(/^Postulada 10\/12$/.test(t.hojas.Radar.d[1][8]), "Bumeran: «Te postulaste a…» marca Postulada");
ok(/^Postulada 09\/12$/.test(t.hojas.Radar.d[2][8]), "Computrabajo: «Seguimiento de tu postulación para el puesto…» marca Postulada");
ok(/^Va - postular/.test(t.hojas.Radar.d[3][8]), "el mismo puesto en OTRO portal no se toca");
ok(/^Va - postular/.test(t.hojas.Radar.d[4][8]), "Indeed no marca un aviso de LinkedIn con el mismo título");
t = cargar({
  radar: [
    ["01/12/2026", "Responsable de Marketing", "A", "", "Computrabajo", "https://ar.computrabajo.com/a", "VERDE", "", "Va - postular", "Marketing"],
    ["05/12/2026", "Responsable de Marketing", "B", "", "Computrabajo", "https://ar.computrabajo.com/b", "VERDE", "", "Visto 06/12", "Marketing"],
    ["09/12/2026", "Responsable de Marketing", "C", "", "Computrabajo", "https://ar.computrabajo.com/c", "VERDE", "", "Va - postular", "Marketing"],
  ], postulaciones: [], mails: [
    { tipo: "portal", fecha: dia(7, 12), headers: { Subject: "Seguimiento de tu postulación para el puesto Responsable de Marketing", From: "postulaciones@computrabajo.com" } },
  ],
});
t.ctx.revisarGmail();
ok(t.hojas.Radar.d.slice(1).map(f => f[8]).join("|") === "Va - postular|Postulada 07/12|Va - postular", "título repetido: marca uno solo, el más reciente anterior al mail");


// ── estados descartados que escribe la planilla ──
t = cargar({ radar: [
  F("A", "X", "https://x.com/des", "Descartado"), F("B", "X", "https://x.com/cer", "Cerrado 05/12"), F("C", "X", "https://x.com/dup", "Duplicado de fila 3"),
], postulaciones: [], mails: [] });
r = t.post({ token: "web", accion: "estado" });
ok(["x.com/des", "x.com/cer", "x.com/dup"].every(k => r.estados[k]), "estado: manda Descartado, Cerrado y Duplicado a la web");


// ── avisos cerrados ──
t = cargar({ radar: [F("A", "X", "https://x.com/1", "Visto 02/12"), F("B", "X", "https://x.com/2", "Postulada 03/12"), F("C", "X", "https://x.com/3", "Va - postular en LinkedIn")], postulaciones: [], mails: [] });
r = t.post({ token: "completo", accion: "actualizar", cambios: [1, 2, 3].map(n => ({ link: "https://x.com/" + n, estado: "Cerrado 10/12" })) });
ok(t.hojas.Radar.d.slice(1).map(f => f[8]).join("|") === "Cerrado 10/12|Postulada 03/12|Cerrado 10/12", "Cerrado pisa Visto y Va-postular, nunca Postulada");

// ── pestaña por persona (rutina final) ──
t = cargar({ radar: [], postulaciones: [], mails: [] });
const O = (puesto, link, sab, estado) => ["16/12/2026", puesto, "Acme", "Zona norte · San Isidro", "Híbrido", "no indica remuneración", sab, "Bumeran", link, estado];
r = t.post({ token: "web", accion: "ofertas", pestana: "Mis ofertas", filas: [O("A", "https://x.com/1", false, "nueva")] });
ok(!r.ok, "ofertas: el token de la web no puede escribir");
r = t.post({ token: "completo", accion: "ofertas", pestana: "Mis ofertas",
  filas: [O("A", "https://x.com/1", false, "nueva"), O("B", "https://x.com/2", true, "descartada"), O("C", "https://x.com/1?x=1", false, "nueva"), O("=D", "https://x.com/4", false, "rara")],
  notas: ["", "Descartada: dice «venta»", "", ""] });
const h = t.hojas["Mis ofertas"];
ok(r.ok && r.agregadas === 3 && r.repetidas === 1, "ofertas: crea la pestaña y no repite el link");
ok(h.d[0].join("|") === "Fecha|Puesto|Empresa|Zona|Modalidad|Sueldo|Pide sábados|Portal|Link|Estado", "ofertas: encabezado con las 10 columnas");
ok(h.d[2][6] === true && h.d[1][6] === false, "ofertas: «Pide sábados» como verdadero/falso (casilla)");
ok(h.d[3][1] === "'=D" && h.d[3][9] === "nueva", "ofertas: texto que parece fórmula se protege y un estado raro queda «nueva»");
r = t.post({ token: "completo", accion: "ofertas", pestana: "Radar", filas: [] });
ok(!r.ok, "ofertas: no deja escribir en la hoja Radar");
r = t.post({ token: "completo", accion: "ofertas", pestana: "Mis ofertas", filas: [O("A", "https://x.com/1", false, "nueva")] });
ok(r.ok && r.agregadas === 0, "ofertas: en una segunda corrida el mismo link no se repite");

// ── resumen por mail ──
r = t.post({ token: "web", accion: "resumen", asunto: "x", cuerpo: "y" });
ok(!r.ok && t.enviados.length === 0, "resumen: el token de la web no puede mandar mails");
r = t.post({ token: "completo", accion: "resumen", persona: "yo", asunto: "Radar · 3 nuevas", cuerpo: "texto" });
ok(r.ok && t.enviados[0].para === "duena@ejemplo.com", "resumen: va a la dueña de la planilla");
t.props.RESUMEN_MAIL_DEBI = "otra@ejemplo.com";
r = t.post({ token: "completo", accion: "resumen", persona: "debi", asunto: "a", cuerpo: "b" });
ok(r.ok && t.enviados[1].para === "otra@ejemplo.com", "resumen: RESUMEN_MAIL_<PERSONA> cambia el destino");

console.log(fallas ? `\n${fallas} falla(s)` : "\nTodo OK");
process.exit(fallas ? 1 : 0);
