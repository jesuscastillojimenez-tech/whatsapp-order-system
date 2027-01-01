"""Panel: conectar el WhatsApp del negocio con QR (Evolution API) y prender/apagar el bot."""
import logging
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.core.auth import Personal, get_admin, get_personal
from app.services import espera, humano, pedidos, salud_whatsapp
from app.services.cola_salida import Trabajo, cola
from app.services import whatsapp_evolution as evolution
from app.services.database import supabase

router = APIRouter()
logger = logging.getLogger(__name__)


class BotIn(BaseModel):
    bot_activo: bool


class HorarioIn(BaseModel):
    dias: list[int]   # 1 = lunes … 7 = domingo
    inicio: str       # "09:00": desde esa hora el sistema lee los chats
    fin: str          # "16:00": a esa hora deja de leerlos


class VincularIn(BaseModel):
    lid: str        # "lid:123…" (como aparece el cliente en el pedido)
    telefono: str   # El número del contacto que eligió la dueña


class TelefonoIn(BaseModel):
    actual: str            # Como está hoy el cliente: "lid:123…" (sin número) o el número que tiene mal
    nuevo: str             # El número que escribió la dueña (bastan los 10 dígitos)
    juntar: bool = False   # True: ya confirmó que ese número, que es de otro cliente, es la misma persona


@router.get("/contactos")
async def buscar_contactos(buscar: str = "", admin: Personal = Depends(get_admin)):
    """Contactos del celular cuyo nombre trae lo buscado, para decir quién es un cliente que llegó sin número."""
    cuenta = await run_in_threadpool(evolution.cuenta_por_restaurante, admin.restaurante_id)
    if not cuenta:
        raise HTTPException(status_code=400, detail="Primero conecta el WhatsApp")
    return {"contactos": await run_in_threadpool(evolution.buscar_contactos, cuenta.instancia, buscar)}


