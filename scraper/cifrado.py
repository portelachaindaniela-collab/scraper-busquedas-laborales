"""Cifrado del detalle que se publica en la web.

El repo y GitHub Pages son públicos: el análisis (motivo, huecos, CV, alertas,
semáforo, sueldo) se publica CIFRADO en docs/detalle.json y la web lo descifra
en el navegador con la contraseña (Web Crypto).

  clave = PBKDF2-HMAC-SHA256(contraseña, salt de 16 bytes, 600.000 iteraciones) -> 256 bits
  datos = AES-256-GCM(clave, iv de 12 bytes, JSON en UTF-8)

La contraseña viene del secret RADAR_WEB_PASSWORD y nunca se escribe en disco.
"""
from __future__ import annotations

import base64
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ITERACIONES = 600_000
VERSION = 1


class ContrasenaIncorrecta(Exception):
    pass


def _clave(contrasena: str, salt: bytes, iteraciones: int) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iteraciones)
    return kdf.derive(contrasena.encode("utf-8"))


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def cifrar(obj, contrasena: str) -> dict:
    salt, iv = os.urandom(16), os.urandom(12)
    datos = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ct = AESGCM(_clave(contrasena, salt, ITERACIONES)).encrypt(iv, datos, None)
    return {
        "v": VERSION, "kdf": "PBKDF2-SHA256", "iteraciones": ITERACIONES, "cifrado": "AES-256-GCM",
        "salt": _b64(salt), "iv": _b64(iv), "datos": _b64(ct),
    }


def descifrar(sobre: dict, contrasena: str):
    try:
        clave = _clave(contrasena, base64.b64decode(sobre["salt"]), int(sobre["iteraciones"]))
        datos = AESGCM(clave).decrypt(base64.b64decode(sobre["iv"]), base64.b64decode(sobre["datos"]), None)
    except InvalidTag:
        raise ContrasenaIncorrecta("la contraseña no coincide con la del detalle publicado") from None
    return json.loads(datos.decode("utf-8"))
