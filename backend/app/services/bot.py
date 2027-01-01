"""Orquesta una conversación: lee mensajes, consulta a la IA, cotiza, confirma y crea el pedido.

No envía nada: devuelve el texto y `cola_salida` lo manda con ritmo humano.
En modo cuaderno (`anotar_desde_chat`) no hay texto que mandar: solo se anota el pedido.
"""
import json
import logging
import re
import threading
import unicodedata
from collections import Counter
from datetime import datetime
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo
from typing import Optional

from app.core.config import settings
from app.services import agenda, ai_service, conversaciones, pedidos, perfil_cliente
from app.services.perfil_cliente import PerfilCliente
from app.services.database import supabase
from app.services.whatsapp_evolution import CuentaWhatsApp, descargar_media

logger = logging.getLogger(__name__)

# El panel reconoce este texto para mostrar "pidió entrega en un lugar nuevo"
AVISO_LUGAR_NUEVO = "Déjame confirmar si llegamos a"


@dataclass
class Respuesta:
    texto: str
    pausar_minutos: float = 0  # Después de enviar, el bot se calla este tiempo con el cliente


@dataclass
class MensajeEntrante:
    wa_message_id: str
    tipo: str                      # "text" | "audio" | otros
    texto: Optional[str] = None
    media_id: Optional[str] = None  # Con Evolution es el id del mensaje que trae el audio
    nombre_perfil: Optional[str] = None
    remote_jid: Optional[str] = None  # A dónde se contesta (puede ser número@s.whatsapp.net o un @lid)


def atender(cuenta: CuentaWhatsApp, telefono: str, mensajes: list[MensajeEntrante], aviso: Optional[str] = None) -> Respuesta:
    """Devuelve la respuesta para el cliente (ya guardada en el historial).

    `aviso`: instrucción del sistema sin mensaje nuevo del cliente (p. ej. "la dueña confirmó que sí llegan").
    """
    restaurante = pedidos.datos_restaurante(cuenta.restaurante_id)
    zona = restaurante.get("zona_horaria") or "America/Mexico_City"

    textos, audios = _contenido(cuenta, mensajes)
    nombre_perfil = next((m.nombre_perfil for m in reversed(mensajes) if m.nombre_perfil), None)

    conv = conversaciones.cargar(cuenta.restaurante_id, telefono)
    if not conversaciones.es_de_hoy(conv.actualizado, zona):
        conv.borrador = None  # Un pedido propuesto ayer ya no aplica
    catalogo = pedidos.catalogo_del_dia(cuenta.restaurante_id)
    perfil = perfil_cliente.cargar(cuenta.restaurante_id, telefono, zona)
    cliente = _info_cliente(cuenta.restaurante_id, telefono, nombre_perfil, perfil)

    ia = ai_service.interpretar(
        negocio=restaurante["nombre"],
        ahora_local=pedidos.ahora_local(zona),
        catalogo=catalogo,
        cliente=cliente,
        historial=conversaciones.de_hoy(conv.historial, zona),
        borrador=conv.borrador,
        textos=textos,
        audios=audios,
        aviso_sistema=aviso,
    )

    lo_que_dijo = "\n".join(textos)
    if ia.transcripcion_audio:
        lo_que_dijo = f"{lo_que_dijo}\n🎤 {ia.transcripcion_audio}".strip()
    conv.agregar("cliente", lo_que_dijo)

    nombre = (ia.pedido.nombre_cliente if ia.pedido else None) or (cliente or {}).get("nombre") or nombre_perfil
    respuesta = _ejecutar(ia, conv, cuenta.restaurante_id, zona, catalogo, telefono, nombre, perfil)

    conv.agregar("asistente", respuesta)
    conversaciones.guardar(conv)
    pausa = settings.BOT_PAUSA_LUGAR_NUEVO_MINUTOS if conv.pasar_a_la_duena else 0
    return Respuesta(respuesta, pausa)


def _contenido(cuenta: CuentaWhatsApp, mensajes: list[MensajeEntrante]) -> tuple[list[str], list[tuple[bytes, str]]]:
    textos: list[str] = []
    audios: list[tuple[bytes, str]] = []
    for m in mensajes:
        if m.texto:
            textos.append(m.texto)
        elif m.tipo == "audio" and m.media_id:
            archivo = descargar_media(cuenta, m.media_id)
            if archivo:
                audios.append(archivo)
            else:
                textos.append("[Nota de voz que no se pudo escuchar: pídele que la repita o la escriba]")
        else:
            textos.append("[El cliente mandó una foto, sticker o archivo que no puedes ver: pídele que lo escriba]")
    return textos, audios


_COLUMNAS_CLIENTE = "nombre, notas, sede_habitual_id, sedes_entrega(nombre, activa)"
_COLUMNAS_FICHA = ", costumbre, costumbre_al, costumbre_duena"
_avisado_sin_menu: dict[str, str] = {}  # restaurante -> día en que ya se avisó que falta el menú
_hay_columnas_ficha = True  # False si la base aún no tiene la migración 11 (se sigue sin ficha)


def ficha_final(costumbre: Optional[dict], de_la_duena: Optional[dict]) -> Optional[dict]:
    """La ficha que se usa: lo deducido con lo que corrigió la dueña encima (lo de ella manda)."""
    corregido = {k: v for k, v in (de_la_duena or {}).items() if v not in (None, "", [])}
    ficha = {**(costumbre or {}), **corregido}
    if not any(v not in (None, "", [], 0) for v in ficha.values()):
        return None
    if corregido:
        ficha["corregido_por_la_duena"] = sorted(corregido)
    return ficha


def _info_cliente(restaurante_id: str, telefono: str, nombre_perfil: Optional[str], perfil: PerfilCliente) -> dict:
    global _hay_columnas_ficha
    info = {"telefono": telefono, "nombre_whatsapp": nombre_perfil, "es_cliente_nuevo": perfil.es_nuevo, "perfil": perfil.para_ia()}

    def consultar(columnas: str):
        return (
            supabase.table("clientes").select(columnas)
            .eq("restaurante_id", restaurante_id).eq("telefono", telefono).limit(1).execute()
        )

    if _hay_columnas_ficha:
        try:
            res = consultar(_COLUMNAS_CLIENTE + _COLUMNAS_FICHA)
        except Exception as e:  # noqa: BLE001 - la base todavía no tiene las columnas de la ficha
            _hay_columnas_ficha = False
            logger.warning("Sin ficha de costumbre (¿falta correr la migración 11?): %s", e)
            res = consultar(_COLUMNAS_CLIENTE)
    else:
        res = consultar(_COLUMNAS_CLIENTE)
    if res.data:
        fila = res.data[0]
        info.update(nombre=fila.get("nombre"), notas=fila.get("notas"))
        info["_ficha"] = {"ia": fila.get("costumbre"), "duena": fila.get("costumbre_duena"), "al": fila.get("costumbre_al")}
        ficha = ficha_final(fila.get("costumbre"), fila.get("costumbre_duena"))
        if ficha:
            info["costumbre"] = ficha
        sede = fila.get("sedes_entrega") or {}
        # Su lugar de siempre (el de su último pedido o el que le asignó la dueña); nunca el lugar interno "por confirmar"
        if fila.get("sede_habitual_id") and sede.get("activa") and sede.get("nombre") != pedidos.LUGAR_POR_CONFIRMAR:
            info["lugar_de_siempre"] = {"id": fila["sede_habitual_id"], "nombre": sede["nombre"]}
    return info


def opcion_de_ficha(opciones: list[dict], valor: Optional[str]) -> Optional[dict]:
    """La opción de hoy que corresponde a la costumbre: 'Consomé' -> Consomé; 'Sopa' -> Sopa de estrellita."""
    buscado = perfil_cliente.clave(valor)
    if not buscado:
        return None
    exacta = next((o for o in opciones if perfil_cliente.clave(o["nombre"]) == buscado), None)
    return exacta or next((o for o in opciones if perfil_cliente.clave(o["nombre"]).split(" ")[0] == buscado.split(" ")[0]), None)


_DICHO_HOY = {
    "SOPA": re.compile(r"\b(sop(a|as|ita|itas)|consom\w*)\b"),
    "ARROZ": re.compile(r"\b(arroz|arrocito|e?spag\w*|pasta|frijol\w*)\b"),
}


def nombrado_hoy(historial: list[dict]) -> frozenset:
    """Qué acompañamientos se NOMBRARON hoy en la plática: {"SOPA"} si se habló de sopa o consomé, {"ARROZ"} si de
    arroz, espagueti o frijoles. Regla de la dueña (18/11): la costumbre solo llena lo que hoy no se nombró; si hoy
    pidió una sopa o una guarnición (aunque no esté en el menú, ej. "sopa de verdura"), no se le cambia por la de
    siempre: se deja sin poner y se avisa. Función pura."""
    texto = perfil_cliente.clave(" ".join(str(h.get("texto") or "") for h in historial or []))
    return frozenset(categoria for categoria, patron in _DICHO_HOY.items() if patron.search(texto))


def _completar_corrida(pq, tiempos: list[dict], perfil: PerfilCliente, selecciones: list[dict],
                       ficha: Optional[dict] = None, ya_dicho: frozenset = frozenset()) -> tuple[list[str], list[str]]:
    """Llena sopa/arroz que faltan con su costumbre (ficha) o sus preferencias claras. Devuelve (lo que se completó,
    preguntas pendientes). `ya_dicho`: categorías que hoy sí se nombraron (ver `nombrado_hoy`): esas no se completan.

    El guisado nunca se completa. Los tiempos con una sola opción los asigna la base de datos.
    """
    elegidos = {s["tiempo_id"] for s in selecciones}
    omitidos = {o.strip().upper() for o in (getattr(pq, "omitidos", None) or [])}
    completados, preguntas = [], []
    for t in tiempos:
        opciones = t.get("opciones") or []
        if t["id"] in elegidos or len(opciones) <= 1 or t.get("categoria") in omitidos or t.get("categoria") in ya_dicho:
            continue
        if not t.get("obligatorio", True) and t.get("categoria") not in perfil_cliente.CATEGORIAS_DEL_PERFIL:
            continue
        de_ficha = (ficha or {}).get({"SOPA": "sopa", "ARROZ": "arroz"}.get(t.get("categoria"), ""))
        pref = perfil.preferencia_de(t.get("categoria")) if t.get("categoria") in perfil_cliente.CATEGORIAS_DEL_PERFIL else None
        opcion = opcion_de_ficha(opciones, de_ficha) or \
            next((o for o in opciones if pref and perfil_cliente.clave(o["nombre"]) == perfil_cliente.clave(pref.valor)), None)
        if opcion:
            selecciones.append({"tiempo_id": t["id"], "platillo_id": opcion["id"]})
            completados.append(opcion["nombre"])
        else:
            nombres = ", ".join(o["nombre"] for o in opciones)
            preguntas.append(f"¿Qué {t['nombre'].lower()} quieres? Hoy hay: {nombres}.")
    return completados, preguntas


