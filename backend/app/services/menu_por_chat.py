"""El menú del día desde la foto que la dueña se manda a SU PROPIO chat de WhatsApp ("Tú").

Pedido de Jesús (26/11): la dueña hace el menú en Canva cada día y lo sube como estado. Bajarlo de WhatsApp Web y
subirlo al panel era demasiado. Los estados NO le llegan al sistema (Evolution 2.3.7 los descarta), pero un mensaje a
su propio chat sí: al compartir la imagen desde Canva marca también "Tú" y con eso queda cargado el menú del día.

De la foto solo se toma lo que cambia cada día: los guisados, la sopa del día y el agua del día. Lo fijo (consomé,
arroz, espagueti, extras) se copia del último día con menú y la carta nunca se toca. Es lo mismo que hace
"🍲 Lo que cambia hoy" en el panel (`components/MenuRapido.tsx`).
"""
import logging
import time
from datetime import datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

from google.genai import types
from pydantic import BaseModel, Field

from app.services import ai_service, menu_foto, pedidos
from app.services.database import supabase
from app.services.whatsapp_evolution import CuentaWhatsApp, descargar_media, info_instancia

logger = logging.getLogger(__name__)

MAX_GUISADOS = 5  # Más que esto no es el menú del día (es la carta o otra imagen)


# --- ¿Es su propio chat? ---

_propio: dict[str, tuple[float, Optional[str]]] = {}


def numero_propio(instancia: str) -> Optional[str]:
    """El número del WhatsApp conectado (el de la dueña). Se recuerda 10 minutos (1 si no se pudo saber)."""
    guardado = _propio.get(instancia)
    if guardado and time.monotonic() < guardado[0]:
        return guardado[1]
    numero = info_instancia(instancia).get("numero")
    numero = numero if numero and numero.isdigit() else None
    _propio[instancia] = (time.monotonic() + (600 if numero else 60), numero)
    return numero


def mismo_numero(a: Optional[str], b: Optional[str]) -> bool:
    """¿Es el mismo número? Se comparan los últimos 10 dígitos (521… y 52… son el mismo celular). Función pura."""
    if not a or not b or a.startswith("lid:") or b.startswith("lid:"):
        return False
    da, db = "".join(c for c in a if c.isdigit()), "".join(c for c in b if c.isdigit())
    return len(da) >= 10 and len(db) >= 10 and da[-10:] == db[-10:]


def es_su_propio_chat(instancia: str, telefono: Optional[str]) -> bool:
    """¿Ese chat es el de la dueña consigo misma ("Tú")? Nunca es un cliente: no se lee como pedido."""
    return mismo_numero(telefono, numero_propio(instancia))


def es_imagen(msg: dict) -> bool:
    """¿El mensaje trae una imagen (foto, o imagen mandada como documento)?"""
    contenido = msg.get("message") or {}
    if "imageMessage" in contenido:
        return True
    documento = contenido.get("documentMessage") or (contenido.get("documentWithCaptionMessage") or {}).get("message", {}).get("documentMessage") or {}
    return str(documento.get("mimetype") or "").startswith("image/")


# --- Leer la foto: solo lo del día ---

class MenuDelDia(BaseModel):
    es_menu: bool = Field(description="true si la imagen es el menú del día de la cocina; false si es otra cosa")
    guisados: List[str] = Field(description="Los guisados o platos fuertes del día (los que se eligen en la comida corrida), como se leen")
    sopa: Optional[str] = Field(description="La sopa del día, que NO es el consomé (ej. 'Sopa de lentejas'); null si no aparece")
    agua: Optional[str] = Field(description="El agua del día (ej. 'Agua de jamaica'); null si no aparece")


