/**
 * Radar Laboral — Apps Script de la planilla (Extensiones → Apps Script).
 *
 * Implementado como aplicación web (Ejecutar como: yo · Acceso: cualquier persona).
 * Todo pedido tiene que traer el token; si no, se rechaza.
 *
 *   Propiedades de la secuencia de comandos (Configuración del proyecto):
 *     RADAR_TOKEN      token completo (el robot de GitHub agrega filas con este)
 *     RADAR_WEB_TOKEN  opcional: token SÓLO para la web (marcar vistos y leer estados,
 *                      no puede agregar filas). Si no existe, la web usa RADAR_TOKEN.
 *
 * Pedidos (POST, cuerpo JSON):
 *   { token, filas: [[...10 columnas...], ...] }        agrega filas a "Radar" sin repetir links
 *   { token, accion: "visto", vistos: [{link, ts}] }      "Va - postular…" -> "Visto dd/mm"
 *   { token, accion: "estado" }                           estados de Radar y Postulaciones por link
 *   { token, accion: "listar" }                           (sólo token completo) filas de Radar para re-evaluar
 *   { token, accion: "actualizar", cambios: [...] }       (sólo token completo) Semaforo / Por que / CV / Estado
 *
 * Gmail (solo lectura, servicio avanzado "Gmail API"):
 *   revisarGmail()       cada 1 hora: marca "Postulada dd/mm" según
 *                        - mails de LinkedIn "Tu solicitud para el puesto de X en Y"
 *                        - mails ENVIADOS a un contacto que figure en Radar o Postulaciones
 *                        Nunca toca una fila con RECHAZADA o entrevista.
 *   instalarDisparador() ejecutarla UNA vez a mano para crear el disparador de cada hora.
 */

var HOJA = 'Radar';
var HOJA_POSTULACIONES = 'Postulaciones';
var ENCABEZADO = ['Fecha', 'Puesto', 'Empresa', 'Zona / Modalidad', 'Fuente',
                  'Link o contacto', 'Semaforo', 'Por que', 'Estado', 'CV a usar'];
var COL_PUESTO = 2, COL_EMPRESA = 3, COL_LINK = 6, COL_ESTADO = 9;
var MAX_FILAS = 2000;
var ZONA = 'America/Argentina/Buenos_Aires';
var PROTEGIDO = /rechaz|entrevist/i;          // nunca se pisa
var YA_POSTULADO = /postulad/i;

// ───────────────────────────── web app ─────────────────────────────