def _ejecutar(
    ia: ai_service.RespuestaIA,
    conv: conversaciones.Conversacion,
    restaurante_id: str,
    zona: str,
    catalogo: dict,
    telefono: str,
    nombre: Optional[str],
    perfil: Optional[PerfilCliente] = None,
) -> str:
    if ia.accion == "PROPONER_PEDIDO" and ia.pedido:
        return _proponer(ia, conv, restaurante_id, zona, catalogo, perfil or PerfilCliente(), telefono, nombre)

    anotado = _pedido_anotado(conv)
    if ia.accion == "CONFIRMAR_PEDIDO" and conv.borrador and not anotado:
        return _confirmar(conv, restaurante_id, telefono, nombre)  # Borrador de antes del cambio (sin anotar)

    if ia.accion == "CANCELAR_PEDIDO":
        if anotado:
            if not pedidos.se_puede_cambiar(anotado["pedido_id"]):
                conv.pasar_a_la_duena = True
                return "Tu pedido ya está en preparación 🍲 Le aviso a la dueña para que te confirme."
            pedidos.cancelar(restaurante_id, anotado["pedido_id"])
        conv.borrador = None
        return ia.mensaje or "Va, cancelé ese pedido. ¿Se te ofrece otra cosa?"

    return ia.mensaje


def _pedido_anotado(conv) -> Optional[dict]:
    """El pedido de hoy que el bot ya anotó en esta plática (se puede corregir mientras no esté listo)."""
    b = conv.borrador
    return b if isinstance(b, dict) and b.get("pedido_id") else None


def _proponer(ia, conv, restaurante_id: str, zona: str, catalogo: dict, perfil: PerfilCliente,
              telefono: str = "", nombre: Optional[str] = None) -> str:
    pedido = ia.pedido
    ids_platillos = {p["id"]: p["nombre"] for p in catalogo.get("platillos", [])}
    paquetes_cat = {p["id"]: p for p in catalogo.get("paquetes", [])}

    items = []
    for p in pedido.platillos:
        if p.platillo_id not in ids_platillos:
            return "Perdón, no ubiqué algo de lo que pediste en el menú de hoy. ¿Me lo repites? 🙏"
        items.append({
            "platillo_id": p.platillo_id,
            "cantidad": max(1, p.cantidad),
            "notas": p.notas,
            "modificadores": [{"nombre": m} for m in p.modificadores],
        })

    paquetes = []
    del_perfil: list[str] = []      # Lo que se tomó de sus pedidos anteriores (se le muestra)
    preguntas: list[str] = []
    for pq in pedido.paquetes:
        if pq.paquete_id not in paquetes_cat:
            return "Perdón, hoy no tengo esa comida corrida. ¿Te muestro lo que sí hay?"
        opciones_validas = {
            t["id"]: {o["id"] for o in t.get("opciones", [])}
            for t in paquetes_cat[pq.paquete_id].get("tiempos", [])
        }
        selecciones = [
            {"tiempo_id": s.tiempo_id, "platillo_id": s.platillo_id}
            for s in pq.selecciones
            if s.platillo_id in opciones_validas.get(s.tiempo_id, set())
        ]
        completados, faltan = _completar_corrida(pq, paquetes_cat[pq.paquete_id].get("tiempos", []), perfil, selecciones)
        del_perfil += [c for c in completados if c not in del_perfil]
        preguntas += [f for f in faltan if f not in preguntas]
        paquetes.append({
            "paquete_id": pq.paquete_id,
            "cantidad": max(1, pq.cantidad),
            "notas": pq.notas,
            "selecciones": selecciones,
        })

    if not items and not paquetes:
        return ia.mensaje or "¿Qué te preparamos hoy?"

    # El lugar lo detecta la IA del mensaje; si es nuevo, se da de alta solo.
    # Si no lo dijo y siempre pide al mismo lugar (y sigue activo), se usa ese.
    sedes = catalogo.get("sedes", [])
    sede_id, lugar = pedido.sede_id, pedido.lugar_entrega
    if not sede_id and not (lugar or "").strip() and perfil.lugar and any(s["id"] == perfil.lugar.id for s in sedes):
        sede_id = perfil.lugar.id
        del_perfil.insert(0, f"entrega en {perfil.lugar.valor}")
    sede = pedidos.lugar_de_entrega(sedes, sede_id, lugar)
    lugar_nuevo = None if sede else pedidos.nombre_de_lugar(lugar)
    if lugar_nuevo:
        # No está en la lista: no se toma el pedido y la dueña decide si llegan ahí
        if not _pedido_anotado(conv):
            conv.borrador = None  # Si ya había uno anotado se conserva: "Sí llegamos" lo corrige
        conv.pasar_a_la_duena = True
        return f"{AVISO_LUGAR_NUEVO} {lugar_nuevo} y ahorita te aviso 🙏"
    if not sede:
        ejemplos = ", ".join(s["nombre"] for s in sedes[:4])
        preguntas.append(f"¿A dónde te lo llevamos? (por ejemplo: {ejemplos})" if ejemplos else "¿A dónde te lo llevamos?")

    if preguntas:
        return "\n".join(preguntas)

    try:
        cotizacion = pedidos.cotizar(restaurante_id, items, paquetes)
    except pedidos.PedidoInvalido as e:
        return f"Uy, {str(e)[:1].lower()}{str(e)[1:]}. ¿Quieres cambiar algo?"

    hora_ts = pedidos.hora_a_timestamp(pedido.hora_entrega, zona)
    hora_txt = pedido.hora_entrega if hora_ts else None
    resumen = pedidos.resumen_texto(cotizacion, sede["nombre"], hora_txt, pedido.metodo_pago)
    if del_perfil:
        resumen += f"\n\n✨ Como siempre: {', '.join(del_perfil)}. Si hoy quieres otra cosa, dime."

    # Se anota de una vez (en hora pico nadie alcanza a esperar el "sí" del cliente).
    # Si ya había uno anotado en esta plática, este lo reemplaza mientras cocina no lo haya terminado.
    anterior = _pedido_anotado(conv)
    if anterior and not pedidos.se_puede_cambiar(anterior["pedido_id"]):
        conv.pasar_a_la_duena = True
        return "Tu pedido ya está en preparación 🍲 Le aviso a la dueña del cambio para que te confirme."
    try:
        creado = pedidos.crear(
            restaurante_id=restaurante_id, sede_id=sede["id"], telefono=telefono, nombre=nombre,
            items=items, paquetes=paquetes, hora_programada=hora_ts, metodo_pago=pedido.metodo_pago,
        )
    except pedidos.PedidoInvalido as e:
        return f"Uy, {str(e)[:1].lower()}{str(e)[1:]}. ¿Quieres cambiar algo?"
    if anterior:
        pedidos.cancelar(restaurante_id, anterior["pedido_id"])

    conv.borrador = {
        "pedido_id": creado["pedido_id"],
        "folio": creado["folio"],
        "items": items,
        "paquetes": paquetes,
        "sede_id": sede["id"],
        "hora_programada": hora_ts,
        "metodo_pago": pedido.metodo_pago,
        "total": float(creado["total"]),
        "resumen": resumen,
    }
    introduccion = f"{ia.mensaje.strip()}\n\n" if ia.mensaje else ""
    titulo = "✅ Listo, corregí tu pedido" if anterior else "✅ Listo, ya quedó anotado tu pedido"
    return f"{introduccion}{titulo} *#{creado['folio']}*\n\n{resumen}\n\nSi algo no va, dime y lo corrijo."


def _confirmar(conv, restaurante_id: str, telefono: str, nombre: Optional[str]) -> str:
    b = conv.borrador
    try:
        creado = pedidos.crear(
            restaurante_id=restaurante_id,
            sede_id=b["sede_id"],
            telefono=telefono,
            nombre=nombre,
            items=b["items"],
            paquetes=b["paquetes"],
            hora_programada=b.get("hora_programada"),
            metodo_pago=b.get("metodo_pago"),
        )
    except pedidos.PedidoInvalido as e:
        conv.borrador = None
        return f"Uy, {str(e)[:1].lower()}{str(e)[1:]} 😕 ¿Quieres pedir otra cosa?"

    conv.borrador = {**b, "pedido_id": creado["pedido_id"], "folio": creado["folio"]}
    # Sin enlace de seguimiento: la dirección del panel solo abre en la red del local, no en el celular del cliente
    return (
        f"¡Listo! Tu pedido *#{creado['folio']}* ya está en cocina 🙌\n"
        f"Total: ${float(creado['total']):.2f}"
    )


# =====================================================================
# MODO CUADERNO: se lee la plática de hoy y se anota el pedido. Nunca se le escribe al cliente.
# =====================================================================

def _anotado_de_hoy(borrador, hoy: str) -> Optional[dict]:
    """El pedido que ya se anotó hoy para esta plática (o None)."""
    if not isinstance(borrador, dict) or not borrador.get("pedido_id"):
        return None
    fecha = borrador.get("fecha") or pedidos.fecha_de(borrador["pedido_id"])
    return borrador if fecha == hoy else None


_antecedentes_cache: dict[tuple, dict] = {}


def _jids_del_chat(telefono: str) -> list[str]:
    """Todas las formas en que WhatsApp identifica a este cliente (número con y sin el 1 de celular, y su LID)."""
    from app.services.whatsapp_evolution import mapa_lid_a_telefono

    mapa = mapa_lid_a_telefono()
    if telefono.startswith("lid:"):
        lid = telefono.removeprefix("lid:")
        numeros = [mapa[lid]] if lid in mapa else []
        lids = [lid]
    else:
        numeros = [telefono]
        lids = [l for l, n in mapa.items() if n == telefono]
    jids = [f"{l}@lid" for l in lids]
    for n in numeros:
        jids.append(f"{n}@s.whatsapp.net")
        if n.startswith("521") and len(n) == 13:  # México: 521XXXXXXXXXX y 52XXXXXXXXXX son el mismo
            jids.append(f"52{n[3:]}@s.whatsapp.net")
    return jids


def _numeros_de(jids: list[str]) -> list[str]:
    return [j.split("@")[0] for j in jids if j.endswith("@s.whatsapp.net")]


def _antecedentes(cuenta: CuentaWhatsApp, telefono: str, inicio_de_hoy: float, hoy: str) -> dict:
    """Pláticas de días anteriores (una vez al día por cliente)."""
    from app.services import whatsapp_evolution as evolution

    clave = (cuenta.restaurante_id, telefono, hoy)
    if clave in _antecedentes_cache:
        return _antecedentes_cache[clave]
    jids = _jids_del_chat(telefono)
    previos = evolution.historial_anterior(cuenta.instancia, jids, inicio_de_hoy)
    nombres = [m["nombre"] for m in previos if m.get("nombre") and not str(m["nombre"]).replace(" ", "").isdigit()]
    # Los nombres con que escribió son de su perfil de WhatsApp: nunca se toman como el nombre de la agenda
    agenda.aprender_perfiles(_numeros_de(jids), nombres)
    datos = {
        "platica": [{"fecha": datetime.fromtimestamp(m["ts"]).strftime("%d/%m %H:%M"), "rol": "duena" if m["duena"] else "cliente",
                     "texto": m["texto"]} for m in previos],
        "nombre_whatsapp_anterior": nombres[-1] if nombres else None,
    }
    _antecedentes_cache[clave] = datos
    return datos


def preparar_lectura(cuenta: CuentaWhatsApp, telefono: str) -> None:
    """Adelanta, mientras se espera por si el cliente manda otro mensaje, lo más lento de la primera lectura del día
    de un cliente: traer de Evolution sus pláticas de días anteriores (~1 s). Queda guardado para `anotar_desde_chat`.
    Si falla no pasa nada: la lectura lo vuelve a intentar."""
    try:
        zona = pedidos.datos_restaurante(cuenta.restaurante_id).get("zona_horaria") or "America/Mexico_City"
        ahora = pedidos.ahora_local(zona)
        inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        _antecedentes(cuenta, telefono, inicio, ahora.date().isoformat())
    except Exception as e:  # noqa: BLE001
        logger.info("Cuaderno %s: no se pudo adelantar el historial (%s)", telefono, e)


