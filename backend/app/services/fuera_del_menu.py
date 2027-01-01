"""Pedidos de algo que NO está en el menú de hoy ni en la carta (caso Andrés Molina, 27/11).

Andrés pidió "chilaquiles verdes con chuleta, consomé, arroz y agua de naranja". Ese platillo no estaba en el menú de
hoy ni en la carta: el bot no lo anotó y solo quedó un aviso chico en Hoy. Regla de Jesús: esos pedidos NUNCA se
ignoran. Sale una alerta en todas las pantallas con lo que pidió y la dueña decide:
- **Aceptar**: el platillo se da de alta (como comida del día de hoy o en la carta con su precio) y el chat se vuelve a
  leer, así que el pedido se anota completo, como cualquier otro.
- **Rechazar**: la alerta se quita (el sistema no le escribe al cliente: eso lo hace ella).

Salen dos casos: el chat en que no se pudo anotar NADA (`borrador.sin_anotar`, ver `bot._marcar_sin_anotar`) y el
pedido anotado al que le faltó una comida porque no estaba en el menú ("⚠ Revisar: pidió X y no está en el menú de
hoy"). Lo que ya se decidió hoy se guarda en `backend/datos/fuera_del_menu.json` para que no vuelva a salir.
"""
import json
import logging
import re
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.services.database import supabase

logger = logging.getLogger(__name__)

# Como lo escribe la IA en "faltantes": "pidió chilaquiles verdes con chuleta y no está en el menú de hoy"
# (sin pasar de un ";": el 30/11 "pidió A: se anotó B; pidió sopa de verduras y no está en el menú" salió como un solo
# platillo larguísimo, y con un toque se habría dado de alta con ese nombre)
QUE_PIDIO = re.compile(r"pidi[óo]\s+([^;\n]+?)\s+y\s+(?:eso\s+)?no\s+(?:est[áa]|hay|viene|lo\s+hay)\b[^;\n]*?men[úu]", re.I)
# Una sopa, un arroz o un agua que no hay no es una comida: eso ya se ve en Hoy como "⚠ Revisar" del pedido
NO_ES_COMIDA = re.compile(r"^(?:\d+\s+|una?\s+|el\s+|la\s+)*(?:sopa|consom|agua|arroz|espagueti|spaguet|frijol|tortilla)", re.I)
# Avisos de chats sin anotar que no son "pidió algo que no hay" y ya tienen su propio aviso
OTRO_AVISO = re.compile(r"falta cargar el men[úu] del d[íi]a", re.I)

_candado = threading.Lock()


def _parejo(texto: Optional[str]) -> str:
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9ñ ]", " ", sin_acentos.lower()).split())


def platillos_pedidos(texto: Optional[str]) -> list[str]:
    """Las comidas que pidió y no hay, sacadas de lo que escribió la IA. Función pura."""
    salida = []
    for m in QUE_PIDIO.finditer(texto or ""):
        platillo = m.group(1).strip(" \"'«»“”.,")
        if platillo and not NO_ES_COMIDA.search(platillo) and _parejo(platillo) not in {_parejo(s) for s in salida}:
            salida.append(platillo)
    return salida


def clave(telefono: str, pedido_id: Optional[str], que: str) -> str:
    return f"{telefono}|{pedido_id or 'chat'}|{_parejo(que)[:80]}"


# --- Lo que ya se decidió hoy ---

def _archivo() -> Path:
    return Path(settings.FUERA_DEL_MENU_ARCHIVO)


def decisiones(hoy: str) -> dict[str, dict]:
    try:
        return dict(json.loads(_archivo().read_text(encoding="utf-8")).get(hoy) or {})
    except (OSError, ValueError):
        return {}


def decidir(hoy: str, la_clave: str, decision: str, detalle: Optional[dict] = None) -> None:
    with _candado:
        datos = {hoy: decisiones(hoy)}  # Solo se guarda hoy: lo de ayer ya no sirve
        datos[hoy][la_clave] = {"decision": decision, "a_las": datetime.now().strftime("%H:%M"), **(detalle or {})}
        _archivo().parent.mkdir(parents=True, exist_ok=True)
        _archivo().write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")


