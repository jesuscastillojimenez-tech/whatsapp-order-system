"""Memoria de cada conversación en Supabase (sobrevive reinicios y está separada por negocio)."""
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from app.services.database import supabase

# Suficiente para la plática de un día completo (el cuaderno lee todo lo de hoy para sacar el pedido)
MAX_TURNOS_HISTORIAL = 80


@dataclass
class Conversacion:
    restaurante_id: str
    telefono: str
    historial: list[dict] = field(default_factory=list)  # [{"rol": "cliente"|"asistente", "texto": "...", "ts": iso}]
    borrador: Optional[dict] = None  # Pedido propuesto esperando confirmación
    actualizado: Optional[str] = None  # Última vez que se guardó (iso)
    pasar_a_la_duena: bool = False     # No se guarda: indica que el bot debe callarse con este cliente

    def agregar(self, rol: str, texto: str, mensaje_id: Optional[str] = None, ts: Optional[str] = None,
                cita: Optional[dict] = None) -> None:
        if texto:
            entrada = {"rol": rol, "texto": texto, "ts": ts or datetime.now(timezone.utc).isoformat()}
            if mensaje_id:
                entrada["id"] = mensaje_id
            if cita:
                entrada["cita"] = cita  # Responde a otro mensaje: {"id", "texto"} del citado (va aparte del texto)
            self.historial.append(entrada)
            self.historial = self.historial[-MAX_TURNOS_HISTORIAL:]


def _fecha_local(iso: Optional[str], zona: str):
    if not iso:
        return None
    try:
        momento = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(ZoneInfo(zona)).date()


def de_hoy(historial: list[dict], zona: str, ahora: Optional[datetime] = None) -> list[dict]:
    """Solo los mensajes de hoy (hora local). Los de días anteriores no se le pasan a la IA."""
    hoy = (ahora or datetime.now(ZoneInfo(zona))).astimezone(ZoneInfo(zona)).date()
    return [h for h in historial if _fecha_local(h.get("ts"), zona) == hoy]


def es_de_hoy(iso: Optional[str], zona: str, ahora: Optional[datetime] = None) -> bool:
    hoy = (ahora or datetime.now(ZoneInfo(zona))).astimezone(ZoneInfo(zona)).date()
    return _fecha_local(iso, zona) == hoy


def registrar_mensaje_nuevo(wa_message_id: str, restaurante_id: str) -> bool:
    """True si es la primera vez que vemos este mensaje; False si es un reintento/duplicado del webhook."""
    res = (
        supabase.table("whatsapp_mensajes_procesados")
        .upsert(
            {"wa_message_id": wa_message_id, "restaurante_id": restaurante_id},
            on_conflict="wa_message_id",
            ignore_duplicates=True,
        )
        .execute()
    )
    return bool(res.data)


def cargar(restaurante_id: str, telefono: str) -> Conversacion:
    res = (
        supabase.table("conversaciones")
        .select("historial, borrador, updated_at")
        .eq("restaurante_id", restaurante_id)
        .eq("telefono", telefono)
        .limit(1)
        .execute()
    )
    if not res.data:
        return Conversacion(restaurante_id, telefono)
    fila = res.data[0]
    return Conversacion(restaurante_id, telefono, fila.get("historial") or [], fila.get("borrador"), fila.get("updated_at"))