def _nombre_en_contactos(cuenta: CuentaWhatsApp, telefono: str) -> Optional[str]:
    """Cómo lo guardó la dueña en su celular ("Kevin ACME"), de la copia propia de la agenda (no se guarda en caché:
    al volver a vincular el WhatsApp llega la agenda completa)."""
    try:
        return agenda.nombre_guardado(cuenta.instancia, _numeros_de(_jids_del_chat(telefono)))
    except Exception as e:  # noqa: BLE001
        logger.warning("Cuaderno %s: sin agenda (%s)", telefono, e)
        return None


def _hhmm(ts: Optional[str], zona: str) -> Optional[str]:
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone(ZoneInfo(zona)).strftime("%H:%M")
    except (TypeError, ValueError):
        return None


def momento_del_pedido(historial: list[dict], a_las: Optional[str], zona: str,
                       despues_de: Optional[float] = None) -> Optional[str]:
    """Cuándo llegó el mensaje del cliente con el que pidió (ISO). Primero el que dijo la IA (HH:MM de la línea); si no,
    el primer mensaje del cliente que no sea cortesía ("hola", "buenos días"). `despues_de`: para un segundo pedido del
    mismo chat, solo cuenta lo que escribió después del primero."""
    del_cliente = [h for h in historial if h.get("rol") == "cliente" and h.get("ts")]
    if despues_de is not None:
        del_cliente = [h for h in del_cliente if (pedidos._epoch(h["ts"]) or 0) > despues_de] or del_cliente
    if not del_cliente:
        return None
    if a_las:
        a_las = a_las.strip().zfill(5)
        exacto = next((h for h in del_cliente if _hhmm(h["ts"], zona) == a_las), None)
        if exacto:
            return exacto["ts"]
    utiles = [h for h in del_cliente if not es_cortesia(h.get("texto"))]
    return (utiles or del_cliente)[0]["ts"]


_SIN_PESO_EN_NOMBRE = {"con", "para", "sin", "del", "los", "las", "una", "uno", "orden", "pieza", "extra", "plato", "media"}


def carta_a_medias(pedido, catalogo: dict, historial: list[dict], indicaciones: Optional[str] = None) -> list[str]:
    """Platillos de la CARTA que se anotaron cuando en la plática de hoy solo se dijo su primera palabra ("pechuga") y
    hoy hay un guisado del día que empieza igual ("Pechuga en crema de poblano"). Regla de la dueña (18/11): sin más
    señas es el guisado del día; la carta solo si dicen "asada", "empanizada"… Devuelve los avisos (vacío si todo bien).
    `indicaciones`: lo que la dueña escribió de ese cliente en su ficha ("siempre pide pechuga asada sola"): también
    cuenta como seña. Función pura."""
    texto = f" {perfil_cliente.clave(' '.join([*(str(h.get('texto') or '') for h in historial), indicaciones or '']))} "
    guisados = [o["nombre"] for pq in catalogo.get("paquetes") or [] for t in pq.get("tiempos") or []
                if t.get("categoria") == "GUISADO" for o in t.get("opciones") or []]
    por_id = {p["id"]: p for p in catalogo.get("platillos") or []}
    avisos = []
    for item in getattr(pedido, "platillos", None) or []:
        platillo = por_id.get(item.platillo_id) or {}
        palabras = perfil_cliente.clave(platillo.get("nombre")).split()
        if platillo.get("categoria") != "CARTA" or len(palabras) < 2:
            continue
        del_dia = [g for g in guisados if perfil_cliente.clave(g).split()[:1] == palabras[:1]]
        senas = [w for w in palabras[1:] if len(w) > 3 and w not in _SIN_PESO_EN_NOMBRE]
        if not del_dia or not senas or any(f" {w[:4]}" in texto for w in senas):
            continue  # No hay con qué confundirlo, o sí dijeron "asada" / "empanizada"
        aviso = f"dijo solo \"{palabras[0]}\": se anotó {platillo['nombre']} (carta) y hoy también hay {' y '.join(del_dia)}"
        if aviso not in avisos:
            avisos.append(aviso)
    return avisos


_CON_OPCION = re.compile(r"^(\S+).*?\s(\S+) o (?:de )?(\S+)")
# Cómo le dicen a cada opción ("alambre de carne" es el de res)
_OTRAS_FORMAS = {"res": ("res", "carne", "bistec"), "carne": ("carne", "res", "bistec")}
_PALABRAS_CERCA = 7


def _opciones_del_nombre(nombre: Optional[str]) -> Optional[tuple[str, str, str]]:
    """"Alambre de pollo o de res" → ("alambre", "pollo", "res"); None si el nombre no trae dos opciones."""
    m = _CON_OPCION.match(perfil_cliente.clave(nombre))
    return (m.group(1), m.group(2), m.group(3)) if m else None


def _opciones_dichas(palabras: list[str], opciones: tuple[str, str]) -> list[str]:
    """Cuáles de las dos opciones aparecen en esas palabras, en el orden en que se dijeron."""
    dichas = []
    for w in palabras:
        for o in opciones:
            if w in _OTRAS_FORMAS.get(o, (o,)) and o not in dichas:
                dichas.append(o)
                break
    return dichas


def elegir_opcion_de_la_carta(pedido, catalogo: dict, historial: list[dict]) -> list[str]:
    """Platillos de la carta que traen dos opciones en el nombre ("Alambre de pollo o de res"): deja escrito al inicio
    de la nota del platillo cuál eligió el cliente ("De pollo. Lleva: arroz y agua"), para que cocina y empaque no vean
    "pollo o res" como si faltara preguntar (18/11: pidió "alambre de pollo" y quedó "Alambre de pollo o de res").
    Primero vale lo que apuntó la IA en la nota; si no lo apuntó, lo que el cliente escribió junto al platillo. Si no
    se sabe, regresa el aviso para revisar. Cambia `notas` de esos platillos."""
    por_id = {p["id"]: p for p in catalogo.get("platillos") or []}
    escrito = perfil_cliente.clave(" ".join(str(h.get("texto") or "") for h in historial or [] if h.get("rol") == "cliente")).split()
    avisos = []
    for item in getattr(pedido, "platillos", None) or []:
        platillo = por_id.get(item.platillo_id) or {}
        partes = _opciones_del_nombre(platillo.get("nombre"))
        if platillo.get("categoria") != "CARTA" or pedidos.es_extra(platillo.get("nombre")) or not partes:
            continue
        primera, a, b = partes
        # 1. Lo que apuntó la IA (sin "Lleva: …", que habla de la sopa y el arroz)
        nota = perfil_cliente.clave(re.sub(r"lleva:?[^.;\n]*", " ", item.notas or "", flags=re.IGNORECASE)).split()
        elegidas = _opciones_dichas(nota, (a, b))
        if len(elegidas) != 1:
            # 2. Lo que escribió el cliente junto al platillo: "alambre de pollo". Vale la primera que dijo, salvo que
            #    sean varias y haya dicho las dos ("2 alambres, uno de pollo y uno de res")
            cerca: list[str] = []
            for k, w in enumerate(escrito):
                if w.startswith(primera[:5]):
                    cerca += [o for o in _opciones_dichas(escrito[k + 1:k + 1 + _PALABRAS_CERCA], (a, b)) if o not in cerca]
            elegidas = cerca[:1] if cerca and (len(cerca) == 1 or max(1, item.cantidad) == 1) else []
        if len(elegidas) != 1:
            aviso = f"falta saber si es de {a} o de {b} ({primera.capitalize()})"
            if aviso not in avisos:
                avisos.append(aviso)
            continue
        frase = f"De {elegidas[0]}"
        frases = [perfil_cliente.clave(s) for s in re.split(r"[.;\n]", item.notas or "")]
        if perfil_cliente.clave(frase) not in frases:
            item.notas = f"{frase}. {item.notas.strip()}" if (item.notas or "").strip() else frase
    return avisos


