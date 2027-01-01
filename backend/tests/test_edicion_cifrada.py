"""Correcciones de mensajes que llegan cifradas (`secretEncryptedMessage`, caso del 27/11)."""
import asyncio
import base64
import hashlib
import hmac
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.api.v1 import webhooks
from app.services import edicion_cifrada


def _campo(numero: int, dato: bytes) -> bytes:
    def varint(n):
        salida = b""
        while True:
            byte, n = n & 0x7F, n >> 7
            salida += bytes([byte | (0x80 if n else 0)])
            if not n:
                return salida
    return varint(numero << 3 | 2) + varint(len(dato)) + dato


def _corregido(texto: str, id_original="3AORIGINAL", autor="111@lid", secreto=None):
    secreto = secreto or os.urandom(32)
    # Como lo arma WhatsApp: la llave del mensaje corregido y lo nuevo que quedó escrito
    claro = _campo(2, _campo(1, b"999@lid") + _campo(3, id_original.encode())) + _campo(14, _campo(1, texto.encode()))
    base = hmac.new(bytes(32), secreto, hashlib.sha256).digest()
    llave = hmac.new(base, id_original.encode() + autor.encode() + autor.encode() + b"Message Edit\x01", hashlib.sha256).digest()
    iv = os.urandom(12)
    carga = AESGCM(llave).encrypt(iv, claro, None)
    original = {"key": {"id": id_original, "remoteJid": autor, "fromMe": False},
                "message": {"conversation": "1 de alambre", "messageContextInfo": {"messageSecret": base64.b64encode(secreto).decode()}}}
    edicion = {"key": {"id": "3AEDICION", "remoteJid": autor, "fromMe": False}, "messageType": "secretEncryptedMessage",
               "message": {"secretEncryptedMessage": {"encPayload": base64.b64encode(carga).decode(), "encIv": base64.b64encode(iv).decode(),
                                                      "secretEncType": 2, "targetMessageKey": {"id": id_original, "fromMe": True, "remoteJid": "999@lid"}}}}
    return original, edicion


def test_se_abre_y_queda_como_correccion_del_original():
    original, edicion = _corregido("1 de alambre de pollo con sopa, espagueti y papas")
    abierto = edicion_cifrada.abrir(edicion, original)
    assert webhooks._texto_y_tipo(abierto) == ("1 de alambre de pollo con sopa, espagueti y papas", "text")
    assert webhooks._id_corregido(abierto) == "3AORIGINAL"


def test_sin_el_original_o_con_otra_clave_no_se_abre_y_avisa():
    original, edicion = _corregido("algo")
    assert edicion_cifrada.abrir(edicion, None) is None
    otro = {**original, "message": {"messageContextInfo": {"messageSecret": base64.b64encode(os.urandom(32)).decode()}}}
    assert edicion_cifrada.abrir(edicion, otro) is None
    texto, tipo = webhooks._texto_y_tipo(edicion_cifrada.sin_abrir(edicion))
    assert tipo == "text" and "no se pudo leer" in texto


def test_al_releer_busca_el_original_en_los_mismos_mensajes(monkeypatch):
    original, edicion = _corregido("2 chiles con espagueti")
    monkeypatch.setattr(webhooks, "evolution_mensaje_por_id", lambda *a: (_ for _ in ()).throw(AssertionError("no hacía falta")))
    salida = asyncio.run(webhooks._abrir_ediciones("inst", [original, edicion]))
    assert salida[0] is original
    assert webhooks._texto_y_tipo(salida[1])[0] == "2 chiles con espagueti"


def test_en_vivo_pide_el_original_a_evolution(monkeypatch):
    original, edicion = _corregido("con papas")
    monkeypatch.setattr(webhooks, "evolution_mensaje_por_id", lambda inst, mid: original if mid == "3AORIGINAL" else None)
    salida = asyncio.run(webhooks._abrir_ediciones("inst", [edicion]))
    assert webhooks._texto_y_tipo(salida[0])[0] == "con papas"


def test_los_mensajes_normales_no_se_tocan():
    lista = [{"key": {"id": "1"}, "message": {"conversation": "hola"}}]
    assert asyncio.run(webhooks._abrir_ediciones("inst", lista)) is lista