INSTRUCCIONES = """
Lees la imagen del menú del día de una cocina económica mexicana (la hace la dueña en Canva cada día).
De ahí SOLO necesitas lo que cambia cada día:
- "guisados": los guisados o platos fuertes del día, los que el cliente elige en la comida corrida. Escribe el nombre
  como aparece, con mayúscula inicial, sin precio. Si trae acompañamiento propio en el nombre, déjalo ("Empanadas de
  pollo con ensalada y papas fritas").
- "sopa": la sopa del día. El consomé NO es la sopa del día (va todos los días): no lo pongas.
- "agua": el agua del día ("Agua de jamaica").
NO pongas: consomé, arroz, espagueti, frijoles, tortillas, precios, ni los platillos de la carta (lo que se vende
siempre aparte: pechuga asada, chilaquiles, tacos, enchiladas, etc., normalmente en una lista con precio cada uno).
Si la imagen no es el menú del día (una foto cualquiera, un recibo, una captura), es_menu=false y lo demás vacío.
Nunca inventes: solo lo que se lee en la imagen. Corrige faltas de ortografía obvias ("Sopa d municion" → "Sopa de
munición") pero respeta el nombre que usa la cocina.
""".strip()


def leer_lo_del_dia(imagen: bytes, mime: str) -> MenuDelDia:
    partes = [types.Part.from_bytes(data=imagen, mime_type=mime),
              types.Part.from_text(text="Este es el menú de hoy. Dime los guisados, la sopa y el agua del día.")]
    leido = ai_service._generar([types.Content(role="user", parts=partes)], INSTRUCCIONES, esquema=MenuDelDia, temperatura=0.1)
    return limpiar(leido)


def _limpio(texto: Optional[str]) -> str:
    t = " ".join((texto or "").split()).strip(" .-•*")
    return t[:1].upper() + t[1:]


def es_consome(nombre: Optional[str]) -> bool:
    return "consom" in menu_foto._nombre_parejo(nombre)


_SIN_PESO = {"de", "d", "del", "la", "el", "los", "las", "con", "en", "y", "a", "al", "sopa", "agua", "aguas"}


def mismo_nombre(a: Optional[str], b: Optional[str]) -> bool:
    """¿Es el mismo platillo aunque esté escrito distinto? "Sopa d municion" = "Sopa de munición"; "Lentejas" =
    "Sopa de lentejas"; "Agua de guayaba" = "Guayaba". Los guisados además con `menu_foto.mismo_guisado`. Función pura."""
    pa = [w for w in menu_foto._palabras(a) if w not in _SIN_PESO]
    pb = [w for w in menu_foto._palabras(b) if w not in _SIN_PESO]
    return (bool(pa) and sorted(pa) == sorted(pb)) or menu_foto.mismo_guisado(a, b)


def limpiar(leido: MenuDelDia) -> MenuDelDia:
    """Sin repetidos, sin vacíos y sin el consomé como sopa del día. Función pura."""
    guisados: list[str] = []
    for g in leido.guisados:
        g = _limpio(g)
        if g and not any(menu_foto.mismo_guisado(g, otro) for otro in guisados):
            guisados.append(g)
    sopa = _limpio(leido.sopa) or None
    if sopa and es_consome(sopa):
        sopa = None
    return MenuDelDia(es_menu=leido.es_menu, guisados=guisados, sopa=sopa, agua=_limpio(leido.agua) or None)


def se_puede_cargar(leido: MenuDelDia) -> Optional[str]:
    """None si se puede cargar; si no, por qué no. Función pura."""
    if not leido.es_menu:
        return "no parece el menú del día"
    if not leido.guisados:
        return "no se encontraron guisados"
    if len(leido.guisados) > MAX_GUISADOS:
        return f"trae {len(leido.guisados)} guisados (¿es la carta?)"
    return None


# --- Guardar: lo mismo que "Lo que cambia hoy" del panel ---