def _armar_para_cuaderno(pedido, catalogo: dict, perfil: PerfilCliente, ficha: Optional[dict] = None,
                         ya_dicho: frozenset = frozenset()) -> tuple[list, list, list[str], list[str]]:
    """Convierte lo que leyó la IA en items/paquetes válidos. Lo que falta se toma de la costumbre del cliente (ficha o
    perfil; se apunta en `costumbre`) SOLO si hoy no se nombró (`ya_dicho`, ver `nombrado_hoy`). Sin costumbre, o si hoy
    pidió una que no quedó clara, la sopa y el arroz NO se rellenan: se apunta para revisar (`avisos`). El guisado
    nunca se adivina."""
    avisos: list[str] = []
    costumbre: list[str] = []
    ids_platillos = {p["id"]: p for p in catalogo.get("platillos", [])}
    paquetes_cat = {p["id"]: p for p in catalogo.get("paquetes", [])}

    items = []
    for p in pedido.platillos:
        if p.platillo_id not in ids_platillos:
            avisos.append("algo de lo que pidió no está en el menú de hoy")
            continue
        items.append({
            "platillo_id": p.platillo_id,
            "cantidad": max(1, p.cantidad),
            "notas": p.notas,
            "modificadores": [{"nombre": m} for m in p.modificadores],
        })

    paquetes = []
    for pq in pedido.paquetes:
        paquete = paquetes_cat.get(pq.paquete_id)
        if not paquete:
            avisos.append("pidió una comida corrida que hoy no está disponible")
            continue
        tiempos = paquete.get("tiempos", [])
        validas = {t["id"]: {o["id"] for o in t.get("opciones", [])} for t in tiempos}
        selecciones = [
            {"tiempo_id": s.tiempo_id, "platillo_id": s.platillo_id}
            for s in pq.selecciones if s.platillo_id in validas.get(s.tiempo_id, set())
        ]
        notas_pq = pq.notas
        tiempo_arroz = next((t for t in tiempos if t.get("categoria") == "ARROZ"), None)
        omitidos_ia = {o.strip().upper() for o in (pq.omitidos or [])}
        if (tiempo_arroz and perfil_cliente.clave((ficha or {}).get("arroz")).startswith("frijol")
                and tiempo_arroz["id"] not in {s["tiempo_id"] for s in selecciones} and "ARROZ" not in omitidos_ia
                and "ARROZ" not in ya_dicho):
            # Siempre pide frijoles en vez de arroz y hoy no nombró ninguna guarnición: se le mandan frijoles (la clave
            # del panel queda "F"). Si hoy dijo arroz, espagueti o frijoles, manda lo de hoy.
            pq.omitidos = list(pq.omitidos or []) + ["ARROZ"]
            notas_pq = "; ".join(x for x in (notas_pq, "Con frijoles en vez de arroz") if x)
            costumbre.append("frijoles en vez de arroz")
        # "Frijoles y espagueti" (o "arroz y frijoles") sin nombrar sopa ni consomé: los frijoles van EN VEZ DE LA SOPA,
        # son sus dos guarniciones. No se le pone la sopa de su costumbre (25/11, Brenda: pidió frijoles y espagueti y
        # salió con consomé porque casi siempre lo pide).
        tiempo_sopa = next((t for t in tiempos if t.get("categoria") == "SOPA"), None)
        ya_elegidos = {s["tiempo_id"] for s in selecciones}
        nota_pareja = perfil_cliente.clave(notas_pq)
        if (tiempo_sopa and tiempo_arroz and tiempo_arroz["id"] in ya_elegidos and tiempo_sopa["id"] not in ya_elegidos
                and "SOPA" not in omitidos_ia and "SOPA" not in ya_dicho
                and re.search(r"\bfrijol", nota_pareja) and not re.search(r"sin frijol|extra|en (vez|lugar) de", nota_pareja)):
            pq.omitidos = list(pq.omitidos or []) + ["SOPA"]
            # La frase "Con frijoles" se cambia por la que entiende el panel (dos guarniciones, sin sopa)
            frases = [f.strip() for f in re.split(r"[.;]", notas_pq or "") if f.strip()
                      and perfil_cliente.clave(f) not in ("frijoles", "con frijoles", "lleva frijoles")]
            notas_pq = ". ".join([*frases, "Lleva también: frijoles (en vez de sopa)"])
        # Lo que siempre pide, si es claro y hoy no nombró otra cosa
        completados, _ = _completar_corrida(pq, tiempos, perfil, selecciones, ficha, ya_dicho)
        costumbre += [c.lower() for c in completados]
        elegidos = {s["tiempo_id"] for s in selecciones}
        omitidos = {o.strip().upper() for o in (pq.omitidos or [])}
        sin_guisado = False
        for t in tiempos:
            opciones = t.get("opciones") or []
            if t["id"] in elegidos or not opciones:
                continue  # Ya elegido u hoy no hay
            if t.get("categoria") in omitidos:
                if t.get("obligatorio", True):
                    # Lo pidió "sin" (ej. "arroz en lugar de consomé") pero la base exige ese tiempo: se anota igual y
                    # empaque ve la nota "Sin sopa" (si no, la base rechaza el pedido y se pierde)
                    selecciones.append({"tiempo_id": t["id"], "platillo_id": opciones[0]["id"]})
                    sin = f"Sin {t['nombre'].lower()}"
                    if sin.lower() not in (notas_pq or "").lower():
                        notas_pq = "; ".join(x for x in (notas_pq, sin) if x)
                continue
            if len(opciones) == 1:
                # Una sola opción de verdad: se manda explícita (la base también cuenta los "extra" de esa categoría)
                selecciones.append({"tiempo_id": t["id"], "platillo_id": opciones[0]["id"]})
                continue
            if t.get("categoria") == "GUISADO":
                # El guisado NUNCA se adivina: si no se sabe cuál pidió (no lo dijo, o pidió uno que hoy no está), esa
                # comida no se anota y queda el aviso para que la dueña lo vea. Antes se ponía el primero del menú y
                # cocina preparaba algo que nadie pidió (17/11: pidieron filete y salió chicharrón).
                sin_guisado = True
                break
            if not t.get("obligatorio", True):
                # No dijo cuál (sopa o consomé, arroz o espagueti) y tampoco tiene costumbre: NO se le pone nada. Queda
                # el aviso para preguntarle; antes se ponía la primera opción y salía con un consomé que no pidió.
                # Si hoy sí nombró una (ej. "sopa de verdura", que no hay) tampoco se le cambia por la de costumbre.
                que_haya = " que haya hoy" if t.get("categoria") in ya_dicho else ""
                avisos.append(f"no dijo {t['nombre'].lower()}{que_haya} ({' o '.join(o['nombre'] for o in opciones)})")
                continue
            # La base exige este tiempo: se pone la primera opción y la dueña lo revisa (eso lo arma empaque)
            selecciones.append({"tiempo_id": t["id"], "platillo_id": opciones[0]["id"]})
            if t.get("categoria") != "BEBIDA_DIA":
                # El agua va de cajón: que no la haya dicho no es un aviso (24/11: 13 de 67 pedidos lo traían)
                avisos.append(f"no dijo {t['nombre'].lower()} (se puso {opciones[0]['nombre']})")
        if sin_guisado:
            cuantas = max(1, pq.cantidad)
            dijo = f" (dijo: {notas_pq})" if notas_pq else ""
            avisos.append(f"{cuantas} comida{'s' if cuantas > 1 else ''} SIN ANOTAR: no se supo qué guisado{dijo}")
            continue
        paquetes.append({
            "paquete_id": pq.paquete_id, "cantidad": max(1, pq.cantidad), "notas": notas_pq, "selecciones": selecciones,
        })
    return items, paquetes, avisos, costumbre


_ES_SOLO_AGUA = re.compile(r"^\W*(el\s+)?agua\b(?!.*\b(sopa|consom|arroz|espag|frijol|lugar|hora))", re.IGNORECASE)


def _juntar_notas(revision: Optional[str], costumbre: list[str]) -> Optional[str]:
    """Primera línea "⚠ Revisar: …"; abajo, lo que se tomó de su costumbre ("📋 Como siempre: …")."""
    # El agua va incluida siempre: no es costumbre de nadie y solo ensucia la nota
    vistos = list(dict.fromkeys(c.strip() for c in costumbre if c and c.strip() and not _ES_SOLO_AGUA.search(c)))
    lineas = [revision, f"📋 Como siempre: {'; '.join(vistos)}" if vistos else None]
    return "\n".join(x for x in lineas if x) or None


_PALABRAS_DE_LUGAR_SIN_PESO = {"edificio", "torre", "oficina", "oficinas", "plaza", "corporativo", "casa", "calle", "avenida",
                              "para", "como", "pasa", "recoger"}


def lugar_dicho_hoy(historial: list[dict], nombre_lugar: str) -> bool:
    """True si en la plática de HOY (cliente o dueña) se menciona ese lugar, aunque venga mal escrito ("courum",
    "gimnasiocumbre", "edificio Nav"). Ante la duda dice que sí: es preferible creerle a la IA que cambiar un lugar
    que el cliente sí pidió hoy."""
    from difflib import SequenceMatcher

    texto = perfil_cliente.clave(" ".join(str(h.get("texto") or "") for h in historial))
    if not texto:
        return False
    palabras = set(texto.split())
    parecidas = lambda a, b: a == b or (min(len(a), len(b)) >= 4 and SequenceMatcher(None, a, b).ratio() >= 0.8)  # noqa: E731
    for clave in pedidos.claves_del_lugar(nombre_lugar) | agenda.claves_cortas(nombre_lugar):
        if f" {clave} " in f" {texto} ":
            return True
        junta = clave.replace(" ", "")
        if any(parecidas(junta, w) for w in palabras):
            return True
        if any(parecidas(c, w) for c in clave.split() if len(c) >= 4 and c not in _PALABRAS_DE_LUGAR_SIN_PESO for w in palabras):
            return True
    return False


# El pago se arregla al entregar; sin hora es "lo antes posible"; el nombre ya se ve en el chat
_SIN_IMPORTANCIA = ("pago", "hora", "nombre")
_TEMAS = {"sopa": ("sopa", "consom"), "arroz": ("arroz", "espagueti"), "lugar": ("lugar",)}
# "no dijo agua", "no eligió el agua del día", "no dijo sabor": el agua va de cajón y no se avisa. Lo que SÍ pidió del
# agua se conserva ("pidió agua de horchata y no está en el menú de hoy").
_DE_AGUA = re.compile(r"\b(aguas?|sabor)\b", re.IGNORECASE)
_DE_OTRA_COSA = re.compile(r"sopa|consom|arroz|espag|frijol|guisad|lugar", re.IGNORECASE)


def es_falta_de_agua(faltante: Optional[str]) -> bool:
    """¿El faltante solo dice que no se supo el agua? ("no dijo sopa ni agua" no: ahí falta también la sopa)."""
    f = (faltante or "").strip().lower()
    return bool(_DE_AGUA.search(f)) and not f.startswith("pidi") and "sin agua" not in f and not _DE_OTRA_COSA.search(f)


_DICE_SOPA = re.compile(r"sopa|consom|caldo|crema|lentej|fideo|pasta", re.IGNORECASE)
_DICE_GUARNICION = re.compile(r"arroz|espag|frijol|guarnici", re.IGNORECASE)


def carta_sin_acompanar(pedido, catalogo: dict) -> list[str]:
    """Platillos de la carta que quedaron sin decir NADA de su sopa ni de su guarnición (ni "Lleva: …", ni "Sin sopa",
    ni "Solo el platillo"). Toda la carta incluye sopa o consomé y arroz o espagueti, y lo único que ve empaque es esa
    nota: sin ella el platillo se va solo. El 24/11 pasó tres veces con clientes que sí lo habían dicho (Jimena, Paola
    Prado, Isabel). Regresa los avisos para Hoy; el pedido se anota igual."""
    por_id = {p["id"]: p for p in catalogo.get("platillos", [])}
    # Las sopas y guarniciones de hoy, por el principio de cada palabra de su nombre ("Sopa de estrellita" → sopa, estre)
    sopas_de_hoy = {palabra[:5]
                    for pq in catalogo.get("paquetes", []) for t in pq.get("tiempos", []) if t.get("categoria") in ("SOPA", "ARROZ")
                    for o in t.get("opciones") or [] for palabra in perfil_cliente.clave(o.get("nombre")).split() if len(palabra) >= 4}
    avisos = []
    for item in pedido.platillos:
        platillo = por_id.get(item.platillo_id) or {}
        if (platillo.get("categoria") or "").upper() != "CARTA" or not pedidos.va_a_cocina(platillo.get("categoria"), platillo.get("nombre")):
            continue
        nota = item.notas or ""
        dice_algo = (_DICE_SOPA.search(nota) or _DICE_GUARNICION.search(nota) or "solo el platillo" in nota.lower()
                     or any(raiz and raiz in perfil_cliente.clave(nota) for raiz in sopas_de_hoy))
        if not dice_algo:
            avisos.append(f"no quedó anotado qué sopa y qué arroz o espagueti lleva {platillo.get('nombre')}")
    return avisos


def _notas_de_revision(avisos: list[str], faltantes_ia: list[str]) -> Optional[str]:
    """Junta los avisos del sistema y de la IA sin repetirlos: "no dijo sopa (se puso Consomé) ×2"."""
    conteo: dict[str, int] = {}
    for a in avisos:
        conteo[a] = conteo.get(a, 0) + 1
    temas_ya = {t for a in conteo for t, palabras in _TEMAS.items() if any(p in a.lower() for p in palabras)}
    for f in faltantes_ia:
        f = (f or "").strip()
        bajo = f.lower()
        if not f or any(p in bajo for p in _SIN_IMPORTANCIA) or es_falta_de_agua(f):
            continue
        # El sistema ya lo apuntó (con lo que se puso). Lo que el cliente SÍ pidió y no hay ("pidió sopa de verdura y no
        # está en el menú de hoy") se conserva: dice qué preguntarle.
        if any(t in temas_ya and any(p in bajo for p in palabras) for t, palabras in _TEMAS.items()) and not bajo.startswith("pidi"):
            continue
        conteo.setdefault(f, 1)
    if not conteo:
        return None
    return "⚠ Revisar: " + "; ".join(f"{a} ×{n}" if n > 1 else a for a, n in conteo.items())


def cancelar_repetido(restaurante_id: str, telefono: str, descartado: Optional[dict]) -> None:
    """Al juntar dos pláticas de la misma persona, el pedido repetido (el más nuevo) se cancela si no se ha pedido a cocina."""
    if not descartado or not descartado.get("pedido_id"):
        return
    if pedidos.se_puede_cambiar(descartado["pedido_id"]):
        pedidos.cancelar(restaurante_id, descartado["pedido_id"])
        logger.info("Cuaderno %s: pedido #%s cancelado por repetido", telefono, descartado.get("folio"))
    else:
        logger.warning("Cuaderno %s: pedido #%s parece repetido pero ya se pidió a cocina; revisar", telefono, descartado.get("folio"))


