"""Cliente de Evolution API: WhatsApp del negocio conectado como "dispositivo vinculado" (QR).

Este módulo solo habla con Evolution. Las reglas para parecer humano (horario, retrasos,
una respuesta a la vez, límites) viven en `humano.py` y `cola_salida.py`.
"""
import base64
import hmac
import logging
from dataclasses import dataclass, field
from typing import Optional

import httpx

from app.core.config import settings
from app.services.database import supabase
from app.services.humano import HORARIO_DEFAULT

logger = logging.getLogger(__name__)

# Ajustes de la instancia que reducen el riesgo de bloqueo
AJUSTES_INSTANCIA = {
    "groupsIgnore": True,       # Nunca recibe ni contesta grupos
    "alwaysOnline": False,      # No aparece "en línea" todo el día
    "readMessages": False,      # El bot decide cuándo marcar como leído
    "readStatus": False,
    "syncFullHistory": False,
    "rejectCall": False,
}


@dataclass
class CuentaWhatsApp:
    restaurante_id: str
    instancia: str
    bot_activo: bool = True
    horario: dict = field(default_factory=lambda: dict(HORARIO_DEFAULT))
    activo: bool = True


def secreto_valido(secreto: str) -> bool:
    """El webhook de Evolution no va firmado: el secreto viaja dentro de la URL."""
    esperado = settings.EVOLUTION_WEBHOOK_SECRET.strip()
    if not esperado:
        # Sin secreto solo se acepta en desarrollo local
        return not settings.es_produccion
    return hmac.compare_digest(esperado.encode(), (secreto or "").encode())


def _fila_a_cuenta(fila: dict) -> CuentaWhatsApp:
    return CuentaWhatsApp(
        restaurante_id=str(fila["restaurante_id"]),
        instancia=fila["instancia"],
        bot_activo=bool(fila.get("bot_activo", True)),
        horario=fila.get("horario") or dict(HORARIO_DEFAULT),
        activo=bool(fila.get("activo", True)),
    )


_COLUMNAS = "restaurante_id, instancia, activo, bot_activo, horario"


# La cuenta se consulta en cada mensaje que entra y en cada lectura: se recuerda unos segundos para no ir a la base
# cada vez (en hora pico son ~0.15 s por consulta). El interruptor del bot la olvida al momento (`olvidar_cuentas`).
CUENTA_SEGUNDOS = 15.0
_cuentas: dict[str, tuple[float, Optional[CuentaWhatsApp]]] = {}


def olvidar_cuentas() -> None:
    _cuentas.clear()


def cuenta_por_instancia(instancia: str) -> Optional[CuentaWhatsApp]:
    import time as _time
    guardada = _cuentas.get(instancia)
    if guardada and _time.monotonic() - guardada[0] < CUENTA_SEGUNDOS:
        return guardada[1]
    res = supabase.table("whatsapp_instancias").select(_COLUMNAS).eq("instancia", instancia).limit(1).execute()
    cuenta = _fila_a_cuenta(res.data[0]) if res.data and res.data[0].get("activo") else None
    _cuentas[instancia] = (_time.monotonic(), cuenta)
    return cuenta


def instancias_activas() -> list[str]:
    """Las instancias de WhatsApp registradas y activas (una por negocio)."""
    res = supabase.table("whatsapp_instancias").select("instancia, activo").execute()
    return [f["instancia"] for f in (res.data or []) if f.get("activo") and f.get("instancia")]


def cuenta_por_restaurante(restaurante_id: str) -> Optional[CuentaWhatsApp]:
    res = supabase.table("whatsapp_instancias").select(_COLUMNAS).eq("restaurante_id", restaurante_id).limit(1).execute()
    return _fila_a_cuenta(res.data[0]) if res.data else None


def nombre_instancia(restaurante_id: str) -> str:
    return f"cocina_{restaurante_id}"


# --- HTTP ---

def _url(ruta: str) -> str:
    return f"{settings.EVOLUTION_API_URL.strip().rstrip('/')}/{ruta.lstrip('/')}"


def _headers() -> dict:
    return {"apikey": settings.EVOLUTION_API_KEY.strip(), "Content-Type": "application/json"}


