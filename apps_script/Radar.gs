/**
 * Radar Laboral — receptor de filas para la hoja "Radar".
 *
 * Se pega en la planilla (Extensiones → Apps Script) y se implementa como
 * aplicación web (Ejecutar como: yo · Quién tiene acceso: cualquier persona).
 *
 * El token NO va escrito acá: se guarda en
 *   Configuración del proyecto (ícono de engranaje) → Propiedades de la secuencia de comandos
 *   Propiedad: RADAR_TOKEN   Valor: el mismo texto que el secret SHEETS_WEBAPP_TOKEN de GitHub
 *
 * Pedido que espera (POST, cuerpo JSON):
 *   { "token": "...", "filas": [[Fecha, Puesto, Empresa, Zona / Modalidad, Fuente,
 *                                Link o contacto, Semaforo, Por que, Estado, CV a usar], ...] }
 *
 * Respuesta (JSON): { "ok": true, "agregadas": N, "repetidas": M }
 *                o  { "ok": false, "error": "..." }
 * (Apps Script siempre responde HTTP 200: el resultado real está en "ok".)
 */

var HOJA = 'Radar';
var ENCABEZADO = ['Fecha', 'Puesto', 'Empresa', 'Zona / Modalidad', 'Fuente',
                  'Link o contacto', 'Semaforo', 'Por que', 'Estado', 'CV a usar'];
var COL_LINK = 6;          // columna F: "Link o contacto"
var MAX_FILAS = 2000;      // tope por pedido

function doPost(e) {
  var datos;
  try {
    datos = JSON.parse((e && e.postData && e.postData.contents) || '');
  } catch (err) {
    return responder_({ ok: false, error: 'el cuerpo no es JSON válido' });
  }

  var esperado = PropertiesService.getScriptProperties().getProperty('RADAR_TOKEN');
  if (!esperado) {
    return responder_({ ok: false, error: 'falta configurar RADAR_TOKEN en las propiedades del script' });
  }
  if (!datos || typeof datos.token !== 'string' || !iguales_(datos.token, esperado)) {
    return responder_({ ok: false, error: 'token inválido' });
  }

  var filas = datos.filas;
  if (!Array.isArray(filas)) {
    return responder_({ ok: false, error: 'falta "filas" (lista de filas)' });
  }
  if (filas.length > MAX_FILAS) {
    return responder_({ ok: false, error: 'demasiadas filas en un pedido (máximo ' + MAX_FILAS + ')' });
  }

  // Un pedido a la vez: evita duplicados si dos corridas escriben juntas.
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) {
    return responder_({ ok: false, error: 'la planilla está ocupada, reintentar' });
  }
  try {
    var hoja = obtenerHoja_();
    var ultima = hoja.getLastRow();
    var yaEstan = {};
    if (ultima > 1) {
      hoja.getRange(2, COL_LINK, ultima - 1, 1).getValues().forEach(function (f) {
        var link = String(f[0]).trim();
        if (link) yaEstan[link] = true;
      });
    }

    var nuevas = [];
    var repetidas = 0;
    filas.forEach(function (fila) {
      if (!Array.isArray(fila)) return;
      var limpia = [];
      for (var i = 0; i < ENCABEZADO.length; i++) {
        limpia.push(seguro_(fila[i]));
      }
      var link = String(limpia[COL_LINK - 1]).trim();
      if (!link || yaEstan[link]) { repetidas++; return; }
      yaEstan[link] = true;          // también evita repetidos dentro del mismo pedido
      nuevas.push(limpia);
    });

    if (nuevas.length) {
      hoja.getRange(hoja.getLastRow() + 1, 1, nuevas.length, ENCABEZADO.length).setValues(nuevas);
    }
    return responder_({ ok: true, agregadas: nuevas.length, repetidas: repetidas });
  } catch (err) {
    return responder_({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}

// Un GET (por ejemplo, abrir la URL en el navegador) no hace nada.
function doGet() {
  return responder_({ ok: false, error: 'usar POST' });
}

function obtenerHoja_() {
  var libro = SpreadsheetApp.getActiveSpreadsheet();
  var hoja = libro.getSheetByName(HOJA);
  if (!hoja) {
    hoja = libro.insertSheet(HOJA);
    hoja.getRange(1, 1, 1, ENCABEZADO.length).setValues([ENCABEZADO]).setFontWeight('bold');
    hoja.setFrozenRows(1);
  } else if (hoja.getLastRow() === 0) {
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
  if (a.length !== b.length) return false;
  var dif = 0;
  for (var i = 0; i < a.length; i++) dif |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return dif === 0;
}

function responder_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
