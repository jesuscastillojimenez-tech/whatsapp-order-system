"""Webhook de Evolution API.

Modo "cuaderno" (por defecto): el bot NUNCA contesta. Cada mensaje de hoy (del cliente o de la dueña) se guarda en
la plática y, tras unos segundos sin mensajes nuevos, se lee el chat completo para anotar el pedido.

Modo "conversar": decide qué mensajes merecen respuesta del bot. Filtros (en orden): instancia registrada →
chat privado → si lo escribió la dueña, pausa al cliente → bot encendido → tipo de mensaje útil →
cliente no pausado → horario → mensaje reciente → no duplicado.
"""
import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from app.core.config import settings
from app.services import acuse, agenda, bot, conversaciones, edicion_cifrada, humano, menu_por_chat, pedidos, salud_whatsapp, vincular
from app.services.agrupador import AgrupadorMensajes
from app.services.cola_salida import Trabajo, cola
from app.services.whatsapp_evolution import (
    CuentaWhatsApp, aprender_lid, cuenta_por_instancia, instancias_activas, mapa_lid_a_telefono, mensajes_entre,
    secreto_valido,
)
from app.services.whatsapp_evolution import estado as estado_whatsapp
from app.services.whatsapp_evolution import mensaje_por_id as evolution_mensaje_por_id

logger = logging.getLogger(__name__)
router = APIRouter()

# Reacciones, ediciones, borrados, stickers, encuestas...: una persona no contesta eso
TIPOS_IGNORADOS = {
    "protocolMessage", "reactionMessage", "senderKeyDistributionMessage", "stickerMessage",
    "pollUpdateMessage", "editedMessage", "messageContextInfo", "ephemeralMessage",
}


async def _procesar_lote(clave, eventos: list) -> None:
    instancia, telefono = clave
    cola.encolar(Trabajo(instancia, telefono, eventos[-1].remote_jid, list(eventos)))


agrupador = AgrupadorMensajes(settings.BOT_ESPERA_SEGUNDOS, _procesar_lote)


# Lecturas a la vez. Las de la relectura del día (al conectar o encender) además pasan por su propio límite: así un
# chat con un mensaje nuevo no espera detrás de los 60 chats que se están releyendo.
_lecturas_a_la_vez = asyncio.Semaphore(max(1, settings.CUADERNO_LECTURAS_A_LA_VEZ))
_relecturas_a_la_vez = asyncio.Semaphore(max(1, min(settings.CUADERNO_RELECTURAS_A_LA_VEZ, settings.CUADERNO_LECTURAS_A_LA_VEZ - 1) or 1))
_solo_relectura: set = set()  # Chats en espera que solo vienen de la relectura (sin mensaje nuevo)


class _SinLimite:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


async def _leer_chat(clave, nombres: list) -> None:
    """Modo cuaderno: lee la plática de hoy y anota (o corrige) el pedido. Nunca envía nada.

    Si falla la conexión (Gemini o la base), lo intenta otra vez: un pedido no se debe quedar sin anotar.
    """
    instancia, telefono = clave
    nombre_perfil = next((n for n in reversed(nombres) if n), None)
    es_relectura = clave in _solo_relectura
    _solo_relectura.discard(clave)
    for intento in range(1, 4):
        try:
            async with (_relecturas_a_la_vez if es_relectura else _SinLimite()), _lecturas_a_la_vez:
                cuenta = await run_in_threadpool(cuenta_por_instancia, instancia)
                if not cuenta or not cuenta.bot_activo:
                    return
                resultado = await run_in_threadpool(bot.anotar_desde_chat, cuenta, telefono, nombre_perfil)
            if resultado.get("accion") in ("nada", "error", "no_se_cambia"):
                # Queda en el registro por qué no se anotó: así se ve rápido si falta el menú o algo falla
                logger.info("Cuaderno %s: sin anotar (%s: %s)", telefono, resultado.get("accion"), resultado.get("motivo"))
            if resultado.get("accion") in ("anotado", "corregido") and not es_relectura:
                # Hora pico: si la dueña no le contesta en uno o dos minutos, se le dice que ya quedó anotado
                acuse.programar(instancia, telefono)
            if resultado.get("accion") != "error" or "IA" not in (resultado.get("motivo") or ""):
                return
        except Exception:  # noqa: BLE001
            logger.exception("Cuaderno %s: falló la lectura (intento %s de 3)", telefono, intento)
        await asyncio.sleep(5 * intento)
    logger.error("Cuaderno %s: no se pudo leer el chat después de 3 intentos", telefono)


