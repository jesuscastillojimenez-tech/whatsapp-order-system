"""Hora pico: "Con gusto, ya quedó anotado su pedido" cuando la dueña no alcanza a contestar (pedido de Jesús, 30/11).

Es lo ÚNICO que el sistema le escribe a un cliente por su cuenta. De 12:00 a 16:00, uno o dos minutos después de que
un cliente manda su pedido y el sistema lo anota, si la dueña no le ha contestado se le manda un mensaje corto y fijo
(uno de `TEXTOS`, al azar, para que no sean todos iguales). No se manda si:
- la dueña ya escribió algo después del último mensaje del cliente;
- el pedido quedó con algo por revisar (no dijo el lugar, la sopa o el guisado, pidió algo que no está en el menú…):
  ahí hace falta que ella le pregunte, y un "ya quedó anotado" le haría creer al cliente que todo está completo;
- el pedido se canceló, el mensaje del cliente ya es viejo (lo que llega junto al escanear el QR) o ya se le respondió.
Se apaga con `ACUSE_ACTIVO=false` en `backend/.env`.
"""
import asyncio
import logging
import random
import time
from collections import deque
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi.concurrency import run_in_threadpool

from app.core.config import settings
from app.services import conversaciones, pedidos
from app.services import whatsapp_evolution as evolution
from app.services.database import supabase

logger = logging.getLogger(__name__)

# Breves, de usted (así escribe la dueña) y diciendo que el pedido ya quedó anotado. El backend no manda otro texto.
TEXTOS = (
    "Con gusto 😊 ya quedó anotado su pedido",
    "Claro que sí, ya quedó anotado su pedido",
    "Con gusto, ya tenemos anotado su pedido 👍",
    "Claro, con gusto. Su pedido ya quedó anotado",
)
ETIQUETA = "Respuesta automática"
MINUTOS_MAXIMO = 8.0          # Un mensaje del cliente más viejo que esto ya no se contesta
# Mensajes guardados como de la dueña que NO le llegaron al cliente (notas internas del panel)
_NOTA_INTERNA = "(Aviso del panel"

_pendientes: dict[tuple, asyncio.Task] = {}
_respondidos: dict[tuple, str] = {}   # (instancia, teléfono) → hora del mensaje del cliente al que ya se le respondió
_mandados: deque = deque(maxlen=500)  # Cuándo se mandó cada respuesta (tope por hora)


def _momento(ts: Optional[str]) -> Optional[datetime]:
    try:
        momento = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)


def _minutos(hhmm: str) -> int:
    horas, _, minutos = hhmm.partition(":")
    return int(horas) * 60 + int(minutos or 0)


def en_hora_pico(momento: datetime, zona: str, desde: Optional[str] = None, hasta: Optional[str] = None) -> bool:
    """¿Ese momento cae en la hora pico (12:00 a 16:00, hora del negocio)? El fin no se incluye."""
    local = momento.astimezone(ZoneInfo(zona))
    return _minutos(desde or settings.ACUSE_DESDE) <= local.hour * 60 + local.minute < _minutos(hasta or settings.ACUSE_HASTA)


def por_que_no(historial: list[dict], ahora: datetime, zona: str, notas: Optional[str], ya_respondido: Optional[str]) -> Optional[str]:
    """Por qué NO se le responde solo a ese chat; None = sí se le responde. Función pura.
    `historial`: los mensajes de hoy, en orden. `ya_respondido`: hora del mensaje al que ya se le respondió."""
    del_cliente = [i for i, h in enumerate(historial) if h.get("rol") == "cliente"]
    if not del_cliente:
        return "el cliente no ha escrito hoy"
    ultimo = historial[del_cliente[-1]]
    cuando = _momento(ultimo.get("ts"))
    if cuando is None:
        return "no se sabe a qué hora escribió"
    if any(h.get("rol") != "cliente" and not str(h.get("texto") or "").startswith(_NOTA_INTERNA)
           for h in historial[del_cliente[-1] + 1:]):
        return "la dueña ya le contestó"
    if ya_respondido and ya_respondido == ultimo.get("ts"):
        return "ya se le respondió a ese mensaje"
    if not en_hora_pico(cuando, zona):
        return "no escribió en la hora pico"
    if (ahora - cuando).total_seconds() > MINUTOS_MAXIMO * 60:
        return "su mensaje ya es viejo"
    if "⚠" in (notas or "") or "revisar" in (notas or "").lower():
        return "su pedido tiene algo por revisar: le contesta la dueña"
    return None