# El cliente cambió o canceló cuando el pedido ya no se puede rehacer (ya se pidió a cocina, o ya salió). El de cambio
# es un prefijo: le sigue QUÉ cambió ("…: quita 1 Chile relleno / agrega 1 Pechuga en crema con arroz") o, si no se pudo
# saber, "revisa su chat".
CAMBIO_TARDE = "cambió después de pedirlo a cocina"
CANCELACION_TARDE = "pidió cancelar cuando ya se había pedido a cocina: revisa su chat"
# Así empiezan esos avisos (también con la redacción anterior): el más nuevo sustituye al que hubiera
AVISOS_DE_CAMBIO = (CAMBIO_TARDE, "pidió un cambio cuando", "pidió cancelar cuando")
# Cambió algo teniendo varios pedidos hoy en el mismo chat: no se rehace solo (empieza como los avisos de arriba)
CAMBIO_CON_VARIOS = "pidió un cambio cuando ya tenía varios pedidos hoy: revisa su chat"
# Comidas iguales que se anotaron juntas ("2 ×") y son de personas distintas, cuando el pedido ya no se puede rehacer.
# Lo arma `pedidos.notas_por_corregir` ("va separado: 1 Para Jorge. · 1 Para FBR.")
VA_SEPARADO = pedidos.VA_SEPARADO


def notas_con_aviso(notas: Optional[str], aviso: str, reemplaza: tuple[str, ...] = ()) -> str:
    """Las notas del pedido con `aviso` dentro de su línea "⚠ Revisar: …" (sin repetirlo). `reemplaza`: los avisos de esa
    línea que empiezan así se quitan, para que el aviso nuevo sustituya al anterior en vez de irse juntando."""
    lineas = (notas or "").split("\n")
    if not reemplaza and any(aviso in l for l in lineas):
        return notas or ""
    for n, linea in enumerate(lineas):
        if linea.startswith("⚠ Revisar:"):
            if not reemplaza:
                lineas[n] = f"{linea}; {aviso}"
            else:
                avisos = [a.strip() for a in linea.removeprefix("⚠ Revisar:").split(";") if a.strip()]
                quedan = [a for a in avisos if a != aviso and not a.startswith(reemplaza)]
                lineas[n] = "⚠ Revisar: " + "; ".join([*quedan, aviso])  # Si ya estaba igual, la línea no cambia
            return "\n".join(lineas)
    return "\n".join([f"⚠ Revisar: {aviso}", *(l for l in lineas if l.strip())])


def _que_cambio(actual: Optional[dict], cotizacion: dict, catalogo: dict) -> str:
    """Qué se quita y qué se agrega entre el pedido guardado y lo que ahora se leyó ("quita 1 … / agrega 1 …"). "" si no
    se pudo saber (el aviso dirá "revisa su chat")."""
    guardadas = (actual or {}).get("lineas")
    if guardadas is None:
        return ""
    try:
        return pedidos.diferencia(guardadas, pedidos.lineas_de_cotizacion(cotizacion, catalogo))
    except Exception as e:  # noqa: BLE001 - el detalle es una ayuda: sin él queda el aviso de siempre
        logger.warning("Cuaderno: no se pudo sacar qué cambió del pedido: %s", e)
        return ""


def _avisar_que_llego_tarde(telefono: str, anotado: dict, aviso: str) -> None:
    """El cliente pidió cambiar o cancelar un pedido que ya se pidió a cocina (o ya salió): no se toca, pero queda el
    aviso en el pedido para que la dueña lo vea en Hoy. Sustituye al aviso de cambio o cancelación que ya tuviera."""
    try:
        actual = pedidos.guardado(anotado["pedido_id"])
        if actual is None:
            return
        nuevas = notas_con_aviso(actual.get("notas"), aviso, AVISOS_DE_CAMBIO)
        if nuevas != (actual.get("notas") or ""):
            pedidos.actualizar_entrega(anotado["pedido_id"], {"notas": nuevas})
            logger.info("Cuaderno %s: aviso en el pedido #%s (%s)", telefono, anotado.get("folio"), aviso)
    except Exception as e:  # noqa: BLE001 - el aviso no debe tumbar la lectura
        logger.warning("Cuaderno %s: no se pudo dejar el aviso en el pedido #%s: %s", telefono, anotado.get("folio"), e)


def notas_sin_aviso(notas: Optional[str], empiezan: tuple[str, ...]) -> Optional[str]:
    """Las notas del pedido sin los avisos de su línea "⚠ Revisar: …" que empiezan así (si la línea queda vacía, se va)."""
    lineas = []
    for linea in (notas or "").split("\n"):
        if linea.startswith("⚠ Revisar:"):
            quedan = [a.strip() for a in linea.removeprefix("⚠ Revisar:").split(";") if a.strip() and not a.strip().startswith(empiezan)]
            linea = "⚠ Revisar: " + "; ".join(quedan) if quedan else ""
        if linea.strip():
            lineas.append(linea)
    return "\n".join(lineas) or None


def _quitar_aviso_de_cambio(telefono: str, anotado: dict) -> None:
    """Quita del pedido el aviso "cambió después de pedirlo a cocina": lo que pidió resultó ser OTRO pedido aparte."""
    try:
        actual = pedidos.guardado(anotado["pedido_id"])
        if actual is None or CAMBIO_TARDE not in (actual.get("notas") or ""):
            return
        pedidos.actualizar_entrega(anotado["pedido_id"], {"notas": notas_sin_aviso(actual.get("notas"), (CAMBIO_TARDE,))})
        logger.info("Cuaderno %s: se quitó del pedido #%s el aviso de cambio (era otro pedido aparte)", telefono, anotado.get("folio"))
    except Exception as e:  # noqa: BLE001 - quitar el aviso no debe tumbar la lectura
        logger.warning("Cuaderno %s: no se pudo quitar el aviso del pedido #%s: %s", telefono, anotado.get("folio"), e)


def _aparte_ya_anotado(nuevas: Counter, del_chat: list[dict], historial: list[dict], anotado: dict,
                       a_las: Optional[str], zona: str) -> bool:
    """¿El pedido "aparte" que leyó la IA YA está anotado hoy en este chat?

    Solo puede estarlo si TODO lo que lleva ya está en los pedidos de hoy del chat (`del_chat`, con su "cuenta"). Entonces
    es el mismo cuando:
    1. la IA dice con qué mensaje se pidió y ese mensaje no es posterior al de los pedidos que ya lo llevan (no hay un
       mensaje nuevo pidiéndolo), o
    2. el cliente no ha escrito nada nuevo (que no sea "ok", "gracias") desde que se anotó su último pedido.
    Si después pide OTRA igual con un mensaje nuevo ("mándeme otra igual"), ninguna de las dos se cumple y sí se anota.
    """
    if not nuevas or (nuevas - sum((p["cuenta"] for p in del_chat), Counter())):
        return False  # Trae algo que no está en ningún pedido de hoy: es nuevo
    del_cliente = [h for h in historial if h.get("rol") == "cliente" and h.get("ts")]
    if a_las:
        hhmm = a_las.strip().zfill(5)
        pidio = next((h for h in reversed(del_cliente) if _hhmm(h["ts"], zona) == hhmm), None)
        cuando = pedidos._epoch(pidio["ts"]) if pidio else None
        # Los pedidos de hoy que llevan algo de lo mismo: si el mensaje no es posterior al más nuevo de ellos, ya estaba
        de_los_mismos = [pedidos._epoch(p.get("created_at")) or 0 for p in del_chat if p["cuenta"] & nuevas]
        if cuando is not None and de_los_mismos and cuando <= max(de_los_mismos) + 59:
            return True
    hasta = pedidos._epoch(anotado.get("leido_hasta"))
    if hasta is None:
        return False
    return not any((pedidos._epoch(h["ts"]) or 0) > hasta and not es_cortesia(h.get("texto")) for h in del_cliente)


def _marcar_sin_anotar(rid: str, telefono: str, hoy: str, motivo: str, anotado: Optional[dict], simular: bool) -> None:
    """El cliente pidió algo y NO se pudo anotar (no está en el menú, no se entendió, falló la base): queda marcado en
    su plática para que Hoy le avise a la dueña ("revisa este chat"). Antes solo quedaba en el registro. Si ya tiene un
    pedido anotado no se marca (ese pedido sigue en el panel). Se borra solo cuando por fin se anota su pedido."""
    if simular or anotado:
        return
    try:
        conversaciones.guardar_borrador(rid, telefono, {"sin_anotar": (motivo or "no se entendió qué pidió")[:200], "fecha": hoy})
    except Exception as e:  # noqa: BLE001 - el aviso no debe tumbar la lectura
        logger.warning("Cuaderno %s: no se pudo dejar el aviso de pedido sin anotar: %s", telefono, e)


def _cambios_de_entrega(actual: dict, sede: dict, sin_lugar: bool, hora_ts: Optional[str], nombre: Optional[str],
                        telefono: str, notas: Optional[str], notas_si_ya_hay_lugar: Optional[str]) -> dict:
    """Qué corregir de un pedido que se cocina igual. Nunca borra lo que ya estaba bien (ni lo que puso la dueña)."""
    cambios: dict = {}
    if sin_lugar:
        # La IA no supo el lugar: se queda el que tenga. Si la dueña ya le puso uno, ya no se avisa "sin lugar"
        if not pedidos.es_lugar_por_confirmar(actual.get("sede_id")):
            notas = notas_si_ya_hay_lugar
    elif str(actual.get("sede_id")) != str(sede["id"]):
        cambios["sede_id"] = sede["id"]
    if hora_ts and pedidos._epoch(hora_ts) != actual.get("hora_epoch"):
        cambios["hora_entrega_programada"] = hora_ts
    if nombre and nombre != actual.get("cliente_nombre"):
        cambios["cliente_nombre"] = nombre
    if telefono and not actual.get("cliente_telefono"):
        cambios["cliente_telefono"] = telefono
    if (notas or None) != (actual.get("notas") or None):
        cambios["notas"] = notas
    return cambios


def _es_reciente(marca: Optional[str], zona: str, hoy: str, dias: int = 1) -> bool:
    """True si `marca` cae dentro de los últimos `dias` (hoy cuenta como el primero)."""
    if not marca:
        return False
    try:
        fecha = datetime.fromisoformat(str(marca).replace("Z", "+00:00")).astimezone(ZoneInfo(zona)).date()
        return 0 <= (datetime.fromisoformat(hoy).date() - fecha).days < dias
    except ValueError:
        return False