async def releer_el_dia(instancia: str, forzar: bool = True) -> int:
    """Vuelve a pasar por el cuaderno TODO lo de hoy que Evolution tiene guardado. Devuelve cuántos mensajes leyó.

    El historial que llega al vincular omite lo que Evolution ya tenía guardado de una vinculación anterior,
    así que después de conectar se relee el día completo (sin duplicar: se junta por id de mensaje).
    `forzar` (botón "Releer chats de hoy", p. ej. después de cargar el menú): la IA vuelve a leer TODOS los chats.
    Sin forzar (al conectar o encender) solo se leen los chats con mensajes que todavía no se habían leído.
    """
    cuenta = await run_in_threadpool(cuenta_por_instancia, instancia)
    if not cuenta or not cuenta.bot_activo or not settings.es_cuaderno:
        return 0
    if forzar:
        await run_in_threadpool(bot.olvidar_lecturas)
    desde = await run_in_threadpool(_desde_medianoche, cuenta)
    mensajes = await run_in_threadpool(mensajes_entre, instancia, desde, time.time() + 60)
    await _historial_al_cuaderno(instancia, mensajes)
    try:
        # Al vincular, Evolution recibe la agenda completa del celular: se copia ya (los nombres de perfil de hoy
        # ya se conocen y no se confunden con los de la agenda)
        await run_in_threadpool(agenda.refrescar, instancia, True)
    except Exception as e:  # noqa: BLE001
        logger.warning("Agenda: no se pudo copiar al releer: %s", e)
    return len(mensajes)


_ultima_relectura: dict[str, float] = {}
RELECTURA_MINIMA_SEGUNDOS = 120  # El aviso de conexión y el arranque pueden llegar juntos: se relee una sola vez


async def _releer_una_vez(instancia: str, motivo: str) -> None:
    if time.time() - _ultima_relectura.get(instancia, 0) < RELECTURA_MINIMA_SEGUNDOS:
        logger.info("Cuaderno: %s: el día ya se releyó hace poco", motivo)
        return
    _ultima_relectura[instancia] = time.time()
    for intento in range(1, 4):  # Los cortes de red de Windows (WinError 10053) son momentáneos: se reintenta
        try:
            n = await releer_el_dia(instancia, forzar=False)
            logger.info("Cuaderno: %s se releyeron %s mensajes de hoy", motivo, n)
            return
        except Exception:  # noqa: BLE001
            logger.exception("Cuaderno: no se pudo releer el día (%s, intento %s de 3)", motivo, intento)
            if intento < 3:
                await asyncio.sleep(10 * intento)
    _ultima_relectura.pop(instancia, None)


# Segundos después de conectar en que se copia la agenda del celular. Al vincular, WhatsApp le manda a Evolution los
# contactos como los guardó la dueña ("Kevin ACME"), y Evolution cambia cada nombre por el de perfil en cuanto ese
# cliente escribe: hay que copiarlos ANTES. (El 17/11 se copió hasta las 13:39 y 60 de 81 pedidos quedaron sin el nombre
# de contacto; 27 de ellos, sin lugar.) Llega por partes, por eso se copia varias veces.
COPIAS_DE_AGENDA_AL_CONECTAR = (5, 15, 30, 60, 120, 240)


async def copiar_agenda_al_conectar(instancia: str, momentos: tuple = COPIAS_DE_AGENDA_AL_CONECTAR) -> None:
    anterior = 0
    for momento in momentos:
        await asyncio.sleep(max(0, momento - anterior))
        anterior = momento
        try:
            await run_in_threadpool(agenda.refrescar, instancia, True)
        except Exception as e:  # noqa: BLE001
            logger.warning("Agenda: no se pudo copiar al conectar (a los %s s): %s", momento, e)


async def _releer_al_conectar(instancia: str) -> None:
    await asyncio.sleep(60)  # Deja que termine de llegar el historial
    await _releer_una_vez(instancia, "al conectar")


async def releer_al_encender(espera: float = 15, intentos: int = 40, asentar: float = 30) -> None:
    """Al encender el backend: espera a que el WhatsApp esté conectado y relee TODO lo de hoy.

    Al encender, Evolution se conecta antes que el backend: su aviso de conexión y los mensajes que llegaron con la
    laptop apagada se entregan cuando nadie escucha. Quedan guardados en Evolution, pero no se anotan; por eso aquí se
    vuelve a pasar el día completo por el cuaderno (sin duplicar). Si el WhatsApp necesita QR, se relee al vincularlo.
    """
    if not settings.es_cuaderno:
        return
    try:
        pendientes = set(await run_in_threadpool(instancias_activas))
    except Exception:  # noqa: BLE001
        logger.exception("Cuaderno: al encender no se pudieron leer las cuentas de WhatsApp")
        return
    for _ in range(intentos):
        await asyncio.sleep(espera)
        for instancia in sorted(pendientes):
            if await run_in_threadpool(estado_whatsapp, instancia) == "open":
                pendientes.discard(instancia)
                try:  # La agenda primero: los chats que se van a leer necesitan el nombre de contacto (y su lugar)
                    await run_in_threadpool(agenda.refrescar, instancia, True)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Agenda: no se pudo copiar al encender: %s", e)
                try:  # Lo que quedó guardado con el código LID de un cliente cuyo número ya se conoce
                    cuenta = await run_in_threadpool(cuenta_por_instancia, instancia)
                    if cuenta:
                        zona = await run_in_threadpool(_zona, cuenta)
                        hoy = pedidos.ahora_local(zona).date().isoformat()
                        await run_in_threadpool(vincular.unir_conocidos, cuenta.restaurante_id, hoy)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Cuaderno: al encender no se pudieron unir los clientes con código LID: %s", e)
                await asyncio.sleep(asentar)  # Deja llegar lo que WhatsApp guardó mientras estaba apagado
                await _releer_una_vez(instancia, "al encender")
        if not pendientes:
            return
    logger.warning("Cuaderno: al encender el WhatsApp no se conectó (%s); se releerá el día al vincularlo con el QR",
                   ", ".join(sorted(pendientes)))