def cambia_cada_dia(p: dict) -> bool:
    """Lo que cambia cada día: guisados, agua y sopa del día (no el consomé). Lo demás del menú es fijo. Función pura."""
    categoria = (p.get("categoria") or "").upper()
    return categoria in ("GUISADO", "BEBIDA_DIA") or (categoria == "SOPA" and not es_consome(p.get("nombre")))


def cambiar_lo_del_dia(restaurante_id: str, fecha: str, guisados: list[str], sopa: Optional[str], agua: Optional[str],
                       simular: bool = False) -> dict:
    """Deja el menú de `fecha` con esos guisados, sopa y agua. Lo fijo sale de lo que ya hay ese día o, si está vacío,
    del último día con menú. Lo de ese día que ya no va se quita, salvo que ya tenga pedidos. Sopa o agua sin leer =
    se quedan las que había. `simular`: no escribe nada, solo dice qué haría."""
    estaciones = menu_foto._estaciones(restaurante_id)
    plancha = next((e["id"] for e in estaciones if e["nombre"].strip().lower() == menu_foto.PLANCHA.lower()), None)
    platillos = supabase.table("platillos").select("id, nombre, categoria, estacion_id, del_dia") \
        .eq("restaurante_id", restaurante_id).execute().data or []
    del_dia = {p["id"]: p for p in platillos if p.get("del_dia") is not False}
    hoy = supabase.table("menu_dia").select("id, platillo_id, porciones_vendidas") \
        .eq("restaurante_id", restaurante_id).eq("fecha", fecha).execute().data or []
    en_hoy = {f["platillo_id"]: f for f in hoy}
    habia_menu = any(p in del_dia and (del_dia[p].get("categoria") or "").upper() == "GUISADO" for p in en_hoy)

    # 1. De dónde sale lo fijo
    base = list(en_hoy)
    if not base:
        anterior = supabase.table("menu_dia").select("fecha").eq("restaurante_id", restaurante_id).lt("fecha", fecha) \
            .order("fecha", desc=True).limit(1).execute().data or []
        if anterior:
            filas = supabase.table("menu_dia").select("platillo_id").eq("restaurante_id", restaurante_id) \
                .eq("fecha", anterior[0]["fecha"]).execute().data or []
            base = [f["platillo_id"] for f in filas]
    de_la_base = [del_dia[i] for i in base if i in del_dia]
    quiero = {p["id"] for p in de_la_base if not cambia_cada_dia(p)}

    nuevos: list[str] = []
    a_plancha: list[str] = []

    def de_esa_categoria(p: dict, categoria: str) -> bool:
        return (p.get("categoria") or "").upper() == categoria and (categoria != "SOPA" or not es_consome(p.get("nombre")))

    def asegurar(nombre: str, categoria: str) -> str:
        # Primero lo que ya va ese día (escrito de otra forma es el mismo); luego el mismo nombre exacto; luego parecido
        ya = next((del_dia[i] for i in en_hoy if i in del_dia and de_esa_categoria(del_dia[i], categoria)
                   and mismo_nombre(del_dia[i]["nombre"], nombre)), None)
        ya = ya or next((p for p in del_dia.values() if de_esa_categoria(p, categoria)
                         and menu_foto._nombre_parejo(p["nombre"]) == menu_foto._nombre_parejo(nombre)), None)
        ya = ya or next((p for p in del_dia.values() if de_esa_categoria(p, categoria) and mismo_nombre(p["nombre"], nombre)), None)
        de_plancha = categoria == "GUISADO" and plancha and menu_foto.es_de_plancha(nombre)
        if ya:
            if de_plancha and ya.get("estacion_id") != plancha:
                a_plancha.append(ya["nombre"])
                if not simular:
                    supabase.table("platillos").update({"estacion_id": plancha}).eq("id", ya["id"]).execute()
            return ya["id"]
        nuevos.append(nombre)
        if simular:
            return f"nuevo:{nombre}"
        fila = supabase.table("platillos").insert({
            "restaurante_id": restaurante_id, "estacion_id": menu_foto.estacion_para(categoria, estaciones, nombre),
            "nombre": nombre, "categoria": categoria, "precio": 0, "vendible_solo": False, "del_dia": True,
        }).execute().data[0]
        del_dia[fila["id"]] = {**fila, "categoria": categoria}
        return fila["id"]

    # 2. Lo de hoy
    for g in guisados:
        quiero.add(asegurar(g, "GUISADO"))
    for nombre, categoria in ((sopa, "SOPA"), (agua, "BEBIDA_DIA")):
        if nombre:
            quiero.add(asegurar(nombre, categoria))
        else:
            quiero.update(p["id"] for p in de_la_base if (p.get("categoria") or "").upper() == categoria and cambia_cada_dia(p))

    # 3. Fuera lo de ese día que ya no va (lo que ya tiene pedidos se queda)
    sobran = [f for f in hoy if f["platillo_id"] not in quiero and f["platillo_id"] in del_dia and cambia_cada_dia(del_dia[f["platillo_id"]])]
    con_pedidos = [del_dia[f["platillo_id"]]["nombre"] for f in sobran if (f.get("porciones_vendidas") or 0) > 0]
    quitar = [f["id"] for f in sobran if not (f.get("porciones_vendidas") or 0) > 0]
    if quitar and not simular:
        supabase.table("menu_dia").delete().in_("id", quitar).execute()
    # 4. Lo que falta
    faltan = [{"restaurante_id": restaurante_id, "fecha": fecha, "platillo_id": i, "porciones_totales": None}
              for i in quiero if i not in en_hoy]
    if faltan and not simular:
        supabase.table("menu_dia").insert(faltan).execute()
    nombre_de = lambda i: del_dia[i]["nombre"] if i in del_dia else i.removeprefix("nuevo:")  # noqa: E731
    return {
        "habia_menu": habia_menu, "agregados": [nombre_de(f["platillo_id"]) for f in faltan],
        "quitados": [nombre_de(f["platillo_id"]) for f in sobran if f["id"] in quitar],
        "platillos_nuevos": nuevos, "pasados_a_plancha": a_plancha, "se_quedaron_con_pedidos": con_pedidos,
    }


