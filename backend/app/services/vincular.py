"""La dueña dice quién es un cliente que solo llegó con su código LID de WhatsApp (sin número).

WhatsApp no siempre manda el número junto con el LID y no hay forma automática segura de saberlo. Con un toque en el
panel ("🔗 ¿Quién es?") se elige el contacto y desde ahí todo queda unido para siempre: el mapa LID → número, su
plática, su ficha de cliente y sus pedidos. El bot ya ve su nombre de contacto ("Gerardo ACME" → ACME).
"""
import json
import logging
import re
from pathlib import Path

from app.core.config import settings
from app.services import conversaciones, pedidos
from app.services import whatsapp_evolution as evolution
from app.services.database import supabase

logger = logging.getLogger(__name__)

CAMPOS_DEL_CLIENTE = ("nombre", "sede_habitual_id", "notas", "costumbre", "costumbre_al", "costumbre_duena")


# --- Lo que la dueña vinculó A MANO (código LID → número) ---
# Se guarda aparte del mapa de códigos: si después corrige ese número (eligió mal el contacto o lo escribió mal), los
# códigos que ella había puesto en el número equivocado se pasan al correcto. Los que WhatsApp mandó solos no se tocan.

def _archivo_manuales() -> Path:
    return Path(settings.MAPA_LID_ARCHIVO).with_name("vinculos_manuales.json")