@router.post("/vincular")
async def vincular_cliente(datos: VincularIn, admin: Personal = Depends(get_admin)):
    """Este cliente sin número (LID) es este contacto: se une todo y el bot lo reconoce desde ahora."""
    from app.services.vincular import vincular_lid

    zona = (await run_in_threadpool(pedidos.datos_restaurante, admin.restaurante_id)).get("zona_horaria") or "America/Mexico_City"
    hoy = pedidos.ahora_local(zona).date().isoformat()
    try:
        return await run_in_threadpool(vincular_lid, admin.restaurante_id, datos.lid, datos.telefono, hoy, True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/telefono")
async def poner_telefono(datos: TelefonoIn, admin: Personal = Depends(get_admin)):
    """La dueña escribe a mano el número de un cliente (no lo tenía, o estaba mal). Si ese número ya es de otro
    cliente regresa {"confirmar": true, …} sin cambiar nada, para preguntar antes de juntarlos."""
    from app.services.vincular import poner_telefono as poner

    zona = (await run_in_threadpool(pedidos.datos_restaurante, admin.restaurante_id)).get("zona_horaria") or "America/Mexico_City"
    hoy = pedidos.ahora_local(zona).date().isoformat()
    try:
        return await run_in_threadpool(poner, admin.restaurante_id, datos.actual, datos.nuevo, hoy, datos.juntar)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _estado(restaurante_id: str) -> dict:
    cuenta = evolution.cuenta_por_restaurante(restaurante_id)
    if not cuenta:
        return {"configurado": False, "conectado": False, "estado": "sin_instancia"}
    estado = evolution.estado(cuenta.instancia)
    respuesta = {
        "configurado": True,
        "conectado": estado == "open",
        "estado": estado,
        "bot_activo": cuenta.bot_activo,
        "horario": cuenta.horario,
        "horario_texto": humano.describir_horario(cuenta.horario),
    }
    if estado == "open":
        info = evolution.info_instancia(cuenta.instancia)
        respuesta.update(numero=info.get("numero"), nombre=info.get("nombre"))
        # "Conectado" no basta: si en horario no entra ningún mensaje, la vinculación está dañada (pasó el 16-17/11)
        ultimo = evolution.ultimo_mensaje(cuenta.instancia)
        zona = (pedidos.datos_restaurante(restaurante_id) or {}).get("zona_horaria") or "America/Mexico_City"
        respuesta.update(ultimo_mensaje=ultimo, mudo=humano.whatsapp_mudo(cuenta.horario, zona, ultimo))
        if info.get("numero"):
            supabase.table("whatsapp_instancias").update({"numero": info["numero"]}).eq(
                "restaurante_id", restaurante_id
            ).execute()
    return respuesta


@router.get("/estado")
async def estado_whatsapp(personal: Personal = Depends(get_personal)):
    return await run_in_threadpool(_estado, personal.restaurante_id)


# El panel pregunta cada pocos segundos desde todas las pantallas: se contesta de memoria y a Evolution se le pregunta
# poco (el estado de la conexión cada 10 s; el último mensaje guardado cada 30 s)
_salud_reciente: dict[str, dict] = {}


def _salud(restaurante_id: str) -> dict:
    """¿WhatsApp está entregando mensajes? Para el aviso rojo del panel (`services/salud_whatsapp.py`)."""
    import time

    cuenta = evolution.cuenta_por_restaurante(restaurante_id)
    if not cuenta:
        return {"nivel": "bien", "titulo": "", "detalle": "", "que_hacer": "", "estado": "sin_instancia"}
    ahora = time.time()
    visto = _salud_reciente.setdefault(cuenta.instancia, {"estado": None, "estado_a_las": 0.0, "ultimo": None, "ultimo_a_las": 0.0})
    if ahora - visto["estado_a_las"] >= 10:
        visto.update(estado=evolution.estado(cuenta.instancia), estado_a_las=ahora)
        # Por si el aviso de Evolution no llegó: el corte o la reconexión se apunta también desde aquí
        salud_whatsapp.anotar_conexion(cuenta.instancia, visto["estado"], ahora)
    if visto["estado"] == "open" and ahora - visto["ultimo_a_las"] >= 30:
        visto.update(ultimo=evolution.ultimo_mensaje(cuenta.instancia), ultimo_a_las=ahora)
    zona = (pedidos.datos_restaurante(restaurante_id) or {}).get("zona_horaria") or "America/Mexico_City"
    registro = salud_whatsapp.registro_de(cuenta.instancia)
    salud = salud_whatsapp.revisar(cuenta.horario, zona, visto["estado"], registro, visto["ultimo"])
    ultimo = max((x for x in (registro.get("ultimo_mensaje"), visto["ultimo"]) if x), default=None)
    return {**salud, "estado": visto["estado"], "ultimo_mensaje": ultimo}


@router.get("/salud")
async def salud_del_whatsapp(personal: Personal = Depends(get_personal)):
    return await run_in_threadpool(_salud, personal.restaurante_id)


def _conectar(restaurante_id: str) -> dict:
    cuenta = evolution.cuenta_por_restaurante(restaurante_id)
    instancia = cuenta.instancia if cuenta else evolution.nombre_instancia(restaurante_id)
    if cuenta and evolution.estado(instancia) == "open":
        return {"conectado": True, "qr": None}
    salud_whatsapp.conexion_pedida(instancia)  # La dueña está vinculando: lo que siga no es una falla

    qr = evolution.crear_instancia(instancia)
    if not cuenta:
        supabase.table("whatsapp_instancias").upsert(
            {"restaurante_id": restaurante_id, "instancia": instancia, "activo": True},
            on_conflict="restaurante_id",
        ).execute()
        evolution.olvidar_cuentas()
    return {"conectado": False, "qr": qr or evolution.obtener_qr(instancia)}


class AvisarBajarIn(BaseModel):
    pedido_ids: list[str]   # Los pedidos de hoy de los lugares marcados en Empaque
    repetir: bool = False   # True: también a los que ya se les avisó hoy
    # No trae texto: el botón solo puede mandar el aviso fijo y corto (`avisar_bajar.TEXTO`)


def _hoy_y_hora(restaurante_id: str) -> tuple[str, callable]:
    zona = (pedidos.datos_restaurante(restaurante_id) or {}).get("zona_horaria") or "America/Mexico_City"
    return pedidos.ahora_local(zona).date().isoformat(), lambda: pedidos.ahora_local(zona).strftime("%H:%M")


@router.get("/avisados-hoy")
async def avisados_hoy(personal: Personal = Depends(get_personal)):
    """{pedido_id: "13:05"}: a quién ya se le avisó hoy que baje por su pedido (botón de Empaque)."""
    from app.services import avisar_bajar

    hoy, _ = await run_in_threadpool(_hoy_y_hora, personal.restaurante_id)
    return await run_in_threadpool(avisar_bajar.avisados_hoy, hoy)


@router.post("/avisar-que-bajen")
async def avisar_que_bajen(datos: AvisarBajarIn, admin: Personal = Depends(get_admin)):
    """Empaque → "📣 Avisar que bajen": un WhatsApp a cada cliente con pedido de hoy en los lugares marcados. Se manda
    en segundo plano, de uno en uno; contesta al momento con cuántos chats van a recibirlo."""
    import asyncio

    from app.services import avisar_bajar

    cuenta = await run_in_threadpool(evolution.cuenta_por_restaurante, admin.restaurante_id)
    if not cuenta or await run_in_threadpool(evolution.estado, cuenta.instancia) != "open":
        raise HTTPException(status_code=409, detail="El WhatsApp no está conectado: no se puede mandar el aviso")
    hoy, hora_de = await run_in_threadpool(_hoy_y_hora, admin.restaurante_id)
    lista = await run_in_threadpool(avisar_bajar.pedidos_de_hoy, admin.restaurante_id, datos.pedido_ids[:500], hoy)
    ya = await run_in_threadpool(avisar_bajar.avisados_hoy, hoy)
    chats, saltados = avisar_bajar.chats_a_avisar(lista, ya, datos.repetir)
    if len(chats) > avisar_bajar.MAXIMO_POR_VEZ:
        raise HTTPException(status_code=400, detail=f"Son {len(chats)} clientes: marca menos lugares (máximo {avisar_bajar.MAXIMO_POR_VEZ} a la vez)")
    if chats:
        logger.info("Aviso para que bajen: %s chats (%s pedidos ya avisados se saltan)", len(chats), saltados)
        asyncio.create_task(avisar_bajar.mandar(cuenta, chats, avisar_bajar.TEXTO, hoy, hora_de))
    return {"chats": len(chats), "pedidos": sum(len(c["pedido_ids"]) for c in chats), "ya_avisados": saltados,
            "segundos": round(len(chats) * sum(avisar_bajar.PAUSA_ENTRE_MENSAJES) / 2)}


class AceptarFueraIn(BaseModel):
    clave: str               # La del aviso (`fuera_del_menu.clave`)
    telefono: str            # El chat
    nombre: str              # Cómo se anota el platillo
    como: str                # "dia" (comida del día de hoy) | "carta"
    precio: float | None = None  # Solo de la carta
    # Se aceptó con un toque: el precio es de mientras y al cierre el panel pregunta el bueno (30/11)
    pendiente: bool = False


class PonerPrecioIn(BaseModel):
    platillo_id: str
    nombre: str
    precio: float
    en_la_carta: bool = True  # False: fue solo por esa vez, ya no se ofrece


class RechazarFueraIn(BaseModel):
    clave: str
    # "Enterado": el aviso de un chat que no se pudo anotar (no hay platillo que aceptar). Se quita la alerta, pero el
    # chat sigue en Hoy como "no se pudo anotar" hasta que se anote su pedido
    visto: bool = False


@router.get("/fuera-del-menu")
async def fuera_del_menu_hoy(personal: Personal = Depends(get_personal)):
    """Lo que pidieron hoy y no está en el menú ni en la carta, para la alerta con Aceptar / Rechazar (27/11)."""
    from app.services import fuera_del_menu

    zona = (await run_in_threadpool(pedidos.datos_restaurante, personal.restaurante_id)).get("zona_horaria") or "America/Mexico_City"
    cuenta = await run_in_threadpool(evolution.cuenta_por_restaurante, personal.restaurante_id)
    return await run_in_threadpool(fuera_del_menu.de_hoy, personal.restaurante_id, zona, cuenta.instancia if cuenta else None)


@router.post("/fuera-del-menu/aceptar")
async def aceptar_fuera_del_menu(datos: AceptarFueraIn, admin: Personal = Depends(get_admin)):
    """Aceptar: el platillo se da de alta (comida del día de hoy o carta) y el chat se relee para anotar el pedido."""
    from app.services import fuera_del_menu

    cuenta = await run_in_threadpool(evolution.cuenta_por_restaurante, admin.restaurante_id)
    if not cuenta:
        raise HTTPException(status_code=400, detail="Primero conecta el WhatsApp")
    zona = (await run_in_threadpool(pedidos.datos_restaurante, admin.restaurante_id)).get("zona_horaria") or "America/Mexico_City"
    try:
        return await run_in_threadpool(fuera_del_menu.aceptar, cuenta, datos.clave, datos.telefono, datos.nombre,
                                       datos.como, datos.precio, zona, datos.pendiente)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/fuera-del-menu/precios")
async def precios_pendientes(personal: Personal = Depends(get_personal)):
    """Platillos aceptados con un toque que siguen con su precio de mientras. `al_cierre`: ya terminó el horario de
    atención (es cuando el panel lo muestra: en la hora pico no se pregunta nada)."""
    from app.services import fuera_del_menu, humano

    zona = (await run_in_threadpool(pedidos.datos_restaurante, personal.restaurante_id)).get("zona_horaria") or "America/Mexico_City"
    cuenta = await run_in_threadpool(evolution.cuenta_por_restaurante, personal.restaurante_id)
    al_cierre = not humano.en_horario(cuenta.horario if cuenta else None, zona)
    return await run_in_threadpool(fuera_del_menu.precios_pendientes, personal.restaurante_id, al_cierre)


@router.post("/fuera-del-menu/precios")
async def poner_precio(datos: PonerPrecioIn, admin: Personal = Depends(get_admin)):
    """La dueña le pone nombre y precio a lo que aceptó en la hora pico; se corrigen los pedidos que lo llevan."""
    from app.services import fuera_del_menu

    try:
        return await run_in_threadpool(fuera_del_menu.poner_precio, admin.restaurante_id, datos.platillo_id,
                                       datos.nombre, datos.precio, datos.en_la_carta)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/fuera-del-menu/rechazar")
async def rechazar_fuera_del_menu(datos: RechazarFueraIn, admin: Personal = Depends(get_admin)):
    """Rechazar: la alerta se quita. Al cliente no se le escribe nada (eso lo hace la dueña)."""
    from app.services import fuera_del_menu

    zona = (await run_in_threadpool(pedidos.datos_restaurante, admin.restaurante_id)).get("zona_horaria") or "America/Mexico_City"
    hoy = pedidos.ahora_local(zona).date().isoformat()
    decision = "visto" if datos.visto else "rechazado"
    await run_in_threadpool(fuera_del_menu.decidir, hoy, datos.clave, decision)
    return {"clave": datos.clave, "decision": decision}


@router.post("/releer-hoy")
async def releer_hoy(admin: Personal = Depends(get_admin)):
    """Modo cuaderno: vuelve a leer todos los chats de hoy y anota lo que falte (sin duplicar)."""
    from app.api.v1.webhooks import releer_el_dia

    cuenta = await run_in_threadpool(evolution.cuenta_por_restaurante, admin.restaurante_id)
    if not cuenta:
        raise HTTPException(status_code=400, detail="Primero conecta el WhatsApp")
    try:
        return {"mensajes": await releer_el_dia(cuenta.instancia)}
    except httpx.HTTPError as e:
        logger.error("No se pudo releer el día: %s", e)
        raise HTTPException(status_code=502, detail="No se pudo hablar con Evolution API. Revisa que esté encendido.")


@router.post("/conectar")
async def conectar_whatsapp(admin: Personal = Depends(get_admin)):
    """Crea (o reutiliza) la instancia y devuelve el QR para escanear desde *Dispositivos vinculados*."""
    try:
        return await run_in_threadpool(_conectar, admin.restaurante_id)
    except httpx.HTTPError as e:
        logger.error("Evolution API no respondió al conectar: %s", e)
        raise HTTPException(status_code=502, detail="No se pudo hablar con Evolution API. Revisa que esté encendido.")


@router.post("/desconectar")
async def desconectar_whatsapp(admin: Personal = Depends(get_admin)):
    cuenta = await run_in_threadpool(evolution.cuenta_por_restaurante, admin.restaurante_id)
    if not cuenta:
        raise HTTPException(status_code=404, detail="No hay WhatsApp conectado")
    salud_whatsapp.conexion_pedida(cuenta.instancia)  # Lo desconecta ella a propósito (para volver a vincular)
    try:
        await run_in_threadpool(evolution.cerrar_sesion, cuenta.instancia)
    except httpx.HTTPError as e:
        logger.warning("Evolution no cerró la sesión: %s", e)
    return {"conectado": False}


@router.put("/bot")
async def cambiar_bot(datos: BotIn, admin: Personal = Depends(get_admin)):
    """Interruptor de emergencia: con el bot apagado nadie recibe respuestas automáticas."""
    res = await run_in_threadpool(
        lambda: supabase.table("whatsapp_instancias")
        .update({"bot_activo": datos.bot_activo})
        .eq("restaurante_id", admin.restaurante_id)
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Primero conecta el WhatsApp")
    evolution.olvidar_cuentas()  # El interruptor vale desde este momento, no cuando caduque lo recordado
    return {"bot_activo": datos.bot_activo}


@router.put("/horario")
async def cambiar_horario(datos: HorarioIn, admin: Personal = Depends(get_admin)):
    """Los días y las horas en que el sistema lee los chats y anota pedidos. Fuera de ese horario los mensajes se
    quedan sin leer (se leen al abrir, con "Releer chats de hoy" o al conectar)."""
    horario = humano.horario_valido(datos.dias, datos.inicio, datos.fin)
    if not horario:
        raise HTTPException(status_code=400, detail="Elige al menos un día y una hora de cierre posterior a la de apertura")
    res = await run_in_threadpool(
        lambda: supabase.table("whatsapp_instancias").update({"horario": horario})
        .eq("restaurante_id", admin.restaurante_id).execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Primero conecta el WhatsApp")
    evolution.olvidar_cuentas()  # Vale desde este momento
    logger.info("Horario de operación cambiado a %s", humano.describir_horario(horario))
    return {"horario": horario, "horario_texto": humano.describir_horario(horario)}


def _en_espera(restaurante_id: str) -> list[dict]:
    ahora = datetime.now(timezone.utc).isoformat()
    filas = (
        supabase.table("conversaciones")
        .select("telefono, historial, pausado_hasta")
        .eq("restaurante_id", restaurante_id)
        .gt("pausado_hasta", ahora)
        .order("pausado_hasta")
        .execute()
        .data
        or []
    )
    if not filas:
        return []
    telefonos = [f["telefono"] for f in filas]
    clientes = (
        supabase.table("clientes").select("telefono, nombre").eq("restaurante_id", restaurante_id).in_("telefono", telefonos).execute().data
        or []
    )
    nombres = {c["telefono"]: c.get("nombre") for c in clientes}
    resultado = []
    for f in filas:
        historial = f.get("historial") or []
        ultimo_cliente = next((h["texto"] for h in reversed(historial) if h.get("rol") == "cliente"), None)
        lugar = espera.lugar_pendiente(historial)
        resultado.append({
            "telefono": f["telefono"],
            "nombre": nombres.get(f["telefono"]),
            "motivo": "lugar_nuevo" if lugar else "contestaste_tu",
            "lugar": lugar,
            "ultimo_mensaje": ultimo_cliente,
            "hasta": f["pausado_hasta"],
        })
    return resultado


@router.get("/en-espera")
async def clientes_en_espera(personal: Personal = Depends(get_personal)):
    """Clientes con los que el bot está callado: pidieron un lugar nuevo o la dueña les contestó."""
    return await run_in_threadpool(_en_espera, personal.restaurante_id)


def _sin_pedido(restaurante_id: str) -> list[dict]:
    from app.services import sin_pedido

    zona = (pedidos.datos_restaurante(restaurante_id) or {}).get("zona_horaria") or "America/Mexico_City"
    cuenta = evolution.cuenta_por_restaurante(restaurante_id)
    return sin_pedido.de_hoy(restaurante_id, zona, cuenta.instancia if cuenta else None)


@router.get("/sin-pedido")
async def chats_sin_pedido(personal: Personal = Depends(get_personal)):
    """Clientes que hoy mandaron una nota de voz o una foto y no tienen pedido anotado (la IA no las escucha ni las ve)."""
    return await run_in_threadpool(_sin_pedido, personal.restaurante_id)


def _platicas_hoy(restaurante_id: str) -> dict:
    from app.services import platicas

    zona = (pedidos.datos_restaurante(restaurante_id) or {}).get("zona_horaria") or "America/Mexico_City"
    return platicas.de_hoy(restaurante_id, zona)


@router.get("/platicas-hoy")
async def platicas_de_hoy(personal: Personal = Depends(get_personal)):
    """Lo que escribió hoy cada cliente (y lo que contestó la dueña), para buscar un pedido por lo que dijo y para
    encontrar en el WhatsApp del celular el chat de un pedido sin número o sin nombre."""
    return await run_in_threadpool(_platicas_hoy, personal.restaurante_id)


@router.post("/en-espera/{telefono}/reanudar")
async def reanudar_bot(telefono: str, admin: Personal = Depends(get_admin)):
    """El bot vuelve a atender a este cliente (por ejemplo, después de agregar su lugar a la lista)."""
    await run_in_threadpool(
        lambda: supabase.table("conversaciones")
        .update({"pausado_hasta": None})
        .eq("restaurante_id", admin.restaurante_id)
        .eq("telefono", telefono)
        .execute()
    )
    return {"telefono": telefono, "bot_atiende": True}


async def _decidir(funcion, restaurante_id: str, telefono: str) -> dict:
    try:
        decision = await run_in_threadpool(funcion, restaurante_id, telefono)
    except espera.WhatsAppSinConectar as e:
        raise HTTPException(status_code=409, detail=str(e))
    except espera.SinLugarPendiente as e:
        raise HTTPException(status_code=404, detail=str(e))
    # Se manda por la cola: con ritmo humano, en horario y de uno en uno
    cola.encolar(Trabajo(decision.instancia, telefono, telefono, [], aviso=decision.aviso, texto_fijo=decision.texto_fijo))
    return {"telefono": telefono, "lugar": decision.lugar}


@router.post("/en-espera/{telefono}/si-llegamos")
async def si_llegamos(telefono: str, admin: Personal = Depends(get_admin)):
    """Agrega el lugar a la lista y el bot le manda al cliente su pedido para confirmar."""
    return await _decidir(espera.si_llegamos, admin.restaurante_id, telefono)


@router.post("/en-espera/{telefono}/no-llegamos")
async def no_llegamos(telefono: str, admin: Personal = Depends(get_admin)):
    """Le avisa al cliente que ahí no entregan; el bot lo vuelve a atender por si elige otro lugar."""
    return await _decidir(espera.no_llegamos, admin.restaurante_id, telefono)