# --- Ahorro de la IA ---
DIAS_FICHA_VIGENTE = 7         # La ficha de costumbre se rehace una vez por semana (cuesta una lectura larga)
ANTERIORES_CON_FICHA = 40      # Con ficha, de sus días anteriores solo van los últimos mensajes
class _Lecturas:
    """(negocio, teléfono, día) -> cuántos mensajes de hoy ya se leyeron. Se guarda en `datos/lecturas.json`: al
    reiniciar el backend o reconectar el WhatsApp ya no se vuelve a gastar IA en los chats que no cambiaron."""

    def __init__(self):
        self._candado = threading.Lock()
        self._datos: Optional[dict] = None

    @staticmethod
    def _llave(clave: tuple) -> str:
        return f"{clave[0]}|{clave[1]}"

    def _cargar(self, dia: str) -> dict:
        if self._datos is None:
            try:
                self._datos = json.loads(Path(settings.LECTURAS_ARCHIVO).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._datos = {}
        if self._datos.get("dia") != dia:
            self._datos = {"dia": dia, "vistos": {}}
        return self._datos

    def _guardar(self) -> None:
        archivo = Path(settings.LECTURAS_ARCHIVO)
        try:
            archivo.parent.mkdir(parents=True, exist_ok=True)
            temporal = archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps(self._datos), encoding="utf-8")
            temporal.replace(archivo)
        except OSError as e:
            logger.warning("No se pudo guardar qué chats ya se leyeron: %s", e)

    def get(self, clave: tuple) -> Optional[int]:
        with self._candado:
            return self._cargar(clave[2])["vistos"].get(self._llave(clave))

    def __setitem__(self, clave: tuple, n: int) -> None:
        with self._candado:
            vistos = self._cargar(clave[2])["vistos"]
            if vistos.get(self._llave(clave)) != n:
                vistos[self._llave(clave)] = n
                self._guardar()

    def pop(self, clave: tuple, *_):
        with self._candado:
            valor = self._cargar(clave[2])["vistos"].pop(self._llave(clave), None)
            self._guardar()
            return valor

    def clear(self) -> None:
        with self._candado:
            if self._datos is not None:
                self._datos["vistos"] = {}
            else:
                self._datos = {"dia": None, "vistos": {}}
            self._guardar()


_lecturas_vistas = _Lecturas()


def olvidar_lecturas() -> None:
    """Releer a la fuerza (botón "Releer chats de hoy" o después de cargar el menú): se vuelven a leer todos los chats."""
    _lecturas_vistas.clear()