def _leer_manuales() -> dict[str, str]:
    try:
        datos = json.loads(_archivo_manuales().read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def _recordar_manual(lid: str, telefono: str) -> None:
    try:
        manuales = {**_leer_manuales(), lid: telefono}
        archivo = _archivo_manuales()
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(json.dumps(manuales, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as e:  # No guardar el recuerdo no debe impedir vincular
        logger.warning("No se pudo guardar el vínculo manual de %s: %s", lid, e)


def normalizar_telefono(restaurante_id: str, texto: str) -> str:
    """El número como lo guarda WhatsApp. La dueña escribe 10 dígitos ("55 1234 5678") y WhatsApp usa 521 + 10
    (a veces 52 + 10): se usa la forma que ya exista entre los clientes y, si ninguna existe, 521 + 10."""
    d = re.sub(r"\D", "", texto or "")
    if len(d) == 10:
        variantes = ["521" + d, "52" + d]
    elif len(d) == 12 and d.startswith("52"):
        variantes = ["521" + d[2:], d]
    elif len(d) == 13 and d.startswith("521"):
        variantes = [d, "52" + d[3:]]
    elif 11 <= len(d) <= 15:
        variantes = [d]
    else:
        raise ValueError("Escribe el número completo, con sus 10 dígitos")
    conocidos = {
        f["telefono"] for f in supabase.table("clientes").select("telefono")
        .eq("restaurante_id", restaurante_id).in_("telefono", variantes).execute().data or []
    }
    return next((v for v in variantes if v in conocidos), variantes[0])


def poner_telefono(restaurante_id: str, actual: str, nuevo: str, hoy: str, juntar: bool = False) -> dict:
    """La dueña escribe a mano el número de un cliente: uno que llegó sin número (`actual` = "lid:…") o uno que tenía
    el número mal (`actual` = el número equivocado). Todo lo del cliente (plática, ficha y pedidos) pasa al número nuevo.

    Si el número nuevo YA es de otro cliente, no hace nada y regresa {"confirmar": True, …} para que el panel pregunte
    si son la misma persona; con `juntar=True` se juntan.
    """
    actual = (actual or "").split("@")[0].strip()
    numero = normalizar_telefono(restaurante_id, nuevo)
    if not actual or not (actual.startswith("lid:") or actual.isdigit()):
        raise ValueError("No se sabe a qué cliente ponerle el número")
    if actual == numero:
        raise ValueError("Ese ya es su número")
    otro = (
        supabase.table("clientes").select("id, nombre, total_pedidos")
        .eq("restaurante_id", restaurante_id).eq("telefono", numero).execute().data or []
    )
    if otro and not juntar:
        return {"confirmar": True, "telefono": numero, "nombre": otro[0].get("nombre"), "total_pedidos": int(otro[0].get("total_pedidos") or 0)}

    if actual.startswith("lid:"):
        return vincular_lid(restaurante_id, actual, numero, hoy, manual=True)

    # Tenía un número equivocado: los códigos que la dueña había puesto en ese número pasan al correcto
    for lid in [l for l, t in _leer_manuales().items() if t == actual]:
        evolution.aprender_lid(lid, numero)
        _recordar_manual(lid, numero)
    junta = conversaciones.absorber(restaurante_id, numero, actual)
    descartado = (junta or {}).get("descartado") or {}
    cancelado = None
    if descartado.get("pedido_id") and descartado.get("fecha") == hoy and pedidos.se_puede_cambiar(descartado["pedido_id"]):
        pedidos.cancelar(restaurante_id, descartado["pedido_id"])
        cancelado = descartado.get("folio")
    unidos = unir_cliente_y_pedidos(restaurante_id, actual, numero)
    cancelado = cancelado or _cancelar_identicos_de_hoy(restaurante_id, numero, hoy)
    logger.info("Número corregido: %s ahora es %s (%s pedidos pasados%s)", actual, numero, unidos,
                f", #{cancelado} cancelado por repetido" if cancelado else "")
    return {"telefono": numero, "pedidos_unidos": unidos, "platica_unida": junta is not None, "cancelado": cancelado}


def vincular_lid(restaurante_id: str, lid: str, telefono: str, hoy: str, manual: bool = False) -> dict:
    """Une todo lo del cliente `lid` ("lid:123…") con su número `telefono`. Devuelve lo que se hizo.
    `manual`: lo dijo la dueña en el panel (se recuerda aparte por si después corrige el número)."""
    lid = "lid:" + lid.removeprefix("lid:").split("@")[0]
    telefono = telefono.split("@")[0]
    if not lid[4:].isdigit() or not telefono.isdigit():
        raise ValueError("El código LID o el número no son válidos")

    evolution.aprender_lid(lid, telefono)
    if manual:
        _recordar_manual(lid, telefono)

    # Plática: una sola. Si quedaron dos pedidos de HOY, el repetido se cancela (los de otros días no se tocan)
    junta = conversaciones.absorber(restaurante_id, telefono, lid)
    descartado = (junta or {}).get("descartado") or {}
    cancelado = None
    if descartado.get("pedido_id") and descartado.get("fecha") == hoy and pedidos.se_puede_cambiar(descartado["pedido_id"]):
        pedidos.cancelar(restaurante_id, descartado["pedido_id"])
        cancelado = descartado.get("folio")

    unidos = unir_cliente_y_pedidos(restaurante_id, lid, telefono)
    cancelado = cancelado or _cancelar_identicos_de_hoy(restaurante_id, telefono, hoy)
    logger.info("Cliente %s vinculado a %s (%s pedidos unidos%s)", lid, telefono, unidos,
                f", #{cancelado} cancelado por repetido" if cancelado else "")
    return {"telefono": telefono, "pedidos_unidos": unidos, "platica_unida": junta is not None, "cancelado": cancelado}


def _es_por_confirmar(restaurante_id: str, sede_id) -> bool:
    return bool(sede_id) and pedidos.es_lugar_por_confirmar(sede_id)


def unir_cliente_y_pedidos(restaurante_id: str, lid: str, telefono: str) -> int:
    """Pasa al número la ficha del cliente y los pedidos que quedaron guardados bajo su código LID. Devuelve cuántos
    pedidos se pasaron.

    Si no se hace, al día siguiente el cliente escribe con su número y el sistema no encuentra ni su lugar de siempre
    ni su costumbre (están guardados con el código): vuelve a salir "no dijo el lugar".
    """
    filas = (
        supabase.table("clientes").select("id, telefono, total_pedidos, " + ", ".join(CAMPOS_DEL_CLIENTE))
        .eq("restaurante_id", restaurante_id).in_("telefono", [lid, telefono]).execute().data or []
    )
    del_lid = next((f for f in filas if f["telefono"] == lid), None)
    del_numero = next((f for f in filas if f["telefono"] == telefono), None)
    if del_lid and not del_numero:
        supabase.table("clientes").update({"telefono": telefono}).eq("id", del_lid["id"]).execute()
    elif del_lid and del_numero:
        faltan = {k: del_lid[k] for k in CAMPOS_DEL_CLIENTE if del_lid.get(k) and not del_numero.get(k)}
        # "Lugar por confirmar" no es un lugar: si con el código sí se sabía a dónde va, vale ese
        if (del_lid.get("sede_habitual_id") and del_numero.get("sede_habitual_id")
                and _es_por_confirmar(restaurante_id, del_numero["sede_habitual_id"])
                and not _es_por_confirmar(restaurante_id, del_lid["sede_habitual_id"])):
            faltan["sede_habitual_id"] = del_lid["sede_habitual_id"]
        # Sus pedidos se cuentan en la ficha del número; la del código queda en cero para que no salga repetida en la
        # lista de Clientes (si la dueña corrigiera esa copia, no cambiaría nada)
        if del_lid.get("total_pedidos"):
            faltan["total_pedidos"] = int(del_numero.get("total_pedidos") or 0) + int(del_lid["total_pedidos"])
        if faltan:
            supabase.table("clientes").update(faltan).eq("id", del_numero["id"]).execute()
        supabase.table("pedidos").update({"cliente_id": del_numero["id"]}).eq("cliente_id", del_lid["id"]).execute()
        if del_lid.get("total_pedidos"):
            supabase.table("clientes").update({"total_pedidos": 0}).eq("id", del_lid["id"]).execute()

    # Pedidos: con su número (así el historial lo cuenta como un solo cliente)
    unidos = (
        supabase.table("pedidos").update({"cliente_telefono": telefono})
        .eq("restaurante_id", restaurante_id).eq("cliente_telefono", lid).execute().data or []
    )
    return len(unidos)


def unir_conocidos(restaurante_id: str, hoy: str) -> int:
    """Une TODO lo que sigue guardado bajo un código LID cuyo número ya se conoce (pláticas, fichas y pedidos).
    Se corre al encender. Devuelve cuántos clientes se unieron."""
    mapa = evolution.mapa_lid_a_telefono()
    if not mapa:
        return 0
    con_lid: set[str] = set()
    for tabla, columna in (("pedidos", "cliente_telefono"), ("conversaciones", "telefono")):
        filas = supabase.table(tabla).select(columna).eq("restaurante_id", restaurante_id).like(columna, "lid:%").execute().data or []
        con_lid.update(f[columna] for f in filas if f.get(columna))
    # Fichas con código: solo las que todavía no se pasaron (si ya existe la ficha con su número, la del código quedó
    # como copia vieja sin pedidos y no hay nada más que unir)
    fichas = {f["telefono"]: int(f.get("total_pedidos") or 0)
              for f in supabase.table("clientes").select("telefono, total_pedidos").eq("restaurante_id", restaurante_id).execute().data or []}
    con_lid.update(t for t, pedidos_contados in fichas.items()
                   if t.startswith("lid:") and (mapa.get(t.removeprefix("lid:")) not in fichas or pedidos_contados > 0))
    unidos = 0
    for lid in sorted(con_lid):
        numero = mapa.get(lid.removeprefix("lid:"))
        if not numero:
            continue
        try:
            vincular_lid(restaurante_id, lid, numero, hoy)
            unidos += 1
        except Exception as e:  # noqa: BLE001 - uno que falle no detiene a los demás
            logger.warning("No se pudo unir %s con su número: %s", lid, e)
    if unidos:
        logger.info("Clientes con código LID y número ya conocido: %s unidos", unidos)
    return unidos


def _cancelar_identicos_de_hoy(restaurante_id: str, telefono: str, hoy: str):
    """Si el mismo cliente quedó con dos pedidos de HOY con exactamente la misma comida (uno se anotó cuando llegaba con
    su LID y otro con su número), se queda el que sigue su plática y el otro se cancela. Pedidos distintos no se tocan."""
    vivos = (
        supabase.table("pedidos").select("id, folio").eq("restaurante_id", restaurante_id).eq("cliente_telefono", telefono)
        .eq("fecha_operacion", hoy).neq("estado", "CANCELADO").execute().data or []
    )
    if len(vivos) < 2:
        return None
    del_chat = (conversaciones.cargar(restaurante_id, telefono).borrador or {}).get("pedido_id")
    firmas = {p["id"]: (pedidos.guardado(p["id"]) or {}).get("firma") for p in vivos}
    queda = del_chat if del_chat in firmas else max(vivos, key=lambda p: p["folio"] or 0)["id"]
    cancelados = []
    for p in vivos:
        if p["id"] != queda and firmas.get(p["id"]) and firmas[p["id"]] == firmas.get(queda) and pedidos.se_puede_cambiar(p["id"]):
            pedidos.cancelar(restaurante_id, p["id"])
            cancelados.append(p["folio"])
    return cancelados[0] if cancelados else None