function doPost(e) {
  var datos;
  try {
    datos = JSON.parse((e && e.postData && e.postData.contents) || '');
  } catch (err) {
    return responder_({ ok: false, error: 'el cuerpo no es JSON válido' });
  }
  var props = PropertiesService.getScriptProperties();
  var completo = props.getProperty('RADAR_TOKEN');
  var web = props.getProperty('RADAR_WEB_TOKEN');
  if (!completo) return responder_({ ok: false, error: 'falta configurar RADAR_TOKEN en las propiedades del script' });
  var token = (datos && typeof datos.token === 'string') ? datos.token : '';
  var esCompleto = iguales_(token, completo);
  var esWeb = esCompleto || (web ? iguales_(token, web) : false);
  if (!esWeb) return responder_({ ok: false, error: 'token inválido' });

  var accion = datos.accion || 'filas';
  if ((accion === 'filas' || accion === 'listar' || accion === 'actualizar') && !esCompleto)
    return responder_({ ok: false, error: 'este token no puede hacer eso' });

  var lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) return responder_({ ok: false, error: 'la planilla está ocupada, reintentar' });
  try {
    if (accion === 'filas') return responder_(agregarFilas_(datos.filas));
    if (accion === 'visto') return responder_(marcarVistos_(datos.vistos));
    if (accion === 'estado') return responder_(leerEstados_());
    if (accion === 'listar') return responder_(listar_());
    if (accion === 'actualizar') return responder_(actualizar_(datos.cambios));
    return responder_({ ok: false, error: 'acción desconocida' });
  } catch (err) {
    return responder_({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}

function doGet() {
  return responder_({ ok: false, error: 'usar POST' });
}

function agregarFilas_(filas) {
  if (!Array.isArray(filas)) return { ok: false, error: 'falta "filas" (lista de filas)' };
  if (filas.length > MAX_FILAS) return { ok: false, error: 'demasiadas filas en un pedido (máximo ' + MAX_FILAS + ')' };
  var hoja = obtenerHoja_();
  var ultima = hoja.getLastRow();
  var yaEstan = {};
  if (ultima > 1) {
    hoja.getRange(2, COL_LINK, ultima - 1, 1).getValues().forEach(function (f) {
      var link = String(f[0]).trim();
      if (link) yaEstan[link] = true;
    });
  }
  var nuevas = [], repetidas = 0;
  filas.forEach(function (fila) {
    if (!Array.isArray(fila)) return;
    var limpia = [];
    for (var i = 0; i < ENCABEZADO.length; i++) limpia.push(seguro_(fila[i]));
    var link = String(limpia[COL_LINK - 1]).trim();
    if (!link || yaEstan[link]) { repetidas++; return; }
    yaEstan[link] = true;
    nuevas.push(limpia);
  });
  if (nuevas.length) hoja.getRange(hoja.getLastRow() + 1, 1, nuevas.length, ENCABEZADO.length).setValues(nuevas);
  return { ok: true, agregadas: nuevas.length, repetidas: repetidas };
}

/** Marca "Visto dd/mm" en Radar, sólo si el estado era "Va - postular…". */
function marcarVistos_(vistos) {
  if (!Array.isArray(vistos)) return { ok: false, error: 'falta "vistos"' };
  var hoja = obtenerHoja_();
  var n = hoja.getLastRow() - 1;
  if (n < 1) return { ok: true, marcados: 0, recibidos: [] };
  var links = hoja.getRange(2, COL_LINK, n, 1).getValues();
  var estados = hoja.getRange(2, COL_ESTADO, n, 1).getValues();
  var fila = {};
  links.forEach(function (f, i) { var k = clave_(f[0]); if (k) fila[k] = i; });
  var marcados = 0, recibidos = [];
  vistos.slice(0, 500).forEach(function (v) {
    if (!v || typeof v.link !== 'string') return;
    recibidos.push(v.link);                       // la web lo saca de su cola aunque no haya cambio
    var i = fila[clave_(v.link)];
    if (i === undefined) return;
    var actual = String(estados[i][0]);
    if (!/^va - postular/i.test(actual)) return;  // no pisa Postulada, Visto, Descartado, etc.
    var cuando = new Date(Number(v.ts) || Date.now());
    estados[i][0] = 'Visto ' + Utilities.formatDate(cuando, ZONA, 'dd/MM');
    marcados++;
  });
  if (marcados) hoja.getRange(2, COL_ESTADO, n, 1).setValues(estados);
  return { ok: true, marcados: marcados, recibidos: recibidos };
}

/** Estados por link para la web: Radar (Visto / Postulada / …) y Postulaciones (postulada, rechazada, entrevista). */
function leerEstados_() {
  var out = {};
  var libro = SpreadsheetApp.getActiveSpreadsheet();
  // Ojo: "Va - postular en …" NO es estar postulada (por eso "postulad", no "postul").
  [[HOJA, /^visto|postulad|rechaz|entrevist/i], [HOJA_POSTULACIONES, /postulad|rechaz|entrevist/i]].forEach(function (par) {
    var hoja = libro.getSheetByName(par[0]);
    if (!hoja || hoja.getLastRow() < 2) return;
    var n = hoja.getLastRow() - 1;
    var links = hoja.getRange(2, COL_LINK, n, 1).getValues();
    var estados = hoja.getRange(2, COL_ESTADO, n, 1).getValues();
    for (var i = 0; i < n; i++) {
      var k = clave_(links[i][0]);
      var est = String(estados[i][0]).trim();
      if (!k || k.indexOf('/') < 0 || !par[1].test(est)) continue;   // sólo links (no mails sueltos)
      // Postulaciones manda sobre Radar (es donde se registra rechazo / entrevista)
      if (!out[k] || par[0] === HOJA_POSTULACIONES) out[k] = { estado: est, hoja: par[0] };
    }
  });
  return { ok: true, estados: out };
}

/** Todas las filas de Radar (para re-evaluarlas). */
function listar_() {
  var hoja = obtenerHoja_();
  var n = hoja.getLastRow() - 1;
  if (n < 1) return { ok: true, filas: [] };
  var datos = hoja.getRange(2, 1, n, ENCABEZADO.length).getDisplayValues();
  return { ok: true, filas: datos.map(function (f) {
    var o = {};
    ENCABEZADO.forEach(function (c, i) { o[c] = f[i]; });
    return o;
  }) };
}

/**
 * Actualiza filas de Radar por link: Semaforo, Por que y CV siempre; Estado sólo si la fila
 * seguía en "Va - postular…" o "Descartado" (no pisa Visto, Postulada, RECHAZADA ni entrevista).
 * cambios: [{link, semaforo, por_que, cv, estado}]
 */
function actualizar_(cambios) {
  if (!Array.isArray(cambios)) return { ok: false, error: 'falta "cambios"' };
  var hoja = obtenerHoja_();
  var n = hoja.getLastRow() - 1;
  if (n < 1) return { ok: true, actualizadas: 0 };
  var rango = hoja.getRange(2, 1, n, ENCABEZADO.length);
  var datos = rango.getValues();
  var fila = {};
  datos.forEach(function (f, i) { var k = clave_(f[COL_LINK - 1]); if (k) fila[k] = i; });
  var actualizadas = 0, estados = 0;
  cambios.slice(0, MAX_FILAS).forEach(function (c) {
    if (!c || typeof c.link !== 'string') return;
    var i = fila[clave_(c.link)];
    if (i === undefined) return;
    var f = datos[i];
    if (c.semaforo) f[6] = seguro_(c.semaforo);
    if (typeof c.por_que === 'string') f[7] = seguro_(c.por_que);
    if (typeof c.cv === 'string') f[9] = seguro_(c.cv);
    var actual = String(f[COL_ESTADO - 1]);
    if (c.estado && /^(va - postular|descartado)/i.test(actual) && !PROTEGIDO.test(actual) && actual !== c.estado) {
      f[COL_ESTADO - 1] = seguro_(c.estado);
      estados++;
    }
    actualizadas++;
  });
  if (actualizadas) rango.setValues(datos);
  return { ok: true, actualizadas: actualizadas, estados_cambiados: estados };
}

// ───────────────────────────── Gmail ─────────────────────────────

/** Ejecutar UNA vez a mano: crea el disparador de cada hora (y borra uno viejo si había). */
function instalarDisparador() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'revisarGmail') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('revisarGmail').timeBased().everyHours(1).create();
  return revisarGmail();
}