def rechazado_el_chat(hoy: str, telefono: str) -> bool:
    """¿La dueña ya rechazó lo que pidió este chat hoy? (Hoy deja de mostrarlo como "no se pudo anotar".)"""
    return any(k.startswith(f"{telefono}|chat|") and d.get("decision") == "rechazado" for k, d in decisiones(hoy).items())


# --- La lista para el panel ---

def avisos_de(sin_anotar: list[dict], pedidos_de_hoy: list[dict], decididos: dict) -> list[dict]:
    """Función pura. `sin_anotar`: los "duda" de `sin_pedido.de_hoy`; `pedidos_de_hoy`: [{"id", "folio", "notas",
    "cliente_telefono", "cliente_nombre", "created_at", "sedes_entrega": {"nombre"}}]."""
    salida = []
    for e in sin_anotar:
        motivo = e.get("motivo") or ""
        if OTRO_AVISO.search(motivo):
            continue
        que = platillos_pedidos(motivo)
        k = clave(e["telefono"], None, " · ".join(que) or motivo)
        if k in decididos:
            continue
        salida.append({"clave": k, "telefono": e["telefono"], "nombre": e.get("nombre"), "lugar": e.get("lugar"),
                       "hora": e.get("hora"), "escribio": e.get("ultimo_texto"), "platillos": que, "motivo": motivo,
                       "folio": None, "pedido_id": None})
    for p in pedidos_de_hoy:
        que = platillos_pedidos(p.get("notas"))
        if not que or not p.get("cliente_telefono"):
            continue
        k = clave(p["cliente_telefono"], p["id"], " · ".join(que))
        if k in decididos:
            continue
        salida.append({"clave": k, "telefono": p["cliente_telefono"], "nombre": p.get("cliente_nombre"),
                       "lugar": (p.get("sedes_entrega") or {}).get("nombre"), "hora": p.get("created_at"),
                       "escribio": None, "platillos": que, "motivo": None, "folio": p.get("folio"), "pedido_id": p["id"]})
    salida.sort(key=lambda a: a.get("hora") or "", reverse=True)
    return salida


def mensaje_del_pedido(historial: list[dict], platillos: list[str]) -> Optional[dict]:
    """El mensaje del cliente en que pidió eso (el que más palabras comparte con lo que pidió). Función pura."""
    del_cliente = [h for h in historial if h.get("rol") == "cliente" and (h.get("texto") or "").strip()
                   and not (h.get("texto") or "").startswith("[")]
    buscadas = {p for pl in platillos for p in _parejo(pl).split() if len(p) > 3}
    if not del_cliente:
        return None
    mejor = max(del_cliente, key=lambda h: len(buscadas & set(_parejo(h.get("texto")).split())))
    return mejor if buscadas & set(_parejo(mejor.get("texto")).split()) else del_cliente[-1]


def sugerencia(platillo: Optional[str], platillos: list[dict], precio_comida: Optional[float] = None) -> dict:
    """Cómo se anota si la dueña toca Aceptar (30/11: con UN toque, sin preguntar nombre ni precio, porque la ventana
    estorbaba en la hora pico). Función pura.
    - Ya existe en la carta: con su nombre y su precio de la carta.
    - Ya existe como guisado: como comida del día de hoy (precio de la comida corrida). Queda en el menú de hoy.
    - Es nuevo: se anota al momento con el precio de la comida del día, de mientras, y queda PENDIENTE de precio
      (`pendiente`): al cierre el panel pregunta nombre y precio (`precios_pendientes`, `poner_precio`)."""
    from app.services.menu_foto import mismo_guisado

    if not platillo:
        return {"nombre": "", "como": "dia", "precio": None, "pendiente": False}
    parecido = next((p for p in platillos if _parejo(p["nombre"]) == _parejo(platillo)), None) \
        or next((p for p in platillos if mismo_guisado(p["nombre"], platillo)), None)
    if parecido:
        precio = float(parecido.get("precio") or 0) or precio_comida
        carta = (parecido.get("categoria") or "").upper() == "CARTA" and bool(precio)
        return {"nombre": parecido["nombre"], "como": "carta" if carta else "dia", "precio": precio if carta else None,
                "pendiente": False}
    nombre = platillo[:1].upper() + platillo[1:]
    if not precio_comida:
        return {"nombre": nombre, "como": "dia", "precio": None, "pendiente": False}
    return {"nombre": nombre, "como": "carta", "precio": precio_comida, "pendiente": True}