lector = AgrupadorMensajes(settings.CUADERNO_ESPERA_SEGUNDOS, _leer_chat)


@router.post("/evolution/{secreto}")
async def recibir_evolution(secreto: str, request: Request):
    if not secreto_valido(secreto):
        logger.warning("Webhook de Evolution rechazado: secreto inválido")
        raise HTTPException(status_code=401, detail="No autorizado")
    try:
        payload = json.loads(await request.body())
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON inválido")

    evento = (payload.get("event") or "").lower().replace("_", ".")
    instancia = payload.get("instance")
    if evento == "connection.update":
        estado_conexion = (payload.get("data") or {}).get("state")
        logger.info("WhatsApp %s: conexión %s", instancia, estado_conexion)
        if instancia:
            # Cada corte y cada reconexión se apunta: una conexión que regresa sola puede quedar muda (25/11)
            salud_whatsapp.anotar_conexion(instancia, estado_conexion)
        if estado_conexion == "open" and instancia and settings.es_cuaderno:
            asyncio.create_task(copiar_agenda_al_conectar(instancia))
            asyncio.create_task(_releer_al_conectar(instancia))
    elif evento == "messages.upsert" and instancia:
        datos = payload.get("data")
        mensajes_nuevos = await _abrir_ediciones(instancia, datos if isinstance(datos, list) else [datos or {}])
        if any(((m.get("key") or {}).get("remoteJid") or "") != "status@broadcast" for m in mensajes_nuevos if isinstance(m, dict)):
            salud_whatsapp.llego_mensaje(instancia)  # La conexión sí está entregando mensajes
        for msg in mensajes_nuevos:
            await _revisar_mensaje(instancia, msg)
    elif evento == "messages.edited" and instancia:
        # El cliente corrigió un mensaje ("Editar"): Evolution NO lo manda como mensaje nuevo, solo este aviso
        datos = payload.get("data")
        for protocolo in datos if isinstance(datos, list) else [datos or {}]:
            if isinstance(protocolo, dict):
                await _mensaje_editado(instancia, protocolo)
    elif evento == "messages.set" and instancia:
        # Historial que WhatsApp manda al vincular el celular: lo que escribieron antes de conectar
        datos = payload.get("data")
        mensajes = datos if isinstance(datos, list) else (datos or {}).get("messages") or []
        await _revisar_historial(instancia, [m for m in mensajes if isinstance(m, dict)])
    # Siempre 200 rápido: el trabajo pesado va en segundo plano
    return {"status": "ok"}


async def _abrir_ediciones(instancia: str, mensajes: list) -> list:
    """Las correcciones que llegan cifradas (`secretEncryptedMessage`) se abren y quedan como corrección normal; si no
    se pueden abrir, como aviso para revisar el chat (antes parecían foto: caso Jacqueline, 27/11)."""
    if not any(isinstance(m, dict) and edicion_cifrada.cifrada(m) for m in mensajes):
        return mensajes
    por_id = {(m.get("key") or {}).get("id"): m for m in mensajes if isinstance(m, dict)}
    salida = []
    for m in mensajes:
        secreto = isinstance(m, dict) and edicion_cifrada.cifrada(m)
        if not secreto:
            salida.append(m)
            continue
        id_original = (secreto.get("targetMessageKey") or {}).get("id")
        original = por_id.get(id_original) or await run_in_threadpool(evolution_mensaje_por_id, instancia, id_original)
        abierto = edicion_cifrada.abrir(m, original)
        if abierto:
            logger.info("Mensaje corregido (cifrado) abierto: %s", (m.get("key") or {}).get("remoteJid"))
        else:
            logger.warning("Mensaje corregido (cifrado) que no se pudo abrir: %s", (m.get("key") or {}).get("remoteJid"))
        salida.append(abierto or edicion_cifrada.sin_abrir(m))
    return salida


def _edicion(contenido: dict) -> Optional[dict]:
    """Si el mensaje es una CORRECCIÓN de otro (el cliente tocó "Editar" en WhatsApp), lo que quedó escrito; si no, None.

    WhatsApp la manda como `protocolMessage` con `editedMessage` adentro. Casi siempre es LO ÚNICO que llega de ese
    mensaje: el original, tal como se mandó antes de corregirlo, no llega. Por eso NO se puede ignorar: el 20/11 un
    cliente mandó el pedido de su compañero, le corrigió el nombre a los 14 segundos y ese pedido no se anotó (del 12
    al 20/11 hubo 210 mensajes corregidos y de ninguno llegó el original)."""
    protocolo = contenido.get("protocolMessage") or {}
    editado = protocolo.get("editedMessage")
    if not isinstance(editado, dict):  # Otra forma en que lo mandan algunas versiones
        editado = ((contenido.get("editedMessage") or {}).get("message") or {})
        editado = (editado.get("protocolMessage") or {}).get("editedMessage") or editado
    return editado if isinstance(editado, dict) and editado else None


def _id_corregido(msg: dict) -> Optional[str]:
    """El id del mensaje ORIGINAL que corrige esta edición (None si el mensaje no es una edición)."""
    contenido = msg.get("message") or {}
    if not _edicion(contenido):
        return None
    protocolo = contenido.get("protocolMessage") or ((contenido.get("editedMessage") or {}).get("message") or {}).get("protocolMessage") or {}
    return (protocolo.get("key") or {}).get("id")