def _sin_acentos(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


_CORTESIA = re.compile(
    r"(?:(?:muchas |mil )?gracias(?: a usted| igualmente)?|ok(?:ay|i)?|va|vale|sale|voy|ya voy|bajo|ya bajo|salgo|ya salgo"
    r"|ahorita (?:voy|bajo|salgo)|enseguida (?:voy|bajo|salgo)|listo|perfecto|excelente|de nada|a usted|igualmente"
    r"|buen provecho|con gusto|si gusta salir(?: por su pedido)?|ya va(?:n)?(?: en camino| la senora| el repartidor)?"
    r"|a \d+ minutos(?: de llegar)?(?: con su pedido)?|esta(?:n)? por llegar(?: con su pedido)?|ya llego|ya llegaron"
    r"|ya recibio su pedido|recibido|si gracias|buenas tardes|buen dia|buenos dias|hola|que tenga buen dia"
    r"|quedo (?:pendiente|atenta|atento)|tere|nat|senora|seno|joven)"
)
_CORTESIA_FRASE = re.compile(rf"{_CORTESIA.pattern}(?: {_CORTESIA.pattern})*")


def es_cortesia(texto: Optional[str]) -> bool:
    """"Gracias", "voy", "si gusta salir por su pedido", "👍"…: no cambian el pedido, no hace falta leer el chat."""
    limpio = " ".join(re.sub(r"[^a-z0-9 ]", " ", _sin_acentos((texto or "").lower())).split())
    return not limpio or bool(_CORTESIA_FRASE.fullmatch(limpio))


_HABLA_DE_COMIDA = re.compile(
    r"comida|men[uú]|guisado|pedido|pedir|pechuga|sopa|consom|arroz|espagueti|chilaquil|enchilad|taco"
    r"|carne|bistec|milanesa|ensalada|alambre|chuleta|corrida|para hoy|comer", re.IGNORECASE)


_PARECE_PEDIDO = re.compile(
    _HABLA_DE_COMIDA.pattern + r"|pollo|costilla|filete|pescado|chile|tortita|gordita|mole|flauta|quesadilla|torta|huevo"
    r"|frijol|albondiga|chicharron|bisteck?|res\b|cerdo|me (?:manda|mandas|mandan|apunta|apuntas|regala|regalas|da|das)"
    r"|quiero|quisiera|encargo|encargar|\b(?:un|una|uno|dos|tres|cuatro|cinco|seis|\d{1,2}) (?:de|con|comidas?|ordene?s?)\b",
    re.IGNORECASE)


def parece_pedido(texto: Optional[str]) -> bool:
    """True si el mensaje ya trae comida ("2 de costilla con arroz", "me manda una corrida"). Solo decide cuánto se
    espera antes de leer el chat (ver CUADERNO_ESPERA_PEDIDO_SEGUNDOS): equivocarse no cambia lo que se anota."""
    if not texto or es_cortesia(texto):
        return False
    return bool(_PARECE_PEDIDO.search(_sin_acentos(texto)))


def _asegurar_costumbre(rid: str, telefono: str, cliente: dict, anteriores: list[dict], negocio: str, sedes: list[dict],
                        zona: str, hoy: str, simular: bool = False) -> dict:
    """Ficha de costumbre del cliente: se deduce de sus días anteriores UNA vez al día y se guarda en `clientes`.

    Lo que corrigió la dueña (costumbre_duena) siempre queda encima. Sin la migración 11 no hace nada.
    """
    guardada = cliente.get("_ficha") or {}
    if not _hay_columnas_ficha or not anteriores or _es_reciente(guardada.get("al"), zona, hoy, DIAS_FICHA_VIGENTE):
        return cliente
    nueva = ai_service.resumir_costumbre(negocio, sedes, anteriores)
    if nueva is None:
        return cliente
    datos = nueva.model_dump()
    if datos.get("lugar_sede_id") not in {s["id"] for s in sedes}:
        datos["lugar_sede_id"] = None
    if not pedidos.hora_a_timestamp(datos.get("hora"), zona):
        datos["hora"] = None
    if not simular:
        try:
            supabase.table("clientes").upsert(
                {"restaurante_id": rid, "telefono": telefono, "costumbre": datos,
                 "costumbre_al": datetime.now(ZoneInfo(zona)).isoformat()},
                on_conflict="restaurante_id,telefono",
            ).execute()
            logger.info("Cuaderno %s: ficha de costumbre al día (%s)", telefono, "; ".join(datos.get("evidencia") or []) or "sin datos claros")
        except Exception as e:  # noqa: BLE001
            logger.warning("Cuaderno %s: no se pudo guardar la ficha de costumbre: %s", telefono, e)
    ficha = ficha_final(datos, guardada.get("duena"))
    return {**cliente, "costumbre": ficha} if ficha else {k: v for k, v in cliente.items() if k != "costumbre"}


# Dudas de la IA que no son de la comida: no hace falta releerlas con el modelo cuidadoso
_DUDA_MENOR = re.compile(r"lugar|hora|nombre|pago|voz|foto|sticker|audio|imagen"
                         r"|^no (dijo|especific\w*|indic\w*|mencion\w*|eligi\w*|pidi\w*) (si )?(quiere |lleva |desea |va con )?"
                         r"(la |el |su )?(sopa|consom|arroz|espag|frijol|guarnici)", re.IGNORECASE)


def dudas_de_comida(faltantes: Optional[list[str]]) -> list[str]:
    return [f for f in faltantes or [] if f and f.strip() and not _DUDA_MENOR.search(f.strip()) and not es_falta_de_agua(f)]


def _modelos_rapidos() -> Optional[list[str]]:
    """Claude Haiku (si hay llave) y Gemini flash-lite de respaldo; None si no hay lectura rápida configurada."""
    return settings.lista_modelos_rapidos or None


def anotar_desde_chat(cuenta: CuentaWhatsApp, telefono: str, nombre_perfil: Optional[str] = None,
                      simular: bool = False, cuidadoso: bool = False) -> dict:
    """Lee la plática de hoy y deja anotado el pedido vigente (lo crea, lo corrige o lo cancela).

    Para que el pedido se vea pronto y cueste poco, primero lee el modelo RÁPIDO (GEMINI_MODELO_RAPIDO, ~1.5 s). El
    modelo cuidadoso (más lento) vuelve a leer solo lo delicado: cancelar o cambiar la comida de un pedido ya anotado,
    un segundo pedido en el mismo chat, dudas sobre la comida o un chat que habla de comida en el que no vio pedido.
    `cuidadoso=True` lee directo con el cuidadoso. `simular=True` no escribe nada en la base: solo dice qué haría.
    """
    rid = cuenta.restaurante_id
    restaurante = pedidos.datos_restaurante(rid)
    zona = restaurante.get("zona_horaria") or "America/Mexico_City"
    ahora = pedidos.ahora_local(zona)
    hoy = ahora.date().isoformat()

    conv = conversaciones.cargar(rid, telefono)
    historial = conversaciones.de_hoy(conv.historial, zona)
    if not any(h.get("rol") == "cliente" for h in historial):
        return {"accion": "nada", "motivo": "el cliente no ha escrito hoy"}
    anotado = _anotado_de_hoy(conv.borrador, hoy)

    # Ahorro: no se llama a la IA si desde la última lectura solo hubo cortesías ("gracias", "voy", "si gusta salir…")
    clave_lectura = (rid, telefono, hoy)
    if not cuidadoso:  # La lectura cuidadosa es la misma plática que acaba de leer el rápido
        vistos = _lecturas_vistas.get(clave_lectura)
        nuevos = historial[vistos:] if vistos is not None and vistos <= len(historial) else historial
        if vistos is not None and not nuevos:
            return {"accion": "sin_cambios", "motivo": "sin mensajes nuevos"}
        if all(es_cortesia(h.get("texto")) for h in nuevos):
            if not simular:
                _lecturas_vistas[clave_lectura] = len(historial)
            return {"accion": "sin_cambios" if anotado else "nada", "motivo": "solo mensajes de cortesía"}

    catalogo = pedidos.catalogo_del_dia(rid)
    sin_menu = not catalogo.get("paquetes")
    if sin_menu and _avisado_sin_menu.get(rid) != hoy:
        _avisado_sin_menu[rid] = hoy
        logger.warning("Cuaderno: HOY NO ESTÁ CARGADO EL MENÚ DEL DÍA: solo se puede anotar la carta; las comidas corridas "
                       "no se anotan hasta cargarlo (Menú del día) y releer los chats de hoy")
    perfil = perfil_cliente.cargar(rid, telefono, zona)
    cliente = _info_cliente(rid, telefono, nombre_perfil, perfil)
    habla_de_comida = any(_HABLA_DE_COMIDA.search(h.get("texto") or "") for h in historial if h.get("rol") == "cliente")
    # Ahorro: proveedores, familiares y trámites no se leen, salvo que hoy hablen de comida
    if (cliente.get("costumbre") or {}).get("es_cliente") is False and not anotado and not habla_de_comida:
        if not simular:
            _lecturas_vistas[clave_lectura] = len(historial)
        return {"accion": "nada", "motivo": "no es cliente (según su ficha) y hoy no habla de comida"}
    # Toda la plática: lo de días anteriores sirve para saber quién es y a dónde se le lleva
    inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    try:
        previos = _antecedentes(cuenta, telefono, inicio, hoy)
    except Exception as e:  # noqa: BLE001
        logger.warning("Cuaderno %s: sin historial anterior (%s)", telefono, e)
        previos = {"platica": [], "nombre_whatsapp_anterior": None}
    nombre_contacto = _nombre_en_contactos(cuenta, telefono)
    cliente = {**(cliente or {}), "nombre_en_contactos": nombre_contacto,
               "nombre_whatsapp": (cliente or {}).get("nombre_whatsapp") or previos.get("nombre_whatsapp_anterior")}
    cliente = _asegurar_costumbre(rid, telefono, cliente, previos["platica"], restaurante["nombre"],
                                  catalogo.get("sedes", []), zona, hoy, simular)
    ficha = cliente.get("costumbre") or {}
    para_ia = {k: v for k, v in cliente.items() if not k.startswith("_")}
    # Ahorro: con ficha de costumbre basta lo más reciente de sus días anteriores; sin ficha va todo
    anteriores = previos["platica"][-ANTERIORES_CON_FICHA:] if ficha else previos["platica"]
    rapidos = None if cuidadoso else _modelos_rapidos()
    leido = ai_service.extraer_pedido(restaurante["nombre"], ahora, catalogo, para_ia, historial, anotado, anteriores,
                                      modelos=rapidos)

    def con_cuidado(motivo: str) -> dict:
        logger.info("Cuaderno %s: se vuelve a leer con el modelo cuidadoso (%s)", telefono, motivo)
        return anotar_desde_chat(cuenta, telefono, nombre_perfil, simular, cuidadoso=True)

    if leido is None:
        if rapidos:
            return con_cuidado("el rápido no respondió")
        return {"accion": "error", "motivo": "la IA no respondió"}
    if not simular:
        _lecturas_vistas[clave_lectura] = len(historial)
    sin_pedido = not leido.hay_pedido or not leido.pedido
    if rapidos:
        if leido.cancelado and anotado:
            return con_cuidado("cancelar el pedido")
        if not leido.cancelado and sin_pedido and (anotado or habla_de_comida):
            return con_cuidado("habla de comida y no vio pedido")
        if leido.pedido_adicional:
            return con_cuidado("otro pedido en el mismo chat")
        if not sin_pedido and dudas_de_comida(leido.faltantes):
            return con_cuidado("dudas: " + "; ".join(dudas_de_comida(leido.faltantes)))

    if leido.cancelado:
        if anotado and not simular and pedidos.se_puede_cambiar(anotado["pedido_id"]):
            pedidos.cancelar(rid, anotado["pedido_id"])
            conversaciones.guardar_borrador(rid, telefono, None)
            logger.info("Cuaderno %s: pedido #%s cancelado", telefono, anotado.get("folio"))
        elif anotado and not simular:
            _avisar_que_llego_tarde(telefono, anotado, CANCELACION_TARDE)
            return {"accion": "no_se_cambia", "folio": anotado.get("folio"), "motivo": "pidió cancelar y ya se había pedido a cocina; revisa el chat"}
        return {"accion": "cancelado", "folio": anotado.get("folio") if anotado else None}
    if sin_pedido:
        return {"accion": "nada", "motivo": "no hay pedido en la plática"}

    pedido = leido.pedido
    # "Pechuga" a secas con pechuga en el menú del día: es la del día. Si aun así se anotó la de la carta, lo vuelve a
    # leer el modelo cuidadoso y, si insiste, queda el aviso para preguntarle al cliente.
    a_medias = carta_a_medias(pedido, catalogo, historial, (ficha or {}).get("indicaciones"))
    if a_medias and rapidos:
        return con_cuidado(a_medias[0])
    # "Alambre de pollo o de res": que quede escrito cuál pidió (antes de armar: cambia la nota del platillo)
    sin_opcion = elegir_opcion_de_la_carta(pedido, catalogo, historial)
    items, paquetes, avisos, costumbre = _armar_para_cuaderno(pedido, catalogo, perfil, ficha, nombrado_hoy(historial))
    # Un platillo de la carta que quedó sin decir su sopa ni su guarnición: se anota, pero queda el aviso para Hoy
    avisos += a_medias + sin_opcion + carta_sin_acompanar(pedido, catalogo)
    costumbre = list(getattr(leido, "de_costumbre", None) or []) + costumbre
    if not items and not paquetes:
        if sin_menu:
            _marcar_sin_anotar(rid, telefono, hoy, "falta cargar el menú del día", anotado, simular)
            return {"accion": "nada", "motivo": "no está cargado el menú del día (no hay comida corrida para anotar)"}
        if rapidos:
            return con_cuidado("no entendió qué pidió")
        motivo = "; ".join(dict.fromkeys([*avisos, *(f.strip() for f in (leido.faltantes or []) if f and f.strip())]))             or "no se entendió qué pidió"
        _marcar_sin_anotar(rid, telefono, hoy, motivo, anotado, simular)
        return {"accion": "nada", "motivo": motivo}

    sedes = catalogo.get("sedes", [])
    actual = pedidos.guardado(anotado["pedido_id"]) if anotado else None
    # El lugar que da la IA solo manda si se DIJO HOY en la plática. Si lo sacó de días anteriores, va después de lo que
    # se sabe del cliente (lo que le asignó la dueña, su lugar de siempre, su contacto): así un lugar asignado en el
    # panel no se regresa solo al de antes en la siguiente lectura.
    lugar_de_la_ia = None
    de_la_lista = next((s for s in sedes if s["id"] == pedido.sede_id), None)
    if de_la_lista and not lugar_dicho_hoy(historial, de_la_lista["nombre"]):
        lugar_de_la_ia = de_la_lista["id"]
        pedido.sede_id, pedido.lugar_entrega = None, None
    sede = pedidos.lugar_de_entrega(sedes, pedido.sede_id, pedido.lugar_entrega)
    if not sede and not (pedido.lugar_entrega or "").strip():
        # No dijo a dónde. En orden: el lugar que puso la dueña en la ficha; el de otro pedido de hoy del mismo chat
        # (varios pedidos en un chat van al mismo lugar aunque sean para distintas personas); el de su último pedido (o
        # el que le asignó la dueña en Hoy); el que trae su nombre en la agenda ("Kevin ACME"); el de la ficha deducida;
        # y al final el de sus pedidos anteriores.
        por_nombre = {s["id"]: s["nombre"] for s in sedes}
        del_chat = None
        try:
            del_chat = pedidos.sede_de_hoy_del_chat(
                rid, telefono, hoy, excepto=None if leido.pedido_adicional or not anotado else anotado["pedido_id"])
        except Exception as e:  # noqa: BLE001
            logger.warning("Cuaderno %s: no se pudo ver el lugar de sus otros pedidos de hoy: %s", telefono, e)
        en_agenda = agenda.sede_en_nombre(nombre_contacto, sedes)
        candidatos = [
            (ficha.get("lugar_sede_id") if "lugar_sede_id" in ficha.get("corregido_por_la_duena", []) else None, ""),
            (del_chat, " (como su otro pedido de hoy)"),
            (((cliente or {}).get("lugar_de_siempre") or {}).get("id"), ""),
            (en_agenda["id"] if en_agenda else None, " (por su contacto)"),
            (lugar_de_la_ia, ""),
            (ficha.get("lugar_sede_id"), ""),
            (perfil.lugar.id if perfil.lugar else None, ""),
        ]
        sede_id, de_donde = next(((c, d) for c, d in candidatos if c and c in por_nombre), (None, ""))
        if sede_id:
            sede = {"id": sede_id, "nombre": por_nombre[sede_id]}
            costumbre.append(f"lugar {por_nombre[sede_id]}{de_donde}")
    if not sede and (pedido.lugar_entrega or "").strip() and not simular:
        # Dijo un lugar concreto que no está en la lista: se da de alta solo (la dueña solo le pone la hora)
        nuevo = pedidos.asegurar_lugar(rid, pedido.lugar_entrega)
        if nuevo:
            sede = nuevo
            if nuevo.get("nuevo"):
                avisos.append(f"lugar nuevo dado de alta: {nuevo['nombre']} (ponle su hora en Lugares)")
    sin_lugar = not sede
    notas_si_ya_hay_lugar = _juntar_notas(
        _notas_de_revision(avisos, [f for f in (leido.faltantes or []) if "lugar" not in f.lower()]), costumbre)
    if sin_lugar:
        avisos.insert(0, f"lugar por confirmar: {pedido.lugar_entrega.strip()}" if (pedido.lugar_entrega or "").strip()
                      else "no dijo el lugar")
        sede = ({"id": None, "nombre": pedidos.LUGAR_POR_CONFIRMAR} if simular else pedidos.lugar_por_confirmar(rid))

    hora_de_siempre = ficha.get("hora") if pedidos.hora_a_timestamp(ficha.get("hora"), zona) else perfil.hora_frecuente
    if not pedido.hora_entrega and hora_de_siempre:
        # No dijo hora: la que acostumbra (ficha o sus pedidos anteriores); sin costumbre se usa la hora de su lugar
        pedido.hora_entrega = hora_de_siempre
        costumbre.append(f"hora {hora_de_siempre}")
    notas = _juntar_notas(_notas_de_revision(avisos, leido.faltantes or []), costumbre)
    hora_ts = pedidos.hora_a_timestamp(pedido.hora_entrega, zona)
    try:
        cotizacion = pedidos.cotizar(rid, items, paquetes)
    except pedidos.PedidoInvalido as e:
        if rapidos:
            return con_cuidado(f"no se pudo cotizar: {e}")
        logger.warning("Cuaderno %s: no se pudo anotar: %s", telefono, e)
        _marcar_sin_anotar(rid, telefono, hoy, f"no se pudo anotar: {e}", anotado, simular)
        return {"accion": "error", "motivo": str(e)}
    resumen = pedidos.resumen_texto(cotizacion, sede["nombre"], pedido.hora_entrega if hora_ts else None, pedido.metodo_pago)
    # Un número (LID) no es un nombre. Sin nombre en la plática: el que corrigió la dueña, el de su agenda sin el lugar
    # ("Kevin ACME" → "Kevin"), el de su perfil de WhatsApp o el del pedido anterior.
    # El nombre que le puso la dueña en Clientes manda, salvo que HOY la plática diga a nombre de quién va ("a nombre de
    # Victoria Padilla"): ese se queda en el pedido y la ficha del cliente conserva el nombre de la dueña.
    nombre_de_la_duena = ficha.get("nombre") if "nombre" in ficha.get("corregido_por_la_duena", []) else None
    texto_de_hoy = f" {perfil_cliente.clave(' '.join(str(h.get('texto') or '') for h in historial))} "
    dicho_hoy = bool(pedido.nombre_cliente) and all(f" {w} " in texto_de_hoy for w in perfil_cliente.clave(pedido.nombre_cliente).split())
    nombre = next((n for n in (pedido.nombre_cliente if dicho_hoy or not nombre_de_la_duena else None, nombre_de_la_duena,
                               pedido.nombre_cliente, (cliente or {}).get("nombre"), agenda.nombre_sin_lugar(nombre_contacto, sedes),
                               nombre_perfil, (anotado or {}).get("nombre"))
                   if n and not n.replace(" ", "").replace("+", "").isdigit()), None)
    # Lo que se cocina se compara contra lo GUARDADO (no contra la redacción de la IA). Si es lo mismo, el pedido se
    # queda con su número y solo se corrigen nombre, lugar, hora y avisos.
    firma = pedidos.firma_de_cotizacion(cotizacion)

    # Un pedido "aparte" que YA está anotado no se anota otra vez. La IA vuelve a decir "es otro pedido" cada vez que
    # relee el chat (ej. cuando el cliente contesta "ok, gracias"), y antes cada relectura creaba otro igual (23/11: el
    # #72 y el #73 de Jorge, por un solo "me manda otra… aparte de la otra comida").
    # Con VARIOS pedidos en el mismo chat, lo que lee la IA se compara contra todos los de hoy, no solo contra el último
    # (el del borrador). Si no, al releer el chat se repite lo que ya está en otro pedido (23/11: Karen tenía costilla
    # #5 y pechuga #48; "le pago esta comida, la otra es a nombre de Edgar" creó el #52 con las dos otra vez).
    nuevas = pedidos.cuenta_de_lineas(pedidos.lineas_de_cotizacion(cotizacion))
    del_chat: list[dict] = []
    if anotado and (leido.pedido_adicional or not actual or actual["firma"] != firma):
        try:
            del_chat = pedidos.anotados_hoy_en_el_chat(rid, telefono, hoy)
        except Exception as e:  # noqa: BLE001 - si no se puede comparar, se sigue como antes
            logger.warning("Cuaderno %s: no se pudieron ver sus otros pedidos de hoy: %s", telefono, e)
    if anotado and leido.pedido_adicional and _aparte_ya_anotado(nuevas, del_chat, historial, anotado,
                                                                 getattr(leido, "pedido_a_las", None), zona):
        if not simular:
            logger.info("Cuaderno %s: el pedido aparte ya estaba anotado, no se repite", telefono)
        return {"accion": "sin_cambios", "folio": anotado.get("folio"), "motivo": "ese pedido aparte ya estaba anotado"}

    reemplaza = None
    if anotado and not leido.pedido_adicional:
        de_otros = sum((p["cuenta"] for p in del_chat if p["pedido_id"] != anotado["pedido_id"]), Counter())
        if de_otros and actual and actual["firma"] != firma:
            if not (nuevas - de_otros):
                # Todo lo que describió ya está en sus OTROS pedidos de hoy: no es un cambio de este
                return {"accion": "sin_cambios", "folio": anotado.get("folio"), "motivo": "lo que dijo ya está en sus otros pedidos de hoy"}
            if not (de_otros - nuevas):
                # La IA describió TODO lo que lleva el chat (este pedido y los otros): se compara solo lo de este
                if (nuevas - de_otros) == next((p["cuenta"] for p in del_chat if p["pedido_id"] == anotado["pedido_id"]), None):
                    return {"accion": "sin_cambios", "folio": anotado.get("folio"), "motivo": "es lo mismo que ya tiene anotado en sus pedidos de hoy"}
                # Cambió algo teniendo varios pedidos: rehacer este con todo junto duplicaría los otros. Queda el aviso
                if not simular:
                    _avisar_que_llego_tarde(telefono, anotado, CAMBIO_CON_VARIOS)
                return {"accion": "no_se_cambia", "folio": anotado.get("folio"), "motivo": CAMBIO_CON_VARIOS}
        # La comida es la misma, pero puede haber cambiado lo que dice CADA comida: qué lleva un platillo de la carta
        # ("Lleva: lentejas y espagueti"), para quién es ("Para Jorge."), cómo la quiere. Eso se corrige en su lugar,
        # sin rehacer el pedido. Antes no se tocaba nunca (24/11: Paola Prado dijo su sopa y su guarnición después de
        # anotado el pedido y la pechuga se quedó sola).
        misma_comida = bool(actual and actual["firma"] == firma)
        notas_de_comidas, separado = [], None
        if misma_comida:
            try:
                notas_de_comidas, separado = pedidos.notas_por_corregir(actual.get("lineas"), pedidos.lineas_de_cotizacion(cotizacion, catalogo))
            except Exception as e:  # noqa: BLE001 - corregir las notas es una mejora: sin ella se sigue como antes
                logger.warning("Cuaderno %s: no se pudieron comparar las notas de sus comidas: %s", telefono, e)
        # "2 menús… para Jorge y FBR, separado" que se había anotado como 2 juntas: son renglones distintos. Si todavía
        # no se pide a cocina el pedido se rehace con un renglón por persona; si ya se pidió, queda el aviso.
        rehacer_separado = bool(separado) and pedidos.se_puede_cambiar(anotado["pedido_id"])
        if misma_comida and not rehacer_separado:
            if separado:
                notas = notas_con_aviso(notas, separado, (VA_SEPARADO,))
                notas_si_ya_hay_lugar = notas_con_aviso(notas_si_ya_hay_lugar, separado, (VA_SEPARADO,))
            cambios = _cambios_de_entrega(actual, sede, sin_lugar, hora_ts, nombre, telefono, notas, notas_si_ya_hay_lugar)
            if simular:
                return {"accion": "corregiria_datos" if cambios or notas_de_comidas else "sin_cambios", "cambios": cambios,
                        "notas_de_comidas": [c.get("notas") for c in notas_de_comidas], "folio": anotado.get("folio")}
            if notas_de_comidas:
                pedidos.corregir_notas(notas_de_comidas)
                logger.info("Cuaderno %s: pedido #%s, notas de sus comidas corregidas (%s)", telefono, anotado.get("folio"),
                            " | ".join(str(c.get("notas")) for c in notas_de_comidas))
            if cambios:
                pedidos.actualizar_entrega(anotado["pedido_id"], cambios)
                conversaciones.guardar_borrador(rid, telefono, {**anotado, "notas": cambios.get("notas", anotado.get("notas")),
                                                                 "nombre": cambios.get("cliente_nombre", anotado.get("nombre"))})
                logger.info("Cuaderno %s: pedido #%s actualizado (%s)", telefono, anotado.get("folio"), ", ".join(cambios))
                if "sede_id" in cambios:
                    _mismo_lugar_en_el_chat(rid, telefono, hoy, sede, sin_lugar)
            if cambios or notas_de_comidas:
                return {"accion": "actualizado", "folio": anotado.get("folio"), "cambios": cambios,
                        "notas_de_comidas": [c.get("notas") for c in notas_de_comidas]}
            return {"accion": "sin_cambios", "folio": anotado.get("folio")}
        if rapidos:
            # Cambiar la comida cancela el pedido y crea otro: antes lo confirma el modelo cuidadoso
            return con_cuidado(f"cambia la comida del pedido #{anotado.get('folio')}")
        if pedidos.se_puede_cambiar(anotado["pedido_id"]):
            reemplaza = anotado
            if sin_lugar and actual and not pedidos.es_lugar_por_confirmar(actual["sede_id"]):
                sede = {"id": actual["sede_id"], "nombre": ""}  # La dueña ya le puso lugar: se respeta
                sin_lugar = False
                notas = notas_si_ya_hay_lugar
        else:
            # Ya se pidió a cocina (o ya salió): el pedido no se rehace; queda el aviso con lo que cambió
            aviso = f"{CAMBIO_TARDE}: {_que_cambio(actual, cotizacion, catalogo) or 'revisa su chat'}"
            if not simular:
                _avisar_que_llego_tarde(telefono, anotado, aviso)
            return {"accion": "no_se_cambia", "folio": anotado.get("folio"), "motivo": aviso}

    # La hora en que el cliente mandó el pedido (no la hora en que se anotó). Si se corrige, se queda la del original.
    if reemplaza and actual and actual.get("created_at"):
        recibido = actual["created_at"]
    else:
        despues_de = pedidos._epoch(actual.get("created_at")) if (anotado and leido.pedido_adicional and actual) else None
        recibido = momento_del_pedido(historial, getattr(leido, "pedido_a_las", None), zona, despues_de)

    if simular:
        return {"accion": "corregiria" if reemplaza else "anotaria", "resumen": resumen, "notas": notas, "nombre": nombre,
                "recibido": recibido}

    try:
        creado = pedidos.crear(
            # Con su código LID si WhatsApp no dio el número: así se recuerda su lugar para la próxima vez
            restaurante_id=rid, sede_id=sede["id"], telefono=telefono, nombre=nombre, items=items, paquetes=paquetes,
            hora_programada=hora_ts, metodo_pago=pedido.metodo_pago, notas=notas,
        )
    except pedidos.PedidoInvalido as e:
        logger.warning("Cuaderno %s: no se pudo anotar: %s", telefono, e)
        _marcar_sin_anotar(rid, telefono, hoy, f"no se pudo anotar: {e}", anotado, simular)
        return {"accion": "error", "motivo": str(e)}
    if nombre_de_la_duena and nombre_de_la_duena != nombre:
        # Al crear el pedido la base pone en la ficha del cliente el nombre del pedido: se regresa el de la dueña
        try:
            pedidos.poner_nombre_al_cliente(rid, telefono, nombre_de_la_duena)
        except Exception as e:  # noqa: BLE001
            logger.warning("Cuaderno %s: no se pudo conservar el nombre que le puso la dueña: %s", telefono, e)
    if recibido:
        try:
            pedidos.actualizar_entrega(creado["pedido_id"], {"created_at": recibido})
        except Exception as e:  # noqa: BLE001 - el pedido ya está; solo quedaría con la hora en que se anotó
            logger.warning("Cuaderno %s: no se pudo poner la hora del mensaje al pedido #%s: %s", telefono, creado.get("folio"), e)
    if reemplaza:
        # Anotar el nuevo tarda unos segundos y en ese rato la dueña pudo tocar "Ya lo pedí" (o entregarlo): se vuelve a
        # revisar justo antes de cancelar. Si ya se cerró, se queda el que ya se pidió, el nuevo se cancela y se avisa.
        if not pedidos.se_puede_cambiar(reemplaza["pedido_id"]):
            pedidos.cancelar(rid, creado["pedido_id"])
            aviso = f"{CAMBIO_TARDE}: {_que_cambio(actual, cotizacion, catalogo) or 'revisa su chat'}"
            _avisar_que_llego_tarde(telefono, reemplaza, aviso)
            logger.info("Cuaderno %s: el pedido #%s se pidió a cocina mientras se corregía; el #%s se canceló",
                        telefono, reemplaza.get("folio"), creado.get("folio"))
            return {"accion": "no_se_cambia", "folio": reemplaza.get("folio"), "motivo": aviso}
        pedidos.cancelar(rid, reemplaza["pedido_id"])
    if anotado and leido.pedido_adicional and not reemplaza:
        # Lo que antes se leyó como un cambio tardío del pedido anterior resultó ser este pedido aparte: se quita ese aviso
        _quitar_aviso_de_cambio(telefono, anotado)
    conversaciones.guardar_borrador(rid, telefono, {
        "pedido_id": creado["pedido_id"], "folio": creado["folio"], "fecha": hoy,
        "resumen": resumen, "total": float(creado["total"]), "nombre": nombre, "notas": notas,
        # Hasta qué mensaje se había leído al anotarlo: para saber después si el cliente escribió algo nuevo
        "leido_hasta": next((h.get("ts") for h in reversed(historial) if h.get("ts")), None),
    })
    _mismo_lugar_en_el_chat(rid, telefono, hoy, sede, sin_lugar)
    accion = "corregido" if reemplaza else "anotado"
    logger.info("Cuaderno %s: pedido #%s %s (pidió a las %s)%s", telefono, creado["folio"], accion,
                _hhmm(recibido, zona) or "?", f" ({notas})" if notas else "")
    return {"accion": accion, "folio": creado["folio"], "resumen": resumen, "notas": notas}


def _mismo_lugar_en_el_chat(rid: str, telefono: str, hoy: str, sede: dict, sin_lugar: bool) -> None:
    """Varios pedidos del mismo chat van al mismo lugar: los de hoy que siguen "por confirmar" toman este."""
    if sin_lugar or not sede.get("id"):
        return
    try:
        cambiados = pedidos.igualar_lugar_del_chat(rid, telefono, hoy, sede["id"])
        if cambiados:
            logger.info("Cuaderno %s: %s pedido(s) del mismo chat pasan al mismo lugar", telefono, cambiados)
    except Exception as e:  # noqa: BLE001
        logger.warning("Cuaderno %s: no se pudo igualar el lugar de sus otros pedidos: %s", telefono, e)