def de_hoy(restaurante_id: str, zona: str, instancia: Optional[str] = None) -> dict:
    from app.services import sin_pedido

    hoy = datetime.now(ZoneInfo(zona)).date().isoformat()
    decididos = decisiones(hoy)
    dudas = [e for e in sin_pedido.de_hoy(restaurante_id, zona, instancia, con_rechazados=True) if e["tipo"] == "duda"]
    if dudas:
        # A dónde va, para la alerta: su lugar de siempre
        fichas = supabase.table("clientes").select("telefono, sedes_entrega(nombre)").eq("restaurante_id", restaurante_id) \
            .in_("telefono", [e["telefono"] for e in dudas]).execute().data or []
        lugares = {f["telefono"]: (f.get("sedes_entrega") or {}).get("nombre") for f in fichas}
        dudas = [{**e, "lugar": lugares.get(e["telefono"])} for e in dudas]
    con_notas = (
        supabase.table("pedidos").select("id, folio, notas, cliente_telefono, cliente_nombre, created_at, sedes_entrega(nombre)")
        .eq("restaurante_id", restaurante_id).eq("fecha_operacion", hoy).neq("estado", "CANCELADO")
        .ilike("notas", "%no est%men%").execute().data or []
    )
    avisos = avisos_de(dudas, con_notas, decididos)
    if not avisos:
        return {"avisos": [], "precio_comida": None}
    from app.services import conversaciones

    for a in avisos:
        # Lo que escribió al pedirlo (no su último "gracias") y a qué hora
        try:
            historial = conversaciones.de_hoy(conversaciones.cargar(restaurante_id, a["telefono"]).historial, zona)
            dijo = mensaje_del_pedido(historial, a["platillos"] or [a.get("motivo") or ""])
            if dijo:
                a["escribio"], a["hora"] = dijo.get("texto"), dijo.get("ts") or a.get("hora")
        except Exception as e:  # noqa: BLE001 - sin la plática la alerta sale igual
            logger.warning("Fuera del menú: no se pudo leer la plática de %s: %s", a["telefono"], e)
    platillos = supabase.table("platillos").select("nombre, categoria, precio").eq("restaurante_id", restaurante_id).execute().data or []
    paquete = supabase.table("paquetes").select("precio").eq("restaurante_id", restaurante_id).eq("activo", True).limit(1).execute().data
    precio_comida = float(paquete[0]["precio"]) if paquete else None
    for a in avisos:
        a["sugerencia"] = sugerencia(a["platillos"][0] if a["platillos"] else None, platillos, precio_comida)
    return {"avisos": avisos, "precio_comida": precio_comida}


# --- Aceptar ---

def dar_de_alta(restaurante_id: str, hoy: str, nombre: str, como: str, precio: Optional[float]) -> str:
    """Deja el platillo en el catálogo de hoy: como comida del día (en el menú de hoy) o en la carta con su precio.
    Se queda así el resto del día (si se quitara, la siguiente lectura del chat lo vería como "no está" y rehace el
    pedido sin él). Devuelve qué hizo."""
    from app.services import menu_foto

    if como == "dia":
        hecho = menu_foto.aplicar(restaurante_id, hoy, [menu_foto.PlatilloLeido(
            nombre=nombre, categoria="GUISADO", precio=None, solo_en_corrida=True)], None)
        if hecho.get("guisados_que_ya_estaban"):
            return "ya estaba en el menú de hoy"
        if not hecho.get("agregados_al_menu") and hecho.get("carta_sin_tocar"):
            raise ValueError(f"{nombre} es de la carta: elige \"De la carta\" y su precio")
        return "agregado al menú de hoy"
    actuales = supabase.table("platillos").select("id, nombre, categoria").eq("restaurante_id", restaurante_id).execute().data or []
    de_carta = next((p for p in actuales if (p.get("categoria") or "").upper() == "CARTA" and _parejo(p["nombre"]) == _parejo(nombre)), None)
    if de_carta:
        supabase.table("platillos").update({"disponible": True, "precio": precio}).eq("id", de_carta["id"]).execute()
        return "puesto como disponible en la carta"
    estaciones = menu_foto._estaciones(restaurante_id)
    supabase.table("platillos").insert({
        "restaurante_id": restaurante_id, "estacion_id": menu_foto.estacion_para("CARTA", estaciones, nombre), "nombre": nombre,
        "precio": precio, "categoria": "CARTA", "del_dia": False, "vendible_solo": True, "disponible": True,
    }).execute()
    return "dado de alta en la carta"