def _texto_y_tipo(msg: dict) -> tuple[Optional[str], str]:
    contenido = msg.get("message") or {}
    tipo = msg.get("messageType") or next(iter(contenido), "desconocido")
    edicion = _edicion(contenido)
    if edicion:
        # Un mensaje corregido cuenta como mensaje: se lee lo que quedó escrito. Sin texto (raro) se ignora como antes
        contenido = edicion
    texto = (
        contenido.get("conversation")
        or (contenido.get("extendedTextMessage") or {}).get("text")
        or (contenido.get("buttonsResponseMessage") or {}).get("selectedDisplayText")
        or (contenido.get("listResponseMessage") or {}).get("title")
        or (contenido.get("templateButtonReplyMessage") or {}).get("selectedDisplayText")
        or (contenido.get("imageMessage") or {}).get("caption")
    )
    if texto:
        return texto, "text"
    if tipo == "audioMessage" or "audioMessage" in contenido:
        return None, "audio"
    return None, tipo


def _texto_para_historial(texto: Optional[str], tipo: str) -> str:
    if texto:
        return texto
    return "[nota de voz]" if tipo == "audio" else "[foto, archivo o sticker]"


def _cita(msg: dict) -> Optional[dict]:
    """Si el mensaje RESPONDE a otro (el cliente lo deslizó para contestarle), a cuál: {"id": el del mensaje citado,
    "texto": lo que decía}. None si no responde a ninguno.

    Los clientes completan así su pedido: el 24/11 Isabel pidió "Unas enmoladas" y "Y un pollo oriental", y luego
    contestó a cada mensaje: "Este con lentejas y arroz" (al pollo) y "Consome y spaguetti" (a las enmoladas). Sin
    saber a cuál respondía, las enmoladas quedaron sin sopa ni guarnición. Evolution lo manda en `contextInfo` (arriba
    del registro o dentro del tipo de mensaje): `stanzaId` es el id del citado y `quotedMessage` lo que decía."""
    contenido = msg.get("message") or {}
    edicion = _edicion(contenido)
    donde = [msg.get("contextInfo")] + [v.get("contextInfo") for v in (edicion or contenido).values() if isinstance(v, dict)]
    for info in donde:
        if not isinstance(info, dict):
            continue
        citado = info.get("quotedMessage") if isinstance(info.get("quotedMessage"), dict) else None
        if not info.get("stanzaId") and not citado:
            continue
        cita: dict = {}
        if info.get("stanzaId"):
            cita["id"] = info["stanzaId"]
        if citado:
            texto, tipo = _texto_y_tipo({"message": citado})
            cita["texto"] = _texto_para_historial(texto, tipo)[:200]
        return cita
    return None


def _marca(msg: dict) -> Optional[float]:
    """Momento del mensaje en segundos (epoch), o None si no viene."""
    marca = msg.get("messageTimestamp")
    if isinstance(marca, dict):
        marca = marca.get("low")
    try:
        segundos = float(marca)
    except (TypeError, ValueError):
        return None
    if segundos > 1e12:  # Algunas versiones mandan milisegundos
        segundos /= 1000
    return segundos


def _zona(cuenta: CuentaWhatsApp) -> str:
    return pedidos.datos_restaurante(cuenta.restaurante_id).get("zona_horaria") or "America/Mexico_City"


def _desde_apertura(cuenta: CuentaWhatsApp) -> float:
    """Epoch de la hora de apertura de hoy: desde ahí se leen los mensajes atrasados."""
    return humano.inicio_de_hoy(cuenta.horario, _zona(cuenta)).timestamp()


def _es_reciente(msg: dict, cuenta: CuentaWhatsApp) -> bool:
    segundos = _marca(msg)
    if segundos is None:
        return True  # Sin fecha no podemos juzgar; mejor atender
    if settings.BOT_LEER_DESDE_APERTURA:
        # Lo de hoy desde que abrió (p. ej. pedidos que llegaron con la compu apagada)
        return segundos >= _desde_apertura(cuenta)
    return time.time() - segundos <= settings.BOT_MAX_ANTIGUEDAD_MINUTOS * 60


def _en_horario(cuenta: CuentaWhatsApp) -> bool:
    return humano.en_horario(cuenta.horario, _zona(cuenta))


def _desde_medianoche(cuenta: CuentaWhatsApp) -> float:
    """Epoch del inicio de HOY en la zona del restaurante (el cuaderno anota todo lo de hoy, aun antes de abrir)."""
    return humano.inicio_de_hoy({**(cuenta.horario or {}), "inicio": "00:00"}, _zona(cuenta)).timestamp()