def programar(instancia: str, telefono: str) -> None:
    """Se acaba de anotar (o rehacer) el pedido de ese chat: en uno o dos minutos se le responde, si hace falta."""
    if not settings.ACUSE_ACTIVO:
        return
    clave = (instancia, telefono)
    anterior = _pendientes.pop(clave, None)
    if anterior and not anterior.done():
        anterior.cancel()  # Volvió a escribir y el pedido cambió: la espera empieza otra vez
    _pendientes[clave] = asyncio.create_task(_esperar_y_responder(instancia, telefono))


async def _esperar_y_responder(instancia: str, telefono: str) -> None:
    clave = (instancia, telefono)
    try:
        await asyncio.sleep(random.uniform(settings.ACUSE_ESPERA_MIN_SEGUNDOS, settings.ACUSE_ESPERA_MAX_SEGUNDOS))
        await responder(instancia, telefono)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001 - una respuesta de cortesía nunca debe tumbar nada
        logger.exception("Respuesta automática a %s: falló", telefono)
    finally:
        if _pendientes.get(clave) is asyncio.current_task():
            _pendientes.pop(clave, None)


def _datos(cuenta, telefono: str) -> dict:
    """Lo que hace falta para decidir (lecturas a la base: va en otro hilo)."""
    rid = cuenta.restaurante_id
    zona = pedidos.datos_restaurante(rid).get("zona_horaria") or "America/Mexico_City"
    conv = conversaciones.cargar(rid, telefono)
    hoy = datetime.now(ZoneInfo(zona)).date().isoformat()
    anotado = conv.borrador if (conv.borrador or {}).get("pedido_id") and (conv.borrador or {}).get("fecha") == hoy else None
    pedido = None
    if anotado:
        filas = supabase.table("pedidos").select("folio, estado, notas").eq("id", anotado["pedido_id"]).execute().data
        pedido = filas[0] if filas else None
    return {"zona": zona, "historial": conversaciones.de_hoy(conv.historial, zona), "pedido": pedido}


async def responder(instancia: str, telefono: str) -> bool:
    from app.services import avisar_bajar
    from app.services.cola_salida import cola

    cuenta = await run_in_threadpool(evolution.cuenta_por_instancia, instancia)
    if not cuenta or not cuenta.bot_activo:
        return False
    d = await run_in_threadpool(_datos, cuenta, telefono)
    pedido = d["pedido"]
    if not pedido or pedido.get("estado") == "CANCELADO":
        logger.info("Respuesta automática a %s: no se manda (ya no tiene pedido anotado)", telefono)
        return False
    clave = (instancia, telefono)
    motivo = por_que_no(d["historial"], datetime.now(timezone.utc), d["zona"], pedido.get("notas"), _respondidos.get(clave))
    if not motivo and sum(1 for t in _mandados if time.time() - t < 3600) >= settings.ACUSE_MAX_POR_HORA:
        motivo = f"ya van {settings.ACUSE_MAX_POR_HORA} en esta hora"
    if motivo:
        logger.info("Respuesta automática a %s (pedido #%s): no se manda (%s)", telefono, pedido.get("folio"), motivo)
        return False
    jid = avisar_bajar.jid_para(telefono)
    texto = random.choice(TEXTOS)
    if not jid or not await cola.mandar_aviso(cuenta, telefono, jid, texto, ETIQUETA):
        logger.warning("Respuesta automática a %s (pedido #%s): no se pudo mandar", telefono, pedido.get("folio"))
        return False
    _respondidos[clave] = next(h.get("ts") for h in reversed(d["historial"]) if h.get("rol") == "cliente")
    _mandados.append(time.time())
    logger.info("Respuesta automática a %s (pedido #%s): «%s»", telefono, pedido.get("folio"), texto)
    return True