def _post(ruta: str, cuerpo: dict, timeout: float = 30, intentos: int = 4) -> httpx.Response:
    """POST a Evolution reintentando los cortes de red de Windows (WinError 10035/10053/10054), que son momentáneos."""
    import time as _time
    for intento in range(1, intentos + 1):
        try:
            return httpx.post(_url(ruta), json=cuerpo, headers=_headers(), timeout=timeout)
        except (httpx.ReadError, httpx.WriteError, httpx.ConnectError, httpx.RemoteProtocolError) as e:
            if intento == intentos:
                raise
            logger.info("Evolution: corte de red (%s), reintento %s de %s", e, intento, intentos - 1)
            _time.sleep(1.5 * intento)
    raise RuntimeError("sin intentos")


def _url_webhook() -> str:
    base = settings.BACKEND_PUBLIC_URL.strip().rstrip("/")
    return f"{base}/api/v1/webhooks/evolution/{settings.EVOLUTION_WEBHOOK_SECRET.strip()}"


def _config_webhook() -> dict:
    return {
        "enabled": True,
        "url": _url_webhook(),
        "byEvents": False,
        "base64": False,
        # MESSAGES_SET: historial que llega al vincular (para atender lo que escribieron antes de conectar)
        # MESSAGES_EDITED: el cliente corrigió un mensaje ("Editar"); Evolution no lo manda como mensaje nuevo
        "events": ["MESSAGES_UPSERT", "MESSAGES_SET", "MESSAGES_EDITED", "CONNECTION_UPDATE"],
    }


# --- Mensajes ---

def enviar_texto(cuenta: CuentaWhatsApp, remote_jid: str, texto: str, escribiendo_ms: int = 0) -> Optional[str]:
    """Muestra "escribiendo…" durante `escribiendo_ms` y luego manda el texto. Devuelve el id del mensaje."""
    payload = {"number": remote_jid, "text": texto[:4096], "delay": max(0, int(escribiendo_ms)), "linkPreview": False}
    try:
        res = httpx.post(_url(f"message/sendText/{cuenta.instancia}"), json=payload, headers=_headers(),
                         timeout=30 + escribiendo_ms / 1000)
        if res.status_code >= 400:
            logger.error("Evolution rechazó el mensaje (%s): %s", res.status_code, res.text[:500])
            return None
        return (res.json().get("key") or {}).get("id") or ""
    except (httpx.HTTPError, ValueError) as e:
        logger.error("Error enviando mensaje por Evolution: %s", e)
        return None


def mostrar_escribiendo(cuenta: CuentaWhatsApp, remote_jid: str, ms: int) -> None:
    """Muestra "escribiendo…" en el chat del cliente. Evolution regresa cuando terminan los `ms`."""
    payload = {"number": remote_jid, "presence": "composing", "delay": max(0, int(ms))}
    try:
        httpx.post(_url(f"chat/sendPresence/{cuenta.instancia}"), json=payload, headers=_headers(), timeout=30 + ms / 1000)
    except httpx.HTTPError as e:
        logger.warning("No se pudo mostrar 'escribiendo…': %s", e)


def marcar_leido(cuenta: CuentaWhatsApp, remote_jid: str, mensaje_ids: list[str]) -> None:
    payload = {"readMessages": [{"remoteJid": remote_jid, "fromMe": False, "id": i} for i in mensaje_ids if i]}
    if not payload["readMessages"]:
        return
    try:
        httpx.post(_url(f"chat/markMessageAsRead/{cuenta.instancia}"), json=payload, headers=_headers(), timeout=10)
    except httpx.HTTPError:
        pass


def descargar_media(cuenta: CuentaWhatsApp, mensaje_id: str) -> Optional[tuple[bytes, str]]:
    """Devuelve (bytes, mime_type) de una nota de voz/imagen que mandó el cliente."""
    payload = {"message": {"key": {"id": mensaje_id}}, "convertToMp4": False}
    try:
        res = _post(f"chat/getBase64FromMediaMessage/{cuenta.instancia}", payload, timeout=30)
        res.raise_for_status()
        info = res.json()
        mime = (info.get("mimetype") or "audio/ogg").split(";")[0].strip()
        return base64.b64decode(info["base64"]), mime
    except (httpx.HTTPError, KeyError, ValueError) as e:
        logger.error("No se pudo descargar el archivo %s: %s", mensaje_id, e)
        return None


_mapa_lid: dict[str, str] = {}
_mapa_lid_hora = 0.0