async def _al_cuaderno(instancia: str, cuenta: CuentaWhatsApp, telefono: str, msg: dict, texto: Optional[str], tipo: str) -> None:
    key = msg.get("key") or {}
    if tipo in TIPOS_IGNORADOS or not cuenta.bot_activo:
        return
    llegada = time.monotonic()
    marca = _marca(msg)
    if marca is not None and marca < await run_in_threadpool(_desde_medianoche, cuenta):
        return  # De otro día
    mensaje_id = key.get("id")
    if key.get("fromMe") and cola.es_del_bot(mensaje_id, key.get("remoteJid"), telefono):
        return  # Lo mandó el sistema (aviso de Empaque "baja por tu pedido"): ya está en la plática, no es pedido
    if not mensaje_id or not await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, mensaje_id, cuenta.restaurante_id):
        return  # Repetido
    # El mensaje trae el LID y el número juntos: se recuerda para los mensajes que lleguen solo con el LID
    if _lid_de(key) and not telefono.startswith("lid:"):
        await run_in_threadpool(aprender_lid, _lid_de(key), telefono)
    # Si antes se guardó la plática bajo su código LID (historial sin número), ahora que llega con número se junta.
    if not telefono.startswith("lid:"):
        await _juntar_platicas_lid(cuenta, telefono, {_lid_de(key)} - {None})
    de_la_duena = bool(key.get("fromMe"))
    if not de_la_duena and msg.get("pushName") and not telefono.startswith("lid:"):
        # Su nombre de perfil de WhatsApp: no es como lo guardó la dueña (Evolution lo cambia en la agenda)
        await run_in_threadpool(agenda.aprender_perfil, telefono, msg.get("pushName"))
    # Si es la corrección de un mensaje que sí llegó, lo reemplaza; si el original no llegó, entra como mensaje nuevo
    corrige = {"reemplaza": _id_corregido(msg)} if _id_corregido(msg) else {}
    if _cita(msg):
        corrige["cita"] = _cita(msg)  # Responde a otro mensaje: se guarda a cuál
    await run_in_threadpool(
        conversaciones.anotar, cuenta.restaurante_id, telefono, "duena" if de_la_duena else "cliente",
        _texto_para_historial(texto, tipo), mensaje_id, _iso(marca), **corrige,
    )
    # Lo que escribe la dueña también cuenta: puede completar o corregir el pedido ("a la 1:30", "sí llegamos")
    _solo_relectura.discard((instancia, telefono))  # Mensaje nuevo: va antes que la relectura del día
    # Un mensaje del cliente que ya trae comida se lee pronto (hora pico); lo demás espera a lo que sigue. La espera
    # cuenta desde que LLEGÓ el mensaje (guardarlo tarda ~1 s) y mientras tanto se adelanta lo que la lectura va a
    # necesitar (sus pláticas de días anteriores).
    pronto = not de_la_duena and bot.parece_pedido(texto)
    espera = settings.CUADERNO_ESPERA_PEDIDO_SEGUNDOS if pronto else settings.CUADERNO_ESPERA_SEGUNDOS
    lector.agregar((instancia, telefono), None if de_la_duena else msg.get("pushName"),
                   max(min(1.0, espera), espera - (time.monotonic() - llegada)))
    if not de_la_duena:
        asyncio.create_task(run_in_threadpool(bot.preparar_lectura, cuenta, telefono))


def _segundos_de(marca_ms) -> Optional[float]:
    """Epoch en segundos de una marca en milisegundos, que puede venir como número o como entero largo en dos mitades
    ({"low", "high"}, así lo guarda WhatsApp). None si no se entiende."""
    try:
        if isinstance(marca_ms, dict):
            marca_ms = (int(marca_ms.get("high") or 0) << 32) + (int(marca_ms.get("low") or 0) & 0xFFFFFFFF)
        segundos = float(marca_ms) / 1000
    except (TypeError, ValueError):
        return None
    return segundos if segundos > 1e9 else None


async def _mensaje_editado(instancia: str, protocolo: dict) -> None:
    """Un mensaje CORREGIDO por quien lo mandó ("Editar" en WhatsApp). Evolution avisa con `messages.edited` y los datos
    son {"key": la del mensaje ORIGINAL, "editedMessage": lo que quedó escrito, "timestampMs"}; no lo manda como
    mensaje nuevo y casi nunca llegó el original. Se guarda en la plática (reemplaza al original si estaba; si no,
    entra como mensaje) y el chat se vuelve a leer. Caso del 20/11: "Cochinita… Pablo", corregido a los 14 s: ese
    pedido no se anotó."""
    if not settings.es_cuaderno:
        return
    key = protocolo.get("key") or {}
    editado = protocolo.get("editedMessage")
    if not isinstance(editado, dict) or not key.get("id") or not humano.es_chat_privado(key.get("remoteJid")):
        return
    cuenta = await run_in_threadpool(cuenta_por_instancia, instancia)
    if not cuenta or not cuenta.bot_activo:
        return
    telefono = _clave_del_chat(key)
    texto, _ = _texto_y_tipo({"message": editado})
    if not telefono or not texto:
        return
    if await run_in_threadpool(menu_por_chat.es_su_propio_chat, instancia, telefono):
        return  # Lo que la dueña se escribe a sí misma no es un pedido
    marca = _segundos_de(protocolo.get("timestampMs")) or time.time()
    if marca < await run_in_threadpool(_desde_medianoche, cuenta):
        return  # La corrección de un mensaje de otro día
    de_la_duena = bool(key.get("fromMe"))
    # Va con el id del original: si después se relee el día desde Evolution, no entra dos veces
    await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, key["id"], cuenta.restaurante_id)
    await run_in_threadpool(
        conversaciones.anotar, cuenta.restaurante_id, telefono, "duena" if de_la_duena else "cliente",
        texto, key["id"], _iso(marca), key["id"],
    )
    logger.info("Cuaderno %s: mensaje corregido por %s, se vuelve a leer el chat", telefono, "la dueña" if de_la_duena else "el cliente")
    _solo_relectura.discard((instancia, telefono))
    pronto = not de_la_duena and bot.parece_pedido(texto)
    lector.agregar((instancia, telefono), None, settings.CUADERNO_ESPERA_PEDIDO_SEGUNDOS if pronto else settings.CUADERNO_ESPERA_SEGUNDOS)


