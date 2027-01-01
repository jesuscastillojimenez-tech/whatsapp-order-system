"""Chats de hoy en los que el cliente mandó una nota de voz o una foto y NO quedó ningún pedido anotado.

En modo cuaderno la IA no escucha audios ni ve fotos: si el pedido venía solo ahí, no se anota. Esto no cambia cómo
se anota nada; solo saca la lista para que Hoy le avise a la dueña y ella revise el chat.
"""
import logging
from datetime import datetime, time
from typing import Optional
from zoneinfo import ZoneInfo

from app.services import agenda, conversaciones
from app.services.database import supabase

logger = logging.getLogger(__name__)

# Así guarda `webhooks._texto_para_historial` lo que no es texto
NOTA_DE_VOZ = "[nota de voz]"
FOTO = "[foto, archivo o sticker]"


def revisar_chat(historial: list[dict], borrador: Optional[dict], zona: str, hoy: str) -> Optional[dict]:
    """{"tipo": "voz" | "foto" | "duda", "hora": iso, "ultimo_texto": str | None, "motivo"?} si hoy mandó voz o foto
    y no tiene pedido de hoy, o si pidió algo que no se pudo anotar ("duda"); None si no hay nada que avisar.
    Función pura (sin base de datos)."""
    if isinstance(borrador, dict) and borrador.get("pedido_id") and borrador.get("fecha") == hoy:
        return None  # Ya tiene pedido: si además mandó voz, el propio pedido trae "⚠ Revisar: nota de voz"
    del_cliente = [h for h in conversaciones.de_hoy(historial or [], zona) if h.get("rol") == "cliente"]
    if isinstance(borrador, dict) and borrador.get("sin_anotar") and borrador.get("fecha") == hoy and del_cliente:
        # El sistema leyó que pidió algo y no lo pudo anotar (ver `bot._marcar_sin_anotar`)
        escritos = [h for h in del_cliente if (h.get("texto") or "").strip() not in (NOTA_DE_VOZ, FOTO)]
        ultimo = (escritos or del_cliente)[-1]
        return {"tipo": "duda", "hora": ultimo.get("ts"), "ultimo_texto": ultimo.get("texto") if escritos else None,
                "motivo": borrador["sin_anotar"]}
    voces = [h for h in del_cliente if (h.get("texto") or "").strip() == NOTA_DE_VOZ]
    fotos = [h for h in del_cliente if (h.get("texto") or "").strip() == FOTO]
    if not voces and not fotos:
        return None
    escritos = [h.get("texto") for h in del_cliente if (h.get("texto") or "").strip() not in (NOTA_DE_VOZ, FOTO)]
    ultimo = (voces or fotos)[-1]
    return {"tipo": "voz" if voces else "foto", "hora": ultimo.get("ts"), "ultimo_texto": escritos[-1] if escritos else None}


def _inicio_de_hoy_utc(zona: str) -> str:
    ahora = datetime.now(ZoneInfo(zona))
    return datetime.combine(ahora.date(), time(0, 0), tzinfo=ahora.tzinfo).astimezone(ZoneInfo("UTC")).isoformat()


def claves_del_cliente(telefono: str, mapa: dict[str, str]) -> set[str]:
    """Todas las formas en que puede estar guardado el mismo cliente: su número con y sin el 1 de celular (521… / 52…)
    y su código de WhatsApp ("lid:…"). `mapa`: {código LID: número}. Función pura."""
    if telefono.startswith("lid:"):
        lids = {telefono.removeprefix("lid:")}
        numero = agenda.numero_normal(mapa.get(telefono.removeprefix("lid:")))
    else:
        lids, numero = set(), agenda.numero_normal(telefono)
    claves = {telefono}
    if numero:
        lids |= {lid for lid, n in mapa.items() if agenda.numero_normal(n) == numero}
        claves.add(numero)
        if numero.startswith("521") and len(numero) == 13:
            claves.add("52" + numero[3:])
    return claves | {f"lid:{lid}" for lid in lids}