def mapa_lid_a_telefono(max_segundos: float = 60) -> dict[str, str]:
    """{código LID: número} que WhatsApp guarda en la sesión de Evolution (archivos lid-mapping-<lid>_reverse.json).

    En el historial y a veces en vivo, WhatsApp identifica al cliente solo con su LID; con esto se sabe su número
    y su plática queda en un solo lugar. Si no se puede leer (Evolution en otra máquina), regresa lo último que tenía.
    """
    global _mapa_lid, _mapa_lid_hora
    import subprocess
    import time as _time

    if _mapa_lid and _time.monotonic() - _mapa_lid_hora < max_segundos:
        return _mapa_lid
    guion = ('for f in /evolution/instances/*/lid-mapping-*_reverse.json; do [ -f "$f" ] && '
             'echo "$(basename "$f") $(cat "$f")"; done')
    try:
        salida = subprocess.run(
            ["docker", "exec", settings.EVOLUTION_CONTENEDOR, "sh", "-c", guion],
            capture_output=True, text=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning("No se pudo leer el mapa LID→número de Evolution: %s", e)
        return _mapa_lid or _leer_mapa_guardado()
    mapa = {}
    for linea in salida.splitlines():
        partes = linea.split()
        if len(partes) == 2:
            lid = partes[0].removeprefix("lid-mapping-").removesuffix("_reverse.json")
            numero = partes[1].strip('"').split("@")[0].split(":")[0]
            if lid.isdigit() and numero.isdigit():
                mapa[lid] = numero
    # Copia propia: si WhatsApp cierra la sesión, Evolution borra estos archivos y se perdería quién es quién
    guardado = _leer_mapa_guardado()
    juntos = {**guardado, **mapa}
    if len(juntos) > len(guardado) or any(guardado.get(k) != v for k, v in mapa.items()):
        _guardar_mapa(juntos)
    _mapa_lid, _mapa_lid_hora = juntos, _time.monotonic()
    return juntos


def aprender_lid(lid: str, telefono: str) -> bool:
    """Guarda que el código LID `lid` es el número `telefono` (un mensaje trajo los dos). True si era nuevo.

    WhatsApp a veces manda el número junto con el LID (remoteJidAlt) y a veces no (ej. lo que escribe la dueña):
    al recordarlo, todos los mensajes de esa persona caen en la misma plática y se ve su nombre de contacto.
    """
    global _mapa_lid
    lid = lid.removeprefix("lid:").split("@")[0].split(":")[0]
    telefono = telefono.split("@")[0].split(":")[0]
    if not (lid.isdigit() and telefono.isdigit()):
        return False
    guardado = _leer_mapa_guardado()
    if guardado.get(lid) == telefono:
        return False
    guardado[lid] = telefono
    _guardar_mapa(guardado)
    _mapa_lid = {**_mapa_lid, lid: telefono}
    logger.info("Mapa LID: %s es %s (aprendido de un mensaje)", lid, telefono)
    return True


def _archivo_mapa_lid():
    from pathlib import Path
    return Path(settings.MAPA_LID_ARCHIVO)


def _leer_mapa_guardado() -> dict[str, str]:
    import json
    try:
        datos = json.loads(_archivo_mapa_lid().read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in datos.items() if str(k).isdigit() and str(v).isdigit()}
    except (OSError, ValueError, AttributeError):
        return {}


def _guardar_mapa(mapa: dict[str, str]) -> None:
    import json
    archivo = _archivo_mapa_lid()
    try:
        archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = archivo.with_suffix(".tmp")
        temporal.write_text(json.dumps(mapa, sort_keys=True), encoding="utf-8")
        temporal.replace(archivo)
    except OSError as e:
        logger.warning("No se pudo guardar la copia del mapa LID: %s", e)


def texto_de_mensaje(m: dict) -> str:
    """Texto legible de un mensaje guardado en Evolution (o "[foto]", "[nota de voz]"...)."""
    c = m.get("message") or {}
    texto = (c.get("conversation") or (c.get("extendedTextMessage") or {}).get("text")
             or (c.get("imageMessage") or {}).get("caption") or (c.get("videoMessage") or {}).get("caption"))
    if texto:
        return texto
    tipo = m.get("messageType") or next(iter(c), "")
    return {"audioMessage": "[nota de voz]", "imageMessage": "[foto]", "stickerMessage": "[sticker]",
            "documentMessage": "[archivo]", "reactionMessage": ""}.get(tipo, f"[{tipo}]" if tipo else "")


def historial_anterior(instancia: str, jids: list[str], antes_de: float, dias: int = 90, limite: int = 200) -> list[dict]:
    """Los últimos `limite` mensajes de días anteriores con ese cliente (todas sus variantes de JID), del más viejo al
    más nuevo: [{"ts", "duena", "texto", "nombre"}]. Sirven para saber quién es, a dónde se le entrega y qué acostumbra."""
    from datetime import datetime, timezone

    def iso(epoch: float) -> str:
        return datetime.fromtimestamp(epoch, timezone.utc).isoformat()

    mensajes: list[dict] = []
    for jid in dict.fromkeys(jids):
        cuerpo = {"where": {"key": {"remoteJid": jid}, "messageTimestamp": {"gte": iso(antes_de - dias * 86400), "lte": iso(antes_de - 1)}},
                  "offset": limite, "page": 1}
        try:
            res = _post(f"chat/findMessages/{instancia}", cuerpo, timeout=30)
            res.raise_for_status()
            mensajes += ((res.json() or {}).get("messages") or {}).get("records") or []
        except (httpx.HTTPError, ValueError) as e:
            logger.warning("No se pudo leer el historial de %s: %s", jid, e)
    salida, vistos = [], set()
    for m in mensajes:
        key = m.get("key") or {}
        if key.get("id") in vistos:
            continue
        vistos.add(key.get("id"))
        texto = texto_de_mensaje(m)
        if texto:
            salida.append({"ts": int(m.get("messageTimestamp") or 0), "duena": bool(key.get("fromMe")), "texto": texto[:300],
                           "nombre": None if key.get("fromMe") else m.get("pushName")})
    salida.sort(key=lambda x: x["ts"])
    return salida[-limite:]


_contactos_cache: dict[str, tuple[float, list[dict]]] = {}


def contactos(instancia: str, max_segundos: float = 600) -> list[dict]:
    """Los contactos con número como los guardó la dueña en su celular: [{"telefono", "nombre"}] (caché 10 min)."""
    import time as _time
    guardado = _contactos_cache.get(instancia)
    if guardado and _time.monotonic() - guardado[0] < max_segundos:
        return guardado[1]
    try:
        res = _post(f"chat/findContacts/{instancia}", {"where": {}}, timeout=30)
        res.raise_for_status()
        filas = res.json() or []
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("No se pudieron leer los contactos: %s", e)
        return guardado[1] if guardado else []
    lista = []
    for c in filas if isinstance(filas, list) else []:
        jid, nombre = c.get("remoteJid") or "", (c.get("pushName") or "").strip()
        numero = jid.split("@")[0]
        if jid.endswith("@s.whatsapp.net") and numero.isdigit() and nombre and not nombre.replace(" ", "").replace("+", "").isdigit():
            lista.append({"telefono": numero, "nombre": nombre})
    _contactos_cache[instancia] = (_time.monotonic(), lista)
    return lista


def buscar_contactos(instancia: str, texto: str, maximo: int = 15) -> list[dict]:
    """Contactos cuyo nombre trae todas las palabras buscadas ("blanca campos" → "Blanca Campos ACME")."""
    import unicodedata

    def limpio(t: str) -> str:
        return " ".join(unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode().split())

    palabras = [p for p in limpio(texto or "").split() if len(p) > 1]
    if not palabras:
        return []
    encontrados = [c for c in contactos(instancia) if all(p in limpio(c["nombre"]) for p in palabras)]
    return sorted(encontrados, key=lambda c: (len(c["nombre"]), c["nombre"]))[:maximo]


def nombre_en_contactos(instancia: str, jids: list[str]) -> Optional[str]:
    """Cómo tiene guardado al cliente la dueña en su celular (ej. "Gerardo ACME"), si Evolution guarda contactos."""
    for jid in dict.fromkeys(jids):
        try:
            res = _post(f"chat/findContacts/{instancia}", {"where": {"remoteJid": jid}}, timeout=15)
            res.raise_for_status()
            for c in res.json() or []:
                nombre = (c.get("pushName") or "").strip()
                if nombre and not nombre.replace(" ", "").replace("+", "").isdigit():
                    return nombre
        except (httpx.HTTPError, ValueError, AttributeError):
            continue
    return None


def ultimo_mensaje(instancia: str) -> Optional[float]:
    """Cuándo entró el mensaje más reciente que Evolution guardó (cualquier chat). None si no se pudo saber."""
    try:
        res = _post(f"chat/findMessages/{instancia}", {"where": {}, "offset": 1, "page": 1}, timeout=20)
        res.raise_for_status()
        registros = ((res.json() or {}).get("messages") or {}).get("records") or []
        marca = registros[0].get("messageTimestamp") if registros else None
        return float(marca) if marca else None
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return None


def mensaje_por_id(instancia: str, mensaje_id: str) -> Optional[dict]:
    """Un mensaje guardado en Evolution, por su id (para abrir la corrección cifrada de un mensaje, 27/11)."""
    try:
        res = _post(f"chat/findMessages/{instancia}", {"where": {"key": {"id": mensaje_id}}, "offset": 5, "page": 1}, timeout=15)
        res.raise_for_status()
        registros = ((res.json() or {}).get("messages") or {}).get("records") or []
    except (httpx.HTTPError, ValueError) as e:
        logger.warning("No se pudo leer el mensaje %s de Evolution: %s", mensaje_id, e)
        return None
    return next((r for r in registros if (r.get("key") or {}).get("id") == mensaje_id), None)


def mensajes_entre(instancia: str, desde_epoch: float, hasta_epoch: float, por_pagina: int = 500) -> list[dict]:
    """Mensajes que Evolution guardó (historial de WhatsApp) entre dos momentos, en el mismo formato del webhook.

    Sirve para releer el día completo: el historial que llega al vincular omite lo que Evolution ya tenía guardado.
    """
    def iso(epoch: float) -> str:
        from datetime import datetime, timezone
        return datetime.fromtimestamp(epoch, timezone.utc).isoformat()

    mensajes: list[dict] = []
    pagina = 1
    while True:
        cuerpo = {"where": {"messageTimestamp": {"gte": iso(desde_epoch), "lte": iso(hasta_epoch)}},
                  "offset": por_pagina, "page": pagina}
        res = _post(f"chat/findMessages/{instancia}", cuerpo, timeout=60)
        res.raise_for_status()
        datos = (res.json() or {}).get("messages") or {}
        registros = datos.get("records") or []
        mensajes += registros
        if not registros or pagina >= int(datos.get("pages") or 1):
            return mensajes
        pagina += 1


# --- Instancia (conexión por QR) ---

def crear_instancia(instancia: str) -> Optional[str]:
    """Crea la instancia si no existe y fuerza los ajustes anti-bloqueo. Devuelve el QR en base64 si viene."""
    payload = {
        "instanceName": instancia,
        "qrcode": True,
        "integration": "WHATSAPP-BAILEYS",
        **AJUSTES_INSTANCIA,
        "webhook": _config_webhook(),
    }
    res = httpx.post(_url("instance/create"), json=payload, headers=_headers(), timeout=30)
    if res.status_code in (200, 201):
        datos = res.json()
        return (datos.get("qrcode") or {}).get("base64")
    if res.status_code == 401:
        res.raise_for_status()  # API key incorrecta
    # Ya existía (Evolution responde 403 "name already in use"): forzamos ajustes y webhook
    ajustes = httpx.post(_url(f"settings/set/{instancia}"), json=AJUSTES_INSTANCIA, headers=_headers(), timeout=15)
    ajustes.raise_for_status()
    hook = httpx.post(_url(f"webhook/set/{instancia}"), json={"webhook": _config_webhook()}, headers=_headers(), timeout=15)
    hook.raise_for_status()
    return None


def obtener_qr(instancia: str) -> Optional[str]:
    res = httpx.get(_url(f"instance/connect/{instancia}"), headers=_headers(), timeout=30)
    res.raise_for_status()
    datos = res.json()
    return datos.get("base64") or (datos.get("qrcode") or {}).get("base64")


def estado(instancia: str) -> str:
    """'open' (conectado), 'connecting' (esperando QR), 'close' o 'desconocido'."""
    try:
        res = httpx.get(_url(f"instance/connectionState/{instancia}"), headers=_headers(), timeout=15)
        if res.status_code >= 400:
            return "close"
        return (res.json().get("instance") or {}).get("state") or "desconocido"
    except (httpx.HTTPError, ValueError):
        return "desconocido"


def info_instancia(instancia: str) -> dict:
    """Número y nombre de perfil del WhatsApp conectado."""
    try:
        res = httpx.get(_url("instance/fetchInstances"), params={"instanceName": instancia}, headers=_headers(), timeout=15)
        res.raise_for_status()
        datos = res.json()
        fila = (datos[0] if isinstance(datos, list) and datos else datos) or {}
        fila = fila.get("instance", fila)
        dueno = fila.get("ownerJid") or fila.get("owner") or ""
        return {"numero": dueno.split("@")[0] or None, "nombre": fila.get("profileName")}
    except (httpx.HTTPError, ValueError, AttributeError):
        return {}


def cerrar_sesion(instancia: str) -> None:
    httpx.delete(_url(f"instance/logout/{instancia}"), headers=_headers(), timeout=15)