async def _foto_en_su_chat(instancia: str, cuenta: CuentaWhatsApp, msg: dict) -> None:
    """La dueña se mandó una foto a su propio chat ("Tú"): es el menú del día que hizo en Canva. Se lee y se carga
    (solo guisados, sopa y agua; `menu_por_chat`). Si hoy todavía no había menú, se vuelven a leer los chats de hoy,
    como con el botón "Releer chats de hoy". Lo que se escribe a sí misma (texto) no se toca."""
    key = msg.get("key") or {}
    if not menu_por_chat.es_imagen(msg):
        return
    marca = _marca(msg)
    if marca is not None and marca < await run_in_threadpool(_desde_medianoche, cuenta):
        return  # Una foto de otro día
    if not key.get("id") or not await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, key["id"], cuenta.restaurante_id):
        return  # Ya se leyó
    logger.info("Menú desde su chat: llegó una foto a su propio chat, se lee como menú del día")
    hecho = await run_in_threadpool(menu_por_chat.cargar_desde_la_foto, cuenta, key["id"])
    if hecho and not hecho["habia_menu"]:
        asyncio.create_task(_releer_tras_el_menu(instancia))


async def _releer_tras_el_menu(instancia: str) -> None:
    """Lo que escribieron antes de que hubiera menú se lee otra vez, ya con el menú."""
    await asyncio.sleep(3)
    try:
        n = await releer_el_dia(instancia, forzar=True)
        logger.info("Menú desde su chat: se releyeron %s mensajes de hoy con el menú nuevo", n)
    except Exception:  # noqa: BLE001
        logger.exception("Menú desde su chat: no se pudieron releer los chats de hoy (toca \"Releer chats de hoy\")")


_lid_juntados: set[tuple[str, str]] = set()


async def _juntar_platicas_lid(cuenta: CuentaWhatsApp, telefono: str, lids: set, mapa: Optional[dict] = None) -> None:
    """Junta con la plática del número las que quedaron guardadas bajo su código LID (y cancela el pedido repetido).
    Evolution cambia el LID por el número en los mensajes nuevos, así que el LID se busca también en el mapa."""
    mapa = mapa if mapa is not None else await run_in_threadpool(mapa_lid_a_telefono)
    lids = set(lids) | {f"lid:{lid}" for lid, numero in mapa.items() if numero == telefono}
    for lid in lids:
        if (cuenta.restaurante_id, lid) in _lid_juntados:
            continue
        _lid_juntados.add((cuenta.restaurante_id, lid))
        junta = await run_in_threadpool(conversaciones.absorber, cuenta.restaurante_id, telefono, lid)
        if junta is not None:
            logger.info("Cuaderno: plática %s juntada con %s", lid, telefono)
            await run_in_threadpool(bot.cancelar_repetido, cuenta.restaurante_id, telefono, junta.get("descartado"))
        # La ficha del cliente y sus pedidos también pasan a su número: si se quedan con el código, mañana que escriba
        # con su número no se encuentra su lugar de siempre
        try:
            pasados = await run_in_threadpool(vincular.unir_cliente_y_pedidos, cuenta.restaurante_id, lid, telefono)
            if pasados:
                logger.info("Cuaderno: %s pedido(s) de %s pasan al número %s", pasados, lid, telefono)
        except Exception as e:  # noqa: BLE001
            _lid_juntados.discard((cuenta.restaurante_id, lid))  # Se vuelve a intentar con su siguiente mensaje
            logger.warning("Cuaderno: no se pudieron pasar los pedidos de %s a su número: %s", lid, e)


def _iso(marca: Optional[float]) -> Optional[str]:
    return datetime.fromtimestamp(marca, timezone.utc).isoformat() if marca else None


def _lid_de(key: dict) -> Optional[str]:
    """"lid:123..." si el chat viene con el código LID de WhatsApp (en lugar del número)."""
    jid = key.get("remoteJid") or ""
    if not jid.endswith("@lid"):
        return None
    numero = jid.split("@")[0].split(":")[0]
    return f"lid:{numero}" if numero.isdigit() else None


def _clave_del_chat(key: dict, mapa: Optional[dict] = None) -> Optional[str]:
    """Teléfono del cliente. En modo cuaderno, si WhatsApp no lo manda: el número que corresponde a su código LID
    (mapa de la sesión de WhatsApp) o, si no se conoce, el propio código ("lid:...")."""
    telefono = humano.telefono_de_key(key)
    if telefono or not settings.es_cuaderno:
        return telefono
    lid = _lid_de(key)
    if not lid:
        return None
    return (mapa if mapa is not None else mapa_lid_a_telefono()).get(lid.removeprefix("lid:")) or lid


