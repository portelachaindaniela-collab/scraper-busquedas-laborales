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
  const propsObj = Object.assign({ RADAR_TOKEN: "completo", RADAR_WEB_TOKEN: "web" }, props || {});
  const ctx = {
    SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: n => hojas[n] || null, insertSheet: n => (hojas[n] = new Hoja([])) }) },
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => propsObj[k] ?? null, setProperty: (k, v) => { propsObj[k] = v; } }) },
    LockService: { getScriptLock: () => ({ tryLock: () => true, releaseLock() {} }) },
    ContentService: { MimeType: { JSON: "json" }, createTextOutput: s => ({ setMimeType() { return JSON.parse(s); } }) },
    Utilities: { formatDate: (d, tz, f) => { const p = new Intl.DateTimeFormat("es-AR", { timeZone: tz, day: "2-digit", month: "2-digit" }).formatToParts(d); return p.find(x => x.type === "day").value.padStart(2, "0") + "/" + p.find(x => x.type === "month").value.padStart(2, "0"); } },
    ScriptApp: { getProjectTriggers: () => [], newTrigger: () => ({ timeBased: () => ({ everyHours: () => ({ create() {} }) }) }) },
    Gmail: { Users: { Messages: {
      list: (u, o) => ({ messages: mails.filter(m => o.q.includes(m.tipo === "linkedin" ? "from:linkedin.com" : "in:sent")).map((m, i) => ({ id: m.tipo + i })) }),
      get: (u, id) => { const tipo = id.replace(/\d+$/, ""), m = mails.filter(x => x.tipo === tipo)[+id.match(/\d+$/)[0]];
        return { internalDate: String(m.fecha), payload: { headers: Object.entries(m.headers).map(([name, value]) => ({ name, value })) } }; },
    } } },
    JSON, Date, String, Number, Array, Math, Object, RegExp, Intl,
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "apps_script", "Radar.gs"), "utf8"), ctx);
  const post = b => ctx.doPost({ postData: { contents: JSON.stringify(b) } });
  return { ctx, hojas, post, props: propsObj };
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

console.log(fallas ? `\n${fallas} falla(s)` : "\nTodo OK");
process.exit(fallas ? 1 : 0);
