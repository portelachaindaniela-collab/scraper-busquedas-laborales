"""Escritura en Google Sheets (hoja "Radar" de tu planilla).

Necesita el secret GOOGLE_SERVICE_ACCOUNT_JSON (la clave JSON de una cuenta de
servicio de Google Cloud con la Sheets API activada) y que la planilla esté
compartida como Editor con el mail de esa cuenta de servicio.

- Si la hoja no existe, la crea con los 10 encabezados.
- Sólo AGREGA filas al final. No toca filas existentes ni otras hojas.
- No duplica: antes de escribir lee los links que ya están en la columna F.
"""
from __future__ import annotations

import json
import os

from .salida import ENCABEZADO


class SheetsNoConfigurado(Exception):
    pass


def escribir(filas: list[list[str]], sheet_id: str, hoja: str) -> int:
    """Agrega las filas que no estén ya (por link). Devuelve cuántas escribió."""
    credenciales = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not credenciales or not sheet_id:
        raise SheetsNoConfigurado("falta GOOGLE_SERVICE_ACCOUNT_JSON o el id de la planilla en el perfil")

    import gspread  # import tardío: sólo hace falta si está configurado

    gc = gspread.service_account_from_dict(json.loads(credenciales))
    libro = gc.open_by_key(sheet_id)
    try:
        ws = libro.worksheet(hoja)
    except gspread.WorksheetNotFound:
        ws = libro.add_worksheet(title=hoja, rows=1000, cols=len(ENCABEZADO))
        ws.append_row(ENCABEZADO, value_input_option="RAW")
        ws.freeze(rows=1)

    col_link = ENCABEZADO.index("Link o contacto") + 1
    ya = set(ws.col_values(col_link))
    nuevas = [f for f in filas if f[col_link - 1] not in ya]
    if nuevas:
        ws.append_rows([[_seguro(c) for c in f] for f in nuevas],
                       value_input_option="USER_ENTERED", insert_data_option="INSERT_ROWS",
                       table_range="A1")
    return len(nuevas)


def _seguro(valor: str) -> str:
    """Evita que un título como '+Marketing' o '=algo' se interprete como fórmula."""
    v = "" if valor is None else str(valor)
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v