async def _historial_al_cuaderno(instancia: str, mensajes: list[dict]) -> None:
    """Historial al vincular: TODO lo de hoy de cada chat (cliente y dueña) entra a su plática y el chat se lee,
    aunque la dueña ya lo haya atendido a mano. Puede llegar en varias partes: se junta sin repetir."""
    cuenta = await run_in_threadpool(cuenta_por_instancia, instancia)
    if not cuenta or not cuenta.bot_activo:
        return
    mensajes = await _abrir_ediciones(instancia, mensajes)
    desde = await run_in_threadpool(_desde_medianoche, cuenta)
    # Primero se aprende quién es quién (mensajes que traen LID y número juntos), para no partir un chat en dos
    nuevos = 0
    for m in mensajes:
        key = m.get("key") or {}
        lid, telefono = _lid_de(key), humano.telefono_de_key(key)
        if lid and telefono:
            nuevos += await run_in_threadpool(aprender_lid, lid, telefono)
    mapa = await run_in_threadpool(mapa_lid_a_telefono, 0 if nuevos else 60)
    por_chat: dict[str, list[dict]] = {}
    nombres: dict[str, Optional[str]] = {}
    perfiles: list[tuple[str, str]] = []
    ids: list[str] = []
    propio = await run_in_threadpool(menu_por_chat.numero_propio, instancia)
    fotos_propias: list[dict] = []  # Fotos de hoy en su propio chat ("Tú"): el menú del día
    for m in mensajes:
        key = m.get("key") or {}
        marca = _marca(m)
        if marca is None or marca < desde or not humano.es_chat_privado(key.get("remoteJid")):
            continue
        texto, tipo = _texto_y_tipo(m)
        clave = _clave_del_chat(key, mapa)
        if key.get("fromMe") and menu_por_chat.mismo_numero(clave, propio):
            if menu_por_chat.es_imagen(m):
                fotos_propias.append(m)
            continue  # Su propio chat nunca es un pedido
        if tipo in TIPOS_IGNORADOS or not clave or not key.get("id"):
            continue
        de_la_duena = bool(key.get("fromMe"))
        entrada = {
            "rol": "duena" if de_la_duena else "cliente", "texto": _texto_para_historial(texto, tipo),
            "ts": _iso(marca), "id": key["id"],
        }
        if _id_corregido(m):
            entrada["reemplaza"] = _id_corregido(m)  # Es la corrección de otro mensaje (ver `conversaciones._juntar`)
        if _cita(m):
            entrada["cita"] = _cita(m)  # Responde a otro mensaje: a cuál (se le agrega también si ya estaba guardado)
        por_chat.setdefault(clave, []).append(entrada)
        if not de_la_duena and m.get("pushName"):
            nombres[clave] = m["pushName"]
            if not clave.startswith("lid:"):
                perfiles.append((clave, m["pushName"]))
        ids.append(key["id"])
    # Antes de leer: los nombres de perfil con que escribieron hoy no son los de la agenda de la dueña
    for numero, perfil in dict.fromkeys(perfiles):
        await run_in_threadpool(agenda.aprender_perfil, numero, perfil)
    for clave, entradas in por_chat.items():
        if not clave.startswith("lid:"):
            await _juntar_platicas_lid(cuenta, clave, set(), mapa)
        await run_in_threadpool(conversaciones.fusionar, cuenta.restaurante_id, clave, entradas)
        if not lector.pendiente((instancia, clave)):
            _solo_relectura.add((instancia, clave))
        lector.agregar((instancia, clave), nombres.get(clave))
    for i in ids:  # Para que si el mismo mensaje llega después como nuevo, no se repita
        await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, i, cuenta.restaurante_id)
    if fotos_propias:
        # Solo la última foto de hoy es el menú; las anteriores se dan por vistas (no se cargan después por error)
        fotos_propias.sort(key=lambda m: _marca(m) or 0)
        for m in fotos_propias[:-1]:
            if (m.get("key") or {}).get("id"):
                await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, m["key"]["id"], cuenta.restaurante_id)
        await _foto_en_su_chat(instancia, cuenta, fotos_propias[-1])
    logger.info("Historial al vincular (cuaderno): %s mensajes recibidos, %s de hoy en %s chats (%s sin número)",
                len(mensajes), len(ids), len(por_chat), sum(1 for c in por_chat if c.startswith("lid:")))