def aceptar(cuenta, la_clave: str, telefono: str, nombre: str, como: str, precio: Optional[float], zona: str,
            pendiente: bool = False) -> dict:
    """`pendiente`: se aceptó con un toque y el precio es de mientras; al cierre el panel pregunta el bueno."""
    from app.services import bot, conversaciones

    nombre = " ".join((nombre or "").split())[:120]
    if not nombre:
        raise ValueError("Escribe cómo se llama el platillo")
    if como not in ("dia", "carta"):
        raise ValueError("Elige si va como comida del día o de la carta")
    if como == "carta" and not (precio and precio > 0):
        raise ValueError("Escribe el precio del platillo de la carta")
    rid = cuenta.restaurante_id
    hoy = datetime.now(ZoneInfo(zona)).date().isoformat()
    hecho = dar_de_alta(rid, hoy, nombre, como, precio if como == "carta" else None)
    # Para que la IA lo anote con ESE platillo aunque el cliente lo haya escrito de otra forma
    conversaciones.anotar(rid, telefono, "duena",
                          f"(Aviso del panel: se acepta el pedido de {nombre}; anótalo con ese platillo, que ya está en el menú)")
    decidir(hoy, la_clave, "aceptado", {"platillo": nombre, "como": como, "precio": precio})
    resultado = bot.anotar_desde_chat(cuenta, telefono, cuidadoso=True)
    if pendiente and como == "carta":
        try:
            anotar_pendiente(rid, hoy, nombre, float(precio), telefono, resultado.get("folio"))
        except Exception as e:  # noqa: BLE001 - el pedido ya quedó; solo no saldría el recordatorio del precio
            logger.warning("Fuera del menú: no se pudo dejar pendiente el precio de %s: %s", nombre, e)
    logger.info("Fuera del menú: %s aceptado (%s, %s%s) → %s", nombre, como, hecho,
                ", precio pendiente" if pendiente else "", resultado.get("accion"))
    return {"hecho": hecho, **{k: resultado.get(k) for k in ("accion", "folio", "motivo")}}


# --- Precios pendientes: lo que se aceptó con un toque y se anotó con un precio de mientras ---
# En la hora pico no se pregunta nada. Al cierre (fuera del horario de atención) el panel muestra estos platillos para
# ponerles nombre y precio; al guardarlo se corrigen también los pedidos que se anotaron con el precio de mientras.

def _archivo_pendientes() -> Path:
    return Path(settings.PRECIOS_PENDIENTES_ARCHIVO)