def guardar(conv: Conversacion) -> None:
    supabase.table("conversaciones").upsert(
        {
            "restaurante_id": conv.restaurante_id,
            "telefono": conv.telefono,
            "historial": conv.historial,
            "borrador": conv.borrador,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
        on_conflict="restaurante_id,telefono",
    ).execute()


def _pausado_hasta(restaurante_id: str, telefono: str) -> Optional[datetime]:
    res = (
        supabase.table("conversaciones")
        .select("pausado_hasta")
        .eq("restaurante_id", restaurante_id)
        .eq("telefono", telefono)
        .limit(1)
        .execute()
    )
    if not res.data or not res.data[0].get("pausado_hasta"):
        return None
    hasta = datetime.fromisoformat(res.data[0]["pausado_hasta"])
    return hasta if hasta.tzinfo else hasta.replace(tzinfo=timezone.utc)


def pausar(restaurante_id: str, telefono: str, minutos: float) -> None:
    """El bot no le habla a este cliente durante `minutos`. Nunca recorta una pausa más larga que ya exista."""
    hasta = datetime.now(timezone.utc) + timedelta(minutes=minutos)
    actual = _pausado_hasta(restaurante_id, telefono)
    if actual and actual >= hasta:
        return
    supabase.table("conversaciones").upsert(
        {"restaurante_id": restaurante_id, "telefono": telefono, "pausado_hasta": hasta.isoformat()},
        on_conflict="restaurante_id,telefono",
    ).execute()


def esta_pausado(restaurante_id: str, telefono: str) -> bool:
    hasta = _pausado_hasta(restaurante_id, telefono)
    return bool(hasta and hasta > datetime.now(timezone.utc))


def reanudar(restaurante_id: str, telefono: str) -> None:
    """El bot vuelve a atender a este cliente."""
    supabase.table("conversaciones").update({"pausado_hasta": None}).eq("restaurante_id", restaurante_id).eq(
        "telefono", telefono
    ).execute()


# Un candado por plática: dos mensajes que llegan juntos no se pisan al guardar el historial
_candados: dict[tuple, threading.Lock] = defaultdict(threading.Lock)


def anotar(restaurante_id: str, telefono: str, rol: str, texto: str,
           mensaje_id: Optional[str] = None, ts: Optional[str] = None, reemplaza: Optional[str] = None,
           cita: Optional[dict] = None) -> None:
    """Guarda un mensaje en la plática sin que el bot conteste (rol: cliente | duena | asistente).

    Así, cuando el bot vuelve a atender, sabe lo que se habló mientras estaba callado.
    `reemplaza`: el mensaje es la CORRECCIÓN de otro ("Editar" en WhatsApp) y ese es el id del original. Si el original
    está en la plática se le cambia el texto (no quedan los dos); si no llegó, la corrección entra como mensaje nuevo.
    `cita`: el mensaje RESPONDE a otro; {"id", "texto"} del citado. Se guarda aparte del texto.
    """
    if not texto:
        return
    with _candados[(restaurante_id, telefono)]:
        conv = cargar(restaurante_id, telefono)
        original = next((h for h in conv.historial if reemplaza and h.get("id") == reemplaza), None)
        ya_estaba = next((h for h in conv.historial if mensaje_id and h.get("id") == mensaje_id), None)
        if original:
            if original.get("texto") == texto:
                return  # Esa corrección ya estaba
            original["texto"] = texto
        elif ya_estaba:
            # Ya estaba (p. ej. llegó primero en el historial al vincular): solo se le agrega a cuál respondía, si faltaba
            if not cita or ya_estaba.get("cita"):
                return
            ya_estaba["cita"] = cita
        else:
            conv.agregar(rol, texto, mensaje_id, ts, cita)
        guardar(conv)


def _clave_entrada(h: dict) -> tuple:
    return ("id", h["id"]) if h.get("id") else ("texto", h.get("rol"), (h.get("texto") or "").strip())


def _juntar(base: list[dict], nuevas: list[dict]) -> list[dict]:
    """Une dos pláticas sin repetir mensajes (por id, o por quién y qué dijo) y las ordena por hora."""
    vistos = {_clave_entrada(h) for h in base}
    juntas = list(base)
    # Primero los mensajes normales y al final las correcciones ("Editar" en WhatsApp), para que encuentren su original
    for h in sorted(nuevas, key=lambda x: bool(x.get("reemplaza"))):
        reemplaza = h.get("reemplaza")
        if reemplaza:
            h = {k: v for k, v in h.items() if k != "reemplaza"}
            original = next((x for x in juntas if x.get("id") == reemplaza), None)
            if original and ("id", h.get("id")) not in vistos:
                # La corrección de un mensaje que sí llegó: queda un solo mensaje, con lo que se corrigió
                juntas[juntas.index(original)] = {**original, "texto": h.get("texto")}
                vistos.add(("id", h.get("id")))
                continue
        clave = _clave_entrada(h)
        # Un mensaje sin id (anotado en vivo) y el mismo con id (del historial) también cuentan como repetidos
        clave_texto = ("texto", h.get("rol"), (h.get("texto") or "").strip())
        if clave in vistos or clave_texto in vistos:
            # El mensaje ya estaba; si ahora se sabe a cuál respondía (al releer el día desde Evolution), se le agrega
            if h.get("cita") and h.get("id"):
                ya = next((x for x in juntas if x.get("id") == h["id"]), None)
                if ya is not None and not ya.get("cita"):
                    juntas[juntas.index(ya)] = {**ya, "cita": h["cita"]}
            continue
        vistos.add(clave)
        vistos.add(clave_texto)
        juntas.append(h)
    juntas.sort(key=lambda h: h.get("ts") or "")
    return juntas[-MAX_TURNOS_HISTORIAL:]


def fusionar(restaurante_id: str, telefono: str, entradas: list[dict]) -> None:
    """Agrega a la plática los mensajes del historial de WhatsApp (con su id y hora real) sin duplicar."""
    if not entradas:
        return
    with _candados[(restaurante_id, telefono)]:
        conv = cargar(restaurante_id, telefono)
        conv.historial = _juntar(conv.historial, entradas)
        guardar(conv)


def absorber(restaurante_id: str, telefono: str, otra_clave: str) -> Optional[dict]:
    """Pasa a la plática de `telefono` lo guardado bajo `otra_clave` (un "lid:..." sin número) y la borra.

    WhatsApp a veces identifica al cliente con un código (LID) en el historial y con su número en los mensajes nuevos;
    así queda una sola plática y un solo pedido. Si las dos tenían pedido anotado, se queda el más antiguo (folio menor).
    Devuelve None si no había nada que juntar, o {"descartado": borrador | None} con el pedido repetido a cancelar.
    """
    with _candados[(restaurante_id, otra_clave)]:
        res = (
            supabase.table("conversaciones").select("historial, borrador")
            .eq("restaurante_id", restaurante_id).eq("telefono", otra_clave).limit(1).execute().data
        )
        if not res:
            return None
        descartado = None
        with _candados[(restaurante_id, telefono)]:
            conv = cargar(restaurante_id, telefono)
            conv.historial = _juntar(conv.historial, res[0].get("historial") or [])
            del_otro = res[0].get("borrador") or {}
            propio = conv.borrador or {}
            if del_otro.get("pedido_id") and propio.get("pedido_id") and del_otro["pedido_id"] != propio["pedido_id"]:
                quedan = sorted([propio, del_otro], key=lambda b: b.get("folio") or 0)
                conv.borrador, descartado = quedan[0], quedan[1]
            elif del_otro.get("pedido_id") and not propio.get("pedido_id"):
                conv.borrador = del_otro
            guardar(conv)
        supabase.table("conversaciones").delete().eq("restaurante_id", restaurante_id).eq("telefono", otra_clave).execute()
    return {"descartado": descartado}


def guardar_borrador(restaurante_id: str, telefono: str, borrador: Optional[dict]) -> None:
    """Guarda solo el pedido anotado de la plática, sin tocar el historial (que se sigue llenando aparte)."""
    with _candados[(restaurante_id, telefono)]:
        supabase.table("conversaciones").update({"borrador": borrador}).eq("restaurante_id", restaurante_id).eq(
            "telefono", telefono
        ).execute()