function revisarGmail() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) return { ok: false, error: 'ocupado' };
  try {
    var props = PropertiesService.getScriptProperties();
    var hace30 = Math.floor(Date.now() / 1000) - 30 * 24 * 3600;
    var desde = Number(props.getProperty('GMAIL_DESDE')) || hace30;
    var ahora = Math.floor(Date.now() / 1000);
    var desdeQ = desde - 3600;                     // una hora de margen: no se pierde nada entre corridas

    var libro = SpreadsheetApp.getActiveSpreadsheet();
    var radar = cargarHoja_(libro.getSheetByName(HOJA));
    var post = cargarHoja_(libro.getSheetByName(HOJA_POSTULACIONES));
    var res = { linkedin: 0, enviados: 0, marcadas: 0 };

    // 1) LinkedIn: "Tu solicitud para el puesto de X en Y"
    buscarMensajes_('from:linkedin.com subject:"Tu solicitud" after:' + desdeQ, ['Subject']).forEach(function (m) {
      var p = puestoEmpresaLinkedIn_(m.headers.Subject || '');
      if (!p) return;
      res.linkedin++;
      res.marcadas += marcarPostulada_(radar, filasPorPuestoEmpresa_(radar, p.puesto, p.empresa), m.fecha);
    });

    // 2) Enviados: destinatario que coincida con un contacto de Radar o Postulaciones
    var porMail = [mailsDeContacto_(radar), mailsDeContacto_(post)];
    buscarMensajes_('in:sent after:' + desdeQ, ['To', 'Cc']).forEach(function (m) {
      var dests = extraerMails_((m.headers.To || '') + ' ' + (m.headers.Cc || ''));
      var hubo = false;
      [radar, post].forEach(function (h, j) {
        dests.forEach(function (d) {
          var filas = porMail[j][d];
          if (filas) { hubo = true; res.marcadas += marcarPostulada_(h, filas, m.fecha); }
        });
      });
      if (hubo) res.enviados++;
    });

    guardarHoja_(radar);
    guardarHoja_(post);
    props.setProperty('GMAIL_DESDE', String(ahora));
    props.setProperty('GMAIL_ULTIMA', JSON.stringify({ cuando: new Date().toISOString(), resultado: res }));
    return { ok: true, resultado: res };
  } finally {
    lock.releaseLock();
  }
}

/** "Tu solicitud para el puesto de Analista de Marketing en Acme fue enviada" -> {puesto, empresa} */
function puestoEmpresaLinkedIn_(asunto) {
  var m = /tu solicitud (?:para el puesto de|al puesto de|para) (.+?) en (.+?)(?:\s+(?:fue|se ha|ha sido)\b.*)?$/i.exec(String(asunto).trim());
  return m ? { puesto: m[1].trim(), empresa: m[2].trim() } : null;
}

