"""Mensajes CORREGIDOS que llegan cifrados (caso Jacqueline, 27/11).

Desde noviembre, cuando un cliente toca "Editar" en WhatsApp, a veces la corrección no llega como `protocolMessage`
con `editedMessage` (eso ya se atiende en `webhooks._edicion`) sino como `secretEncryptedMessage` con
`secretEncType = 2` (MESSAGE_EDIT): el texto nuevo viene cifrado con la clave secreta del mensaje ORIGINAL
(`messageContextInfo.messageSecret`). Evolution 2.3.7 / Baileys no lo abren y el sistema lo guardaba como
"[foto, archivo o sticker]": Jacqueline corrigió "1 de alambre de pollo" a "… con sopa, espagueti y a ese le agrega
papas fritas" y eso nunca se anotó.

Se abre con la misma receta que Baileys usa para los votos de encuesta (`decryptPollVote`): llave = HMAC(HMAC(cero,
secreto), id_original + autor_original + autor_corrección + "Message Edit" + 0x01) y AES-GCM. El resultado es un
mensaje de WhatsApp (protobuf); de ahí se saca el texto sin necesitar las definiciones de WhatsApp.
"""
import base64
import hashlib
import hmac
import itertools
import logging
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

TIPO_EDICION = (2, "MESSAGE_EDIT")


def _bytes(valor) -> Optional[bytes]:
    """Evolution manda los binarios en base64; a veces como {"0": n, "1": n…} o lista de números."""
    if isinstance(valor, str):
        try:
            return base64.b64decode(valor)
        except ValueError:
            return None
    if isinstance(valor, dict) and valor and all(str(k).isdigit() for k in valor):
        return bytes(int(valor[k]) for k in sorted(valor, key=int))
    if isinstance(valor, list) and all(isinstance(x, int) for x in valor):
        return bytes(valor)
    if isinstance(valor, dict) and valor.get("type") == "Buffer" and isinstance(valor.get("data"), list):
        return bytes(valor["data"])
    return None


def cifrada(msg: dict) -> Optional[dict]:
    """El `secretEncryptedMessage` si el mensaje es una corrección cifrada; si no, None."""
    secreto = ((msg.get("message") or {}).get("secretEncryptedMessage")) or None
    if isinstance(secreto, dict) and secreto.get("secretEncType") in TIPO_EDICION and secreto.get("targetMessageKey"):
        return secreto
    return None


def secreto_de(original: dict) -> Optional[bytes]:
    contenido = original.get("message") or {}
    return _bytes((contenido.get("messageContextInfo") or {}).get("messageSecret"))


def _hmac(llave: bytes, dato: bytes) -> bytes:
    return hmac.new(llave, dato, hashlib.sha256).digest()


def descifrar(carga: bytes, iv: bytes, secreto: bytes, id_original: str, autores: Iterable[str]) -> Optional[bytes]:
    """Prueba los autores posibles (el mismo cliente puede venir como número o como código LID). AES-GCM avisa si la
    llave no es la correcta, así que solo una combinación abre."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    autores = [a for a in dict.fromkeys(autores) if a]
    base = _hmac(bytes(32), secreto)
    for creador, editor in itertools.product(autores, autores):
        llave = _hmac(base, id_original.encode() + creador.encode() + editor.encode() + b"Message Edit\x01")
        for aad in (None, f"{id_original}\0{editor}".encode()):
            try:
                return AESGCM(llave).decrypt(iv, carga, aad)
            except Exception:  # noqa: BLE001 (llave equivocada: se prueba la siguiente)
                continue
    return None


def _varint(b: bytes, i: int) -> tuple[int, int]:
    valor = desplazamiento = 0
    while True:
        if i >= len(b) or desplazamiento > 63:
            raise ValueError("varint")
        byte = b[i]
        i += 1
        valor |= (byte & 0x7F) << desplazamiento
        if not byte & 0x80:
            return valor, i
        desplazamiento += 7


def _campos_de_texto(b: bytes) -> list[bytes]:
    """Los campos de largo variable de un protobuf (texto o mensajes anidados). ValueError si no es protobuf."""
    i, salida = 0, []
    while i < len(b):
        clave, i = _varint(b, i)
        tipo = clave & 7
        if tipo == 0:
            _, i = _varint(b, i)
        elif tipo == 1:
            i += 8
        elif tipo == 5:
            i += 4
        elif tipo == 2:
            largo, i = _varint(b, i)
            salida.append(b[i:i + largo])
            i += largo
        else:
            raise ValueError("tipo")
        if i > len(b):
            raise ValueError("corto")
    return salida


def _textos(b: bytes, profundidad: int = 0) -> list[str]:
    try:
        campos = _campos_de_texto(b)
    except ValueError:
        return []
    salida = []
    for dato in campos:
        try:
            texto = dato.decode("utf-8")
            if texto.strip() and all(c.isprintable() or c in "\n\r\t" for c in texto):
                salida.append(texto)
        except UnicodeDecodeError:
            pass
        if profundidad < 6:
            salida += _textos(dato, profundidad + 1)
    return salida


def texto_del_mensaje(claro: bytes, excluir: Iterable[str] = ()) -> Optional[str]:
    """Lo que quedó escrito: el texto más largo del mensaje que no sea un JID ni un id de mensaje."""
    excluir = set(excluir)
    candidatos = [t for t in _textos(claro) if t not in excluir and "@s.whatsapp.net" not in t and "@lid" not in t]
    # Un mensaje que solo envuelve al texto también se lee como texto ("\nR1 de alambre…"): se queda el de adentro
    candidatos = [t for t in candidatos if not any(u != t and t.endswith(u) and len(t) - len(u) <= 6 for u in candidatos)]
    return max(candidatos, key=len).strip() if candidatos else None


def abrir(msg: dict, original: Optional[dict]) -> Optional[dict]:
    """El mismo mensaje pero como corrección normal (`protocolMessage.editedMessage`), lista para `webhooks`; None si
    no se pudo abrir (falta el original o su clave secreta)."""
    secreto = cifrada(msg)
    if not secreto or not original:
        return None
    clave_secreta = secreto_de(original)
    carga, iv = _bytes(secreto.get("encPayload")), _bytes(secreto.get("encIv"))
    destino = secreto.get("targetMessageKey") or {}
    id_original = destino.get("id")
    if not (clave_secreta and carga and iv and id_original):
        return None
    key, key_original = msg.get("key") or {}, original.get("key") or {}
    autores = [key.get(c) for c in ("participant", "participantAlt", "remoteJid", "remoteJidAlt")]
    autores += [key_original.get(c) for c in ("participant", "participantAlt", "remoteJid", "remoteJidAlt")]
    claro = descifrar(carga, iv, clave_secreta, id_original, autores)
    if claro is None:
        return None
    texto = texto_del_mensaje(claro, {id_original, key.get("id") or ""})
    if not texto:
        return None
    abierto = {k: v for k, v in msg.items() if k != "message"}
    abierto["message"] = {"protocolMessage": {"type": "MESSAGE_EDIT", "key": {**destino, "id": id_original},
                                              "editedMessage": {"conversation": texto}}}
    abierto["messageType"] = "protocolMessage"
    return abierto


def sin_abrir(msg: dict) -> dict:
    """Si no se pudo abrir, al menos que no parezca foto: queda un aviso en la plática para revisar el chat."""
    copia = {k: v for k, v in msg.items() if k != "message"}
    copia["message"] = {"conversation": "[corrigió un mensaje y no se pudo leer lo que puso: revisa su chat]"}
    copia["messageType"] = "conversation"
    return copia