def _sin_fotos_de_quien_ya_pidio(restaurante_id: str, hoy: str, encontrados: list[dict]) -> list[dict]:
    """Quita los avisos de FOTO de los clientes que ya tienen un pedido de hoy sin cancelar: casi siempre es el
    comprobante de pago y el aviso rojo solo estorbaba. El pedido puede estar guardado con otra clave del mismo cliente
    (su código "lid:…" o su número), por eso se buscan todas. La nota de voz y la duda se avisan siempre."""
    from app.services import whatsapp_evolution as evolution

    try:
        filas = (
            supabase.table("pedidos").select("cliente_telefono")
            .eq("restaurante_id", restaurante_id).eq("fecha_operacion", hoy).neq("estado", "CANCELADO").execute().data or []
        )
        con_pedido = {f["cliente_telefono"] for f in filas if f.get("cliente_telefono")}
        if not con_pedido:
            return encontrados
        try:
            mapa = evolution.mapa_lid_a_telefono()
        except Exception:  # noqa: BLE001 - sin el mapa se compara solo por número
            mapa = {}
        return [e for e in encontrados if e["tipo"] != "foto" or not (claves_del_cliente(e["telefono"], mapa) & con_pedido)]
    except Exception as e:  # noqa: BLE001 - ante la duda se avisa: es mejor que callar
        logger.warning("Sin pedido: no se pudo ver quién ya tiene pedido hoy (%s)", e)
        return encontrados


def de_hoy(restaurante_id: str, zona: str, instancia: Optional[str] = None, con_rechazados: bool = False) -> list[dict]:
    """La lista para el panel, del más reciente al más viejo: [{"telefono", "nombre", "tipo", "hora", "ultimo_texto"}].
    Lo que la dueña rechazó en la alerta "no está en el menú" ya no sale (salvo `con_rechazados`)."""
    from app.services import fuera_del_menu

    hoy = datetime.now(ZoneInfo(zona)).date().isoformat()
    filas = (
        supabase.table("conversaciones").select("telefono, historial, borrador")
        .eq("restaurante_id", restaurante_id).gte("updated_at", _inicio_de_hoy_utc(zona)).execute().data or []
    )
    encontrados = []
    for f in filas:
        aviso = revisar_chat(f.get("historial") or [], f.get("borrador"), zona, hoy)
        if aviso and aviso["tipo"] == "duda" and not con_rechazados and fuera_del_menu.rechazado_el_chat(hoy, f["telefono"]):
            continue
        if aviso:
            encontrados.append({"telefono": f["telefono"], **aviso})
    if any(e["tipo"] == "foto" for e in encontrados):
        encontrados = _sin_fotos_de_quien_ya_pidio(restaurante_id, hoy, encontrados)
    if not encontrados:
        return []

    telefonos = [e["telefono"] for e in encontrados]
    try:
        clientes = (
            supabase.table("clientes").select("telefono, nombre, costumbre")
            .eq("restaurante_id", restaurante_id).in_("telefono", telefonos).execute().data or []
        )
    except Exception as e:  # noqa: BLE001 - sin la migración 11 no hay columna de costumbre
        logger.warning("Sin pedido: no se pudieron leer las fichas (%s)", e)
        clientes = (
            supabase.table("clientes").select("telefono, nombre")
            .eq("restaurante_id", restaurante_id).in_("telefono", telefonos).execute().data or []
        )
    por_telefono = {c["telefono"]: c for c in clientes}

    salida = []
    for e in encontrados:
        cliente = por_telefono.get(e["telefono"]) or {}
        no_es_cliente = (cliente.get("costumbre") or {}).get("es_cliente") is False
        if no_es_cliente and e["tipo"] == "foto":  # (una "duda" o una nota de voz sí se avisan siempre)
            continue  # Proveedores y familia mandan fotos todo el día; una nota de voz sí se avisa siempre
        nombre = cliente.get("nombre")
        if not nombre and instancia and not e["telefono"].startswith("lid:"):
            try:
                nombre = agenda.nombre_guardado(instancia, [e["telefono"]])
            except Exception:  # noqa: BLE001
                nombre = None
        salida.append({**e, "nombre": nombre})
    salida.sort(key=lambda x: x.get("hora") or "", reverse=True)
    return salida
