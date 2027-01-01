"""Botón de Empaque "📣 Avisar que bajen" (pedido de Jesús, 27/11).

La dueña marca en Empaque los lugares a los que ya llegó el repartidor y con un toque les manda a SUS clientes de hoy
un WhatsApp para que bajen por su pedido. Solo a los chats con pedido de hoy (no cancelado) en esos lugares; un mensaje
por chat aunque tenga varios pedidos. Se manda de uno en uno con una pausa corta (muchos mensajes iguales de golpe
pueden hacer que WhatsApp bloquee el número) y se recuerda a quién ya se le avisó hoy, para no avisar dos veces.
"""
import asyncio
import json
import logging
import random
import threading
from pathlib import Path
from typing import Optional

from app.core.config import settings
from app.services.database import supabase

logger = logging.getLogger(__name__)

# El ÚNICO mensaje que manda el botón (decisión de Jesús, 27/11: breve y fijo; el sistema no escribe nada más)
TEXTO = "¡Hola! Ya puedes bajar por tu pedido 🛵"
MAXIMO_POR_VEZ = 80          # Un toque no puede mandar más que esto (por si se marcan todos por error)
PAUSA_ENTRE_MENSAJES = (2.0, 4.0)

_candado = threading.Lock()


def _archivo() -> Path:
    return Path(settings.AVISOS_BAJAR_ARCHIVO)


def _leer() -> dict:
    try:
        return json.loads(_archivo().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def avisados_hoy(hoy: str) -> dict[str, str]:
    """{pedido_id: "13:05"}: a qué pedidos de hoy ya se les avisó que bajen, y a qué hora."""
    return dict(_leer().get(hoy) or {})


def anotar_avisados(hoy: str, pedido_ids: list[str], hora: str) -> None:
    with _candado:
        datos = {hoy: _leer().get(hoy) or {}}  # Solo se guarda el día de hoy: lo de ayer ya no sirve
        for pid in pedido_ids:
            datos[hoy][pid] = hora
        _archivo().parent.mkdir(parents=True, exist_ok=True)
        _archivo().write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")


def chats_a_avisar(pedidos_de_hoy: list[dict], ya_avisados: dict[str, str], repetir: bool) -> tuple[list[dict], int]:
    """Junta los pedidos por chat: [{"telefono", "pedido_ids"}] y cuántos pedidos se saltaron por ya estar avisados.
    Un chat con un pedido avisado y otro no, sí se avisa (es otro pedido)."""
    por_chat: dict[str, list[str]] = {}
    saltados = 0
    for p in pedidos_de_hoy:
        tel = p.get("cliente_telefono")
        if not tel:
            continue
        if not repetir and p["id"] in ya_avisados:
            saltados += 1
            continue
        por_chat.setdefault(tel, []).append(p["id"])
    return [{"telefono": t, "pedido_ids": ids} for t, ids in por_chat.items()], saltados


def pedidos_de_hoy(restaurante_id: str, pedido_ids: list[str], hoy: str) -> list[dict]:
    """De esos ids, solo los de este negocio, de hoy y no cancelados (el panel podría mandar uno viejo)."""
    if not pedido_ids:
        return []
    return (
        supabase.table("pedidos").select("id, cliente_telefono")
        .eq("restaurante_id", restaurante_id).eq("fecha_operacion", hoy).neq("estado", "CANCELADO")
        .in_("id", pedido_ids).execute().data or []
    )


def jid_para(telefono: str) -> Optional[str]:
    """A dónde se le escribe: su número si se sabe; si solo hay código (LID), al código."""
    from app.services.bot import _jids_del_chat

    jids = _jids_del_chat(telefono)
    return next((j for j in jids if j.endswith("@s.whatsapp.net")), None) or next(iter(jids), None)


async def mandar(cuenta, chats: list[dict], texto: str, hoy: str, hora_de) -> None:
    """Manda el aviso a cada chat, de uno en uno. `hora_de()` da la hora local "HH:MM" del momento."""
    from app.services.cola_salida import cola

    enviados = fallidos = 0
    for i, chat in enumerate(chats):
        if i:
            await asyncio.sleep(random.uniform(*PAUSA_ENTRE_MENSAJES))
        jid = jid_para(chat["telefono"])
        ok = bool(jid) and await cola.mandar_aviso(cuenta, chat["telefono"], jid, texto)
        if ok:
            enviados += 1
            anotar_avisados(hoy, chat["pedido_ids"], hora_de())
        else:
            fallidos += 1
            logger.warning("Aviso para que baje: no se pudo mandar a %s", chat["telefono"])
    logger.info("Aviso para que bajen: %s mandados, %s sin mandar", enviados, fallidos)
