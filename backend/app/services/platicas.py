"""Lo que se escribió HOY en cada chat, para el buscador de Hoy.

Cuando un pedido llega sin número o sin nombre, la dueña necesita ver qué escribió ese cliente para encontrar su chat en
el WhatsApp del celular (buscando esas mismas palabras) y ponerle nombre y lugar. Esto no cambia cómo se anota nada.
"""
from datetime import datetime, time
from typing import Optional
from zoneinfo import ZoneInfo

from app.services import conversaciones
from app.services.database import supabase

MAX_MENSAJES = 30   # Por chat: los últimos del día
MAX_LETRAS = 300    # Por mensaje


def resumir(historial: list[dict], zona: str, ahora: Optional[datetime] = None) -> list[dict]:
    """Los mensajes de hoy del cliente y de la dueña: [{"rol": "cliente" | "duena", "texto", "ts"}]. Función pura."""
    salida = []
    for h in conversaciones.de_hoy(historial or [], zona, ahora):
        texto = (h.get("texto") or "").strip()
        if texto and h.get("rol") in ("cliente", "duena"):
            salida.append({"rol": h["rol"], "texto": texto[:MAX_LETRAS], "ts": h.get("ts")})
    return salida[-MAX_MENSAJES:]


def de_hoy(restaurante_id: str, zona: str) -> dict[str, list[dict]]:
    """{teléfono o "lid:…": mensajes de hoy} de los chats que se movieron hoy y tienen algo escrito hoy."""
    ahora = datetime.now(ZoneInfo(zona))
    inicio = datetime.combine(ahora.date(), time(0, 0), tzinfo=ahora.tzinfo).astimezone(ZoneInfo("UTC")).isoformat()
    filas = (
        supabase.table("conversaciones").select("telefono, historial")
        .eq("restaurante_id", restaurante_id).gte("updated_at", inicio).execute().data or []
    )
    platicas = {}
    for f in filas:
        mensajes = resumir(f.get("historial") or [], zona, ahora)
        if mensajes and f.get("telefono"):
            platicas[f["telefono"]] = mensajes
    return platicas