function buscarMensajes_(q, cabeceras) {
  var out = [], token = null, vueltas = 0;
  do {
    var opciones = { q: q, maxResults: 100 };
    if (token) opciones.pageToken = token;
    var lista = Gmail.Users.Messages.list('me', opciones);
    (lista.messages || []).forEach(function (ref) {
      var msg = Gmail.Users.Messages.get('me', ref.id, { format: 'metadata', metadataHeaders: cabeceras });
      var h = {};
      ((msg.payload && msg.payload.headers) || []).forEach(function (x) { h[x.name] = x.value; });
      out.push({ headers: h, fecha: new Date(Number(msg.internalDate)) });
    });
    token = lista.nextPageToken;
  } while (token && ++vueltas < 5);
  return out;
}

// ───────────────────────────── utilidades de hoja ─────────────────────────────

function cargarHoja_(hoja) {
  if (!hoja || hoja.getLastRow() < 2) return { hoja: hoja, n: 0, datos: [], cambios: false };
  var n = hoja.getLastRow() - 1;
  return { hoja: hoja, n: n, datos: hoja.getRange(2, 1, n, ENCABEZADO.length).getValues(), cambios: false };
}

function guardarHoja_(h) {
  if (!h.cambios || !h.n) return;
  var col = h.datos.map(function (f) { return [f[COL_ESTADO - 1]]; });
  h.hoja.getRange(2, COL_ESTADO, h.n, 1).setValues(col);   // sólo la columna Estado
}

/** Cambia a "Postulada dd/mm" salvo RECHAZADA / entrevista / ya postulada. Devuelve cuántas cambió. */
function marcarPostulada_(h, filas, fecha) {
  var n = 0;
  (filas || []).forEach(function (i) {
    var actual = String(h.datos[i][COL_ESTADO - 1]);
    if (PROTEGIDO.test(actual) || YA_POSTULADO.test(actual)) return;
    h.datos[i][COL_ESTADO - 1] = 'Postulada ' + Utilities.formatDate(fecha, ZONA, 'dd/MM');
    h.cambios = true;
    n++;
  });
  return n;
}

function filasPorPuestoEmpresa_(h, puesto, empresa) {
  var p = norm_(puesto), e = norm_(empresa), out = [];
  if (!p || !e) return out;
  h.datos.forEach(function (f, i) {
    var fp = norm_(f[COL_PUESTO - 1]), fe = norm_(f[COL_EMPRESA - 1]);
    if (parecido_(fp, p) && parecido_(fe, e)) out.push(i);
  });
  return out;
}

function mailsDeContacto_(h) {
  var out = {};
  h.datos.forEach(function (f, i) {
    extraerMails_(f[COL_LINK - 1]).forEach(function (m) { (out[m] = out[m] || []).push(i); });
  });
  return out;
}

function extraerMails_(texto) {
  return (String(texto).toLowerCase().match(/[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}/g) || []);
}

function norm_(s) {
  return String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/\b(s\.?a\.?|s\.?r\.?l\.?|s\.?a\.?s\.?|inc|ltd|llc)\b/g, ' ')
    .replace(/[^a-z0-9]+/g, ' ').trim();
}

function parecido_(a, b) {
  if (!a || !b) return false;
  if (a === b) return true;
  var corto = a.length < b.length ? a : b, largo = a.length < b.length ? b : a;
  return corto.length >= 5 && largo.indexOf(corto) >= 0;
}

/** Clave de un link para compararlos: sin parámetros, sin "/" final, en minúsculas. */
function clave_(link) {
  var s = String(link || '').trim().toLowerCase();
  if (!s) return '';
  s = s.replace(/^https?:\/\//, '').replace(/^www\./, '').split('#')[0].split('?')[0];
  return s.replace(/\/+$/, '');
}

function obtenerHoja_() {
  var libro = SpreadsheetApp.getActiveSpreadsheet();
  var hoja = libro.getSheetByName(HOJA);
  if (!hoja) hoja = libro.insertSheet(HOJA);
  if (hoja.getLastRow() === 0) {
    hoja.getRange(1, 1, 1, ENCABEZADO.length).setValues([ENCABEZADO]).setFontWeight('bold');
    hoja.setFrozenRows(1);
  }
  return hoja;
}

// Texto que empieza con = + - @ se escribiría como fórmula: se le antepone un apóstrofo.
function seguro_(valor) {
  var v = (valor === null || valor === undefined) ? '' : String(valor);
  if (v.length > 5000) v = v.slice(0, 5000);
  return /^[=+\-@]/.test(v) ? "'" + v : v;
}

// Comparación que no corta en el primer carácter distinto.
function iguales_(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  var dif = 0;
  for (var i = 0; i < a.length; i++) dif |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return dif === 0;
}

function responder_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