def _pendientes() -> list[dict]:
    try:
        return list(json.loads(_archivo_pendientes().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def _guardar_pendientes(lista: list[dict]) -> None:
    _archivo_pendientes().parent.mkdir(parents=True, exist_ok=True)
    _archivo_pendientes().write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")


def anotar_pendiente(restaurante_id: str, hoy: str, nombre: str, precio: float, telefono: str, folio: Optional[int]) -> None:
    fila = supabase.table("platillos").select("id, nombre").eq("restaurante_id", restaurante_id).eq("categoria", "CARTA") \
        .eq("nombre", nombre).limit(1).execute().data
    if not fila:
        return
    with _candado:
        lista = _pendientes()
        if not any(p["platillo_id"] == fila[0]["id"] for p in lista):
            lista.append({"platillo_id": fila[0]["id"], "restaurante_id": restaurante_id, "fecha": hoy, "precio": precio,
                          "telefono": telefono, "folio": folio})
            _guardar_pendientes(lista)


def precios_pendientes(restaurante_id: str, al_cierre: bool) -> dict:
    """Para el aviso del cierre: [{"platillo_id", "nombre", "precio" (el de mientras), "fecha", "pedidos": cuántos}]."""
    mios = [p for p in _pendientes() if p.get("restaurante_id") == restaurante_id]
    if not mios:
        return {"pendientes": [], "al_cierre": al_cierre}
    ids = [p["platillo_id"] for p in mios]
    nombres = {f["id"]: f["nombre"] for f in supabase.table("platillos").select("id, nombre").in_("id", ids).execute().data or []}
    salida = []
    for p in mios:
        if p["platillo_id"] not in nombres:
            continue  # Alguien borró el platillo: ya no hay a qué ponerle precio
        salida.append({"platillo_id": p["platillo_id"], "nombre": nombres[p["platillo_id"]], "precio": p["precio"],
                       "fecha": p["fecha"], "pedidos": len(_renglones_de_mientras(p))})
    return {"pendientes": salida, "al_cierre": al_cierre}


def _renglones_de_mientras(p: dict) -> list[dict]:
    """Los renglones de pedidos (no cancelados, desde el día en que se aceptó) que llevan ese platillo con el precio
    de mientras: [{"id", "cantidad", "pedido_id"}]."""
    filas = supabase.table("items_pedido").select("id, cantidad, precio_unitario, pedido_id, pedidos!inner(estado, fecha_operacion)") \
        .eq("platillo_id", p["platillo_id"]).is_("pedido_paquete_id", "null").execute().data or []
    return [f for f in filas if (f.get("pedidos") or {}).get("estado") != "CANCELADO"
            and ((f.get("pedidos") or {}).get("fecha_operacion") or "") >= p["fecha"]
            and float(f.get("precio_unitario") or 0) == float(p["precio"])]


def poner_precio(restaurante_id: str, platillo_id: str, nombre: str, precio: float, en_la_carta: bool) -> dict:
    """La dueña ya dijo cómo se llama y cuánto cuesta: se corrige el platillo, se corrigen los pedidos que se anotaron
    con el precio de mientras (su renglón y su total) y deja de estar pendiente. `en_la_carta=False`: fue solo por esa
    vez, ya no se ofrece."""
    nombre = " ".join((nombre or "").split())[:120]
    if not nombre:
        raise ValueError("Escribe cómo se llama el platillo")
    if not (precio and precio > 0):
        raise ValueError("Escribe el precio del platillo")
    with _candado:
        lista = _pendientes()
        p = next((x for x in lista if x["platillo_id"] == platillo_id and x.get("restaurante_id") == restaurante_id), None)
        if not p:
            raise ValueError("Ese platillo ya no está pendiente de precio")
        renglones = _renglones_de_mientras(p)
        supabase.table("platillos").update({"nombre": nombre, "precio": precio, "disponible": bool(en_la_carta)}) \
            .eq("id", platillo_id).eq("restaurante_id", restaurante_id).execute()
        diferencia = float(precio) - float(p["precio"])
        por_pedido: dict[str, float] = {}
        if diferencia:
            for r in renglones:
                supabase.table("items_pedido").update({"precio_unitario": precio}).eq("id", r["id"]).execute()
                por_pedido[r["pedido_id"]] = por_pedido.get(r["pedido_id"], 0) + diferencia * float(r.get("cantidad") or 1)
            for pedido_id, mas in por_pedido.items():
                total = supabase.table("pedidos").select("total").eq("id", pedido_id).execute().data
                if total:
                    supabase.table("pedidos").update({"total": float(total[0]["total"] or 0) + mas}).eq("id", pedido_id).execute()
        _guardar_pendientes([x for x in lista if x is not p])
    logger.info("Fuera del menú: %s quedó en $%s (%s); %s pedidos corregidos", nombre, precio,
                "en la carta" if en_la_carta else "solo esa vez", len(por_pedido))
    return {"nombre": nombre, "precio": precio, "pedidos_corregidos": len(por_pedido)}