async def _revisar_historial(instancia: str, mensajes: list[dict]) -> None:
    """Mensajes de hoy (desde la apertura) que llegaron antes de vincular el WhatsApp.

    Por chat: si lo último lo escribió la dueña, ya está atendido y no se toca. Si no, lo anterior de hoy se guarda
    como contexto (sin contestar) y lo que el cliente escribió después de la última respuesta de la dueña se atiende.
    """
    if not mensajes:
        return
    if settings.es_cuaderno:
        await _historial_al_cuaderno(instancia, mensajes)
        return
    if not settings.BOT_LEER_DESDE_APERTURA:
        return
    cuenta = await run_in_threadpool(cuenta_por_instancia, instancia)
    if not cuenta or not cuenta.bot_activo:
        return
    desde = await run_in_threadpool(_desde_apertura, cuenta)

    por_chat: dict[str, list[tuple[float, dict]]] = {}
    for msg in mensajes:
        key = msg.get("key") or {}
        marca = _marca(msg)
        if marca is None or marca < desde or not humano.es_chat_privado(key.get("remoteJid")):
            continue
        if _texto_y_tipo(msg)[1] in TIPOS_IGNORADOS:
            continue
        por_chat.setdefault(key["remoteJid"], []).append((marca, msg))

    pendientes_total = sin_telefono = 0
    for remote_jid, lista in por_chat.items():
        lista.sort(key=lambda par: par[0])
        ultimo_de_la_duena = max((i for i, (_, m) in enumerate(lista) if (m.get("key") or {}).get("fromMe")), default=-1)
        pendientes = [m for _, m in lista[ultimo_de_la_duena + 1:]]
        telefono = next((t for t in (humano.telefono_de_key(m.get("key") or {}) for _, m in lista) if t), None)
        if not telefono:
            sin_telefono += 1
            if sin_telefono == 1:  # Para diagnosticar: qué trae la llave (sin texto del mensaje)
                logger.info("Historial: chat sin teléfono, llave de ejemplo: %s", {k: v for k, v in (lista[0][1].get("key") or {}).items() if k != "id"})
            continue
        # Contexto: lo que se habló hoy antes (una sola vez por mensaje), aunque ya esté atendido,
        # para que el bot sepa lo que se acordó si el cliente vuelve a escribir
        for _, m in lista[:ultimo_de_la_duena + 1]:
            k = m.get("key") or {}
            if k.get("id") and await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, k["id"], cuenta.restaurante_id):
                texto, tipo = _texto_y_tipo(m)
                rol = "duena" if k.get("fromMe") else "cliente"
                await run_in_threadpool(conversaciones.anotar, cuenta.restaurante_id, telefono, rol, _texto_para_historial(texto, tipo))
        if not pendientes:
            continue  # La dueña contestó al último: ya está atendido
        for m in pendientes:
            await _revisar_mensaje(instancia, m)
        pendientes_total += 1
    if por_chat:
        logger.info("Historial al vincular: %s chats de hoy, %s con mensajes por atender, %s sin teléfono",
                    len(por_chat), pendientes_total, sin_telefono)


async def _revisar_mensaje(instancia: str, msg: dict) -> None:
    key = msg.get("key") or {}
    remote_jid = key.get("remoteJid")
    if not humano.es_chat_privado(remote_jid):
        return  # Grupos, estados, canales y difusiones: nunca

    cuenta = await run_in_threadpool(cuenta_por_instancia, instancia)
    if not cuenta:
        logger.warning("Mensaje para una instancia no registrada: %s", instancia)
        return
    telefono = _clave_del_chat(key)
    if not telefono:
        return

    texto, tipo = _texto_y_tipo(msg)
    if settings.es_cuaderno:
        if key.get("fromMe") and await run_in_threadpool(menu_por_chat.es_su_propio_chat, instancia, telefono):
            # Su propio chat ("Tú"): nunca es un pedido. La foto que se manda ahí es el menú del día (26/11)
            if _lid_de(key):
                await run_in_threadpool(aprender_lid, _lid_de(key), telefono)
            await _foto_en_su_chat(instancia, cuenta, msg)
            return
        await _al_cuaderno(instancia, cuenta, telefono, msg, texto, tipo)
        return
    if key.get("fromMe"):
        # Lo escribió la dueña desde su celular: el bot se hace a un lado con ese cliente
        # y se guarda lo que ella dijo para que el bot lo sepa al volver
        if not cola.es_del_bot(key.get("id"), remote_jid, telefono):
            await run_in_threadpool(
                conversaciones.pausar, cuenta.restaurante_id, telefono, settings.BOT_PAUSA_HUMANO_MINUTOS
            )
            if tipo not in TIPOS_IGNORADOS:
                await run_in_threadpool(conversaciones.anotar, cuenta.restaurante_id, telefono, "duena", _texto_para_historial(texto, tipo))
        return

    if not cuenta.bot_activo:
        return
    if tipo in TIPOS_IGNORADOS:
        return
    if await run_in_threadpool(conversaciones.esta_pausado, cuenta.restaurante_id, telefono):
        # El bot no contesta, pero la plática se guarda (una sola vez por mensaje)
        mensaje_id = key.get("id")
        if mensaje_id and await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, mensaje_id, cuenta.restaurante_id):
            await run_in_threadpool(conversaciones.anotar, cuenta.restaurante_id, telefono, "cliente", _texto_para_historial(texto, tipo))
        return
    # Fuera de horario no se toca: el mensaje queda sin leer para que lo vea la dueña
    if not await run_in_threadpool(_en_horario, cuenta):
        return
    if not await run_in_threadpool(_es_reciente, msg, cuenta):
        return

    mensaje_id = key.get("id")
    if not mensaje_id:
        return
    if not await run_in_threadpool(conversaciones.registrar_mensaje_nuevo, mensaje_id, cuenta.restaurante_id):
        return

    evento = bot.MensajeEntrante(
        wa_message_id=mensaje_id,
        tipo=tipo,
        texto=texto,
        media_id=mensaje_id if tipo == "audio" else None,
        nombre_perfil=msg.get("pushName"),
        remote_jid=remote_jid,
    )
    agrupador.agregar((instancia, telefono), evento)