def fecha_de_hoy(restaurante_id: str) -> str:
    zona = pedidos.datos_restaurante(restaurante_id).get("zona_horaria") or "America/Mexico_City"
    return datetime.now(ZoneInfo(zona)).date().isoformat()


def cargar_desde_la_foto(cuenta: CuentaWhatsApp, mensaje_id: str) -> Optional[dict]:
    """Baja la foto, lee lo del día y lo guarda en el menú de hoy. None si no se cargó (queda en el registro por qué)."""
    archivo = descargar_media(cuenta, mensaje_id)
    if not archivo:
        logger.warning("Menú desde su chat: no se pudo bajar la foto %s", mensaje_id)
        return None
    imagen, mime = archivo
    if not mime.startswith("image/"):
        mime = "image/jpeg"
    try:
        leido = leer_lo_del_dia(imagen, mime)
    except Exception as e:  # noqa: BLE001
        logger.error("Menú desde su chat: la IA no pudo leer la foto: %s", e)
        return None
    porque_no = se_puede_cargar(leido)
    if porque_no:
        logger.info("Menú desde su chat: foto sin cargar (%s): %s", porque_no, leido.model_dump())
        return None
    fecha = fecha_de_hoy(cuenta.restaurante_id)
    hecho = cambiar_lo_del_dia(cuenta.restaurante_id, fecha, leido.guisados, leido.sopa, leido.agua)
    logger.info("Menú desde su chat: menú del %s cargado: guisados %s, sopa %s, agua %s (%s)",
                fecha, leido.guisados, leido.sopa or "(la de siempre)", leido.agua or "(la de siempre)", hecho)
    return {**hecho, "guisados": leido.guisados, "sopa": leido.sopa, "agua": leido.agua}
