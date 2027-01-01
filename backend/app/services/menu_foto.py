"""Cargar el menú del día a partir de una foto (pizarrón, hoja o imagen que la fonda publica).

1. `leer_foto`: Gemini lee la imagen y devuelve platillos y la comida corrida. No guarda nada.
2. `aplicar`: la dueña revisa/corrige la lista en el panel y esto la guarda en la base de datos.
"""
import logging
import re
import unicodedata
from typing import List, Optional

from google.genai import types
from pydantic import BaseModel, Field

from app.services import ai_service
from app.services.database import supabase

logger = logging.getLogger(__name__)

# Categorías que entiende el sistema (deben coincidir con platillos.categoria y paquete_tiempos.categoria)
CATEGORIAS_DIA = ("SOPA", "ARROZ", "GUISADO", "GUARNICION", "BEBIDA_DIA", "POSTRE")
CATEGORIAS = CATEGORIAS_DIA + ("CARTA",)
NOMBRE_TIEMPO = {
    "SOPA": "Sopa", "ARROZ": "Arroz", "GUISADO": "Guisado",
    "GUARNICION": "Guarnición", "BEBIDA_DIA": "Agua", "POSTRE": "Postre",
}
# Tiempos que el cliente puede omitir (por ejemplo, "sin arroz")
# La sopa también es opcional: si el cliente no dice cuál y no tiene costumbre, no se le pone ninguna
TIEMPOS_OPCIONALES = {"SOPA", "ARROZ", "GUARNICION", "POSTRE"}


# --- Lo que devuelve Gemini (sin valores por defecto: Gemini no los admite) ---

class PlatilloLeido(BaseModel):
    nombre: str = Field(description="Nombre del platillo tal como se lee, con mayúscula inicial. Ej. 'Mole con pollo'")
    categoria: str = Field(description="SOPA | ARROZ | GUISADO | GUARNICION | BEBIDA_DIA | POSTRE | CARTA")
    precio: Optional[float] = Field(description="Precio si se vende suelto y aparece en la foto; null si no aparece")
    solo_en_corrida: bool = Field(description="true si solo se sirve dentro de la comida corrida (sopa, arroz, agua del día)")


class ComidaCorridaLeida(BaseModel):
    nombre: str = Field(description="Ej. 'Comida corrida'")
    precio: float
    incluye: List[str] = Field(description="Tiempos en orden, usando solo: SOPA, ARROZ, GUISADO, GUARNICION, BEBIDA_DIA, POSTRE")
    descripcion: Optional[str] = Field(description="Lo que incluye en palabras, ej. 'Sopa, arroz, guisado, agua y tortillas'")


class MenuLeido(BaseModel):
    platillos: List[PlatilloLeido]
    comida_corrida: Optional[ComidaCorridaLeida]
    dudas: Optional[str] = Field(description="Lo que no se pudo leer bien, en una frase corta; null si todo se leyó")


INSTRUCCIONES = """
Lees la foto del menú de una cocina económica mexicana (pizarrón, hoja impresa o imagen de redes sociales)
y lo conviertes en datos. Solo escribe lo que REALMENTE aparece en la foto; nunca inventes platillos ni precios.

Categorías:
- SOPA: sopas, caldos, consomés, cremas, pasta de primer tiempo (sopa de fideo, crema de elote).
- ARROZ: arroz, espagueti o pasta de segundo tiempo.
- GUISADO: platos fuertes (mole, bistec, chiles rellenos, milanesa, tinga...).
- GUARNICION: frijoles, ensalada, puré.
- BEBIDA_DIA: agua del día (jamaica, horchata, limón).
- POSTRE: gelatina, flan, arroz con leche.
- CARTA: lo que se vende siempre aparte (tacos, quesadillas, refrescos, tortas).

Comida corrida: si el menú muestra un paquete con precio fijo (ej. "Comida corrida $85: sopa, arroz, guisado y agua"),
llénalo en "comida_corrida" con sus tiempos en orden. Si no aparece, usa null.
Si un platillo se puede pedir solo con su propio precio, ponlo en "precio" y solo_en_corrida=false.
Las sopas, arroces y aguas del día casi siempre van solo en la corrida (solo_en_corrida=true, precio null) salvo que tengan precio propio.
No repitas platillos. Corrige faltas de ortografía obvias pero respeta el nombre que usa la fonda.
""".strip()


class FotoIlegible(Exception):
    pass


def normalizar(menu: MenuLeido) -> MenuLeido:
    vistos: set[str] = set()
    platillos: list[PlatilloLeido] = []
    for p in menu.platillos:
        nombre = " ".join(p.nombre.split()).strip(" .-")
        if not nombre or nombre.lower() in vistos:
            continue
        vistos.add(nombre.lower())
        categoria = p.categoria.strip().upper()
        if categoria not in CATEGORIAS:
            categoria = "GUISADO"
        precio = p.precio if p.precio is not None and p.precio >= 0 else None
        solo = p.solo_en_corrida and categoria != "CARTA"
        platillos.append(PlatilloLeido(nombre=nombre[:1].upper() + nombre[1:], categoria=categoria,
                                       precio=None if solo else precio, solo_en_corrida=solo))

    corrida = menu.comida_corrida
    if corrida:
        incluye = [c.strip().upper() for c in corrida.incluye if c.strip().upper() in CATEGORIAS_DIA]
        incluye = list(dict.fromkeys(incluye)) or ["SOPA", "GUISADO"]
        corrida = ComidaCorridaLeida(nombre=corrida.nombre.strip() or "Comida corrida", precio=max(0.0, corrida.precio),
                                     incluye=incluye, descripcion=corrida.descripcion)
    return MenuLeido(platillos=platillos, comida_corrida=corrida, dudas=menu.dudas)


def leer_foto(imagen: bytes, mime: str) -> MenuLeido:
    partes = [
        types.Part.from_bytes(data=imagen, mime_type=mime),
        types.Part.from_text(text="Este es el menú. Conviértelo en datos."),
    ]
    try:
        menu = ai_service._generar([types.Content(role="user", parts=partes)], INSTRUCCIONES, esquema=MenuLeido, temperatura=0.1)
    except Exception as e:
        logger.error("Gemini no pudo leer el menú: %s", e)
        raise FotoIlegible("No se pudo leer la foto. Intenta con una foto más clara y de frente.") from e
    menu = normalizar(menu)
    if not menu.platillos and not menu.comida_corrida:
        raise FotoIlegible("No encontré platillos en la foto. ¿Es la foto del menú?")
    return menu


# --- Guardar ---

PLANCHA = "Plancha"


# "Bistec" ya NO está en la lista (25/11): el "Bistec de cerdo en salsa pasilla con nopales" es un guisado de olla y
# salió del lado de Plancha. Un bistec que sí se haga en la plancha se manda con el botón 🔥 Plancha de Menú del día.
_DE_PLANCHA = re.compile(
    r"\b(chuletas?|asad[oa]s?|plancha|parrilla|empanizad[oa]s?|milanesas?|arrachera|cecina"
    r"|fajitas?|alambres?|hamburguesas?|dorad[oa]s?|empanadas?)\b")
# Lo que va en salsa, caldillo, adobo o mole es un guisado de olla aunque su nombre traiga una palabra de plancha
# ("Chuleta en salsa verde", "Milanesa en caldillo")
_DE_OLLA = re.compile(r"\ben\s+(salsa|caldillo|adobo|mole|pipian|chile|crema)\b|\b(guisad[oa]s?|entomatad[oa]s?|encacahuatad[oa]s?)\b")


def es_de_plancha(nombre: Optional[str]) -> bool:
    """¿Ese guisado se hace en la plancha, por cómo se llama? ("Chilaquiles verdes con chuleta", "Filete de pescado
    empanizado", "Pollo asado"). Regla de la dueña (20/11): esos guisados van solos del lado de Plancha, no en
    Guisados del día. Igual que `bloques.esDePlanchaPorNombre` en el panel. Función pura."""
    sin_acentos = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode().lower()
    return bool(_DE_PLANCHA.search(sin_acentos)) and not _DE_OLLA.search(sin_acentos)


def estacion_para(categoria: str, estaciones: list[dict], nombre: Optional[str] = None) -> Optional[str]:
    """La carta va a la Plancha, y también el guisado del día que se hace ahí por cómo se llama (`es_de_plancha`); lo
    demás (guisados del día, sopas...) a la estación de guisados."""
    plancha = next((e["id"] for e in estaciones if e["nombre"].strip().lower() == PLANCHA.lower()), None)
    guisados = next((e["id"] for e in estaciones if e["nombre"].strip().lower() != PLANCHA.lower()), None)
    if categoria == "CARTA" or (categoria == "GUISADO" and es_de_plancha(nombre)):
        return plancha or guisados
    return guisados or plancha


def _estaciones(restaurante_id: str) -> list[dict]:
    res = supabase.table("estaciones").select("id, nombre").eq("restaurante_id", restaurante_id).eq("activa", True).execute()
    if res.data:
        return res.data
    nueva = supabase.table("estaciones").insert({"restaurante_id": restaurante_id, "nombre": "Cocina"}).execute()
    return nueva.data


def _guardar_corrida(restaurante_id: str, corrida: ComidaCorridaLeida) -> str:
    """Crea la comida corrida o actualiza su precio, y agrega los tiempos que le falten. Devuelve qué hizo."""
    paquetes = supabase.table("paquetes").select("id, nombre").eq("restaurante_id", restaurante_id).execute().data or []
    mismo = next((p for p in paquetes if p["nombre"].strip().lower() == corrida.nombre.strip().lower()), None)
    paquete = mismo or (paquetes[0] if len(paquetes) == 1 else None)
    datos = {"precio": corrida.precio, "activo": True}
    if corrida.descripcion:
        datos["descripcion"] = corrida.descripcion

    if paquete:
        supabase.table("paquetes").update(datos).eq("id", paquete["id"]).execute()
        paquete_id, accion = paquete["id"], "actualizada"
    else:
        nuevo = supabase.table("paquetes").insert({"restaurante_id": restaurante_id, "nombre": corrida.nombre, **datos}).execute()
        paquete_id, accion = nuevo.data[0]["id"], "creada"

    # Solo se agregan tiempos que falten; nunca se borran (pedidos anteriores los usan)
    existentes = supabase.table("paquete_tiempos").select("categoria, orden").eq("paquete_id", paquete_id).execute().data or []
    tiene = {t["categoria"] for t in existentes}
    orden = max([t["orden"] for t in existentes], default=0)
    faltan = []
    for categoria in corrida.incluye:
        if categoria in tiene:
            continue
        orden += 1
        faltan.append({
            "paquete_id": paquete_id, "nombre": NOMBRE_TIEMPO[categoria], "categoria": categoria,
            "orden": orden, "obligatorio": categoria not in TIEMPOS_OPCIONALES,
        })
    if faltan:
        supabase.table("paquete_tiempos").insert(faltan).execute()
    return accion


def sin_la_carta_guardada(platillos: list[PlatilloLeido], actuales: list[dict]) -> tuple[list[PlatilloLeido], list[str]]:
    """Cargar un menú solo cambia lo del día: un platillo que YA está en la carta se deja exactamente como está
    (ni su precio, ni si hay, ni su tipo). Regresa (lo que sí se aplica, los nombres de la carta que no se tocaron).
    Un platillo de carta nuevo sí se da de alta."""
    carta = {p["nombre"].strip().lower() for p in actuales if p.get("del_dia") is False}
    aplica = [p for p in platillos if p.nombre.strip().lower() not in carta]
    return aplica, [p.nombre for p in platillos if p.nombre.strip().lower() in carta]


def _palabras(nombre: Optional[str]) -> list[str]:
    """Las palabras del nombre en minúsculas, sin acentos ni signos."""
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", nombre or "") if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9ñ ]", " ", sin_acentos.lower()).split()


def _nombre_parejo(nombre: Optional[str]) -> str:
    return " ".join(_palabras(nombre))


def mismo_guisado(a: Optional[str], b: Optional[str]) -> bool:
    """¿Los dos nombres son el MISMO guisado escrito de otra forma? El 24/11 el menú quedó con dos "Pollo estilo
    oriental…" (uno escrito a mano, "…orientalcon brocoli,zanahorias…", y otro de la foto, "… (pollo en cuadritos con
    brócoli…)"), dos longanizas ("con papas en salsa verde" / "en salsa verde con papas") y dos albóndigas (con y sin
    acento): la mitad de los pedidos quedó con un nombre y la mitad con el otro.

    Son el mismo si, sin acentos ni signos: llevan las mismas palabras (en cualquier orden) antes del paréntesis, o lo
    que va antes del paréntesis de uno es el principio del otro. Igual que `mismoGuisado` del panel. Función pura."""
    def base(n: Optional[str]) -> list[str]:
        return _palabras(re.split(r"[(,]", n or "")[0])

    pa, pb = base(a), base(b)
    if not pa or not pb:
        return False
    if sorted(pa) == sorted(pb):
        return True
    ja, jb, ta, tb = "".join(pa), "".join(pb), "".join(_palabras(a)), "".join(_palabras(b))
    return (len(ja) >= 8 and tb.startswith(ja)) or (len(jb) >= 8 and ta.startswith(jb))


def aplicar(restaurante_id: str, fecha: str, platillos: list[PlatilloLeido], corrida: Optional[ComidaCorridaLeida]) -> dict:
    """Guarda lo que la dueña revisó: crea o actualiza platillos del día y los pone en el menú de `fecha`.
    La carta que ya existe nunca se actualiza desde aquí (decisión de Jesús, 18/11): solo cambian los menús del día.
    Un guisado que YA está en el menú de ese día con otra redacción no se agrega otra vez (`mismo_guisado`)."""
    estaciones = _estaciones(restaurante_id)
    actuales = supabase.table("platillos").select("id, nombre, del_dia, categoria").eq("restaurante_id", restaurante_id).execute().data or []
    platillos, carta_sin_tocar = sin_la_carta_guardada(platillos, actuales)
    # Se reconoce un platillo aunque cambie un acento, una mayúscula o un espacio
    por_nombre = {_nombre_parejo(p["nombre"]): p["id"] for p in actuales}
    en_menu = {
        f["platillo_id"]
        for f in (supabase.table("menu_dia").select("platillo_id").eq("restaurante_id", restaurante_id).eq("fecha", fecha).execute().data or [])
    }
    guisados_de_ese_dia = [p for p in actuales if p["id"] in en_menu and (p.get("categoria") or "").upper() == "GUISADO"]

    nuevos = actualizados = agregados_al_dia = repetidos = 0
    for p in platillos:
        del_dia = p.categoria != "CARTA"
        datos = {
            "categoria": p.categoria,
            "del_dia": del_dia,
            "vendible_solo": not p.solo_en_corrida,
            "disponible": True,
        }
        if p.precio is not None:
            datos["precio"] = p.precio
        if p.categoria == "GUISADO":
            ya_va = next((g for g in guisados_de_ese_dia if mismo_guisado(g["nombre"], p.nombre)), None)
            if ya_va:
                # El mismo guisado ya está en el menú de ese día (quizá con pedidos): se queda ese, no se da de alta otro
                repetidos += 1
                continue
        platillo_id = por_nombre.get(_nombre_parejo(p.nombre))
        if platillo_id:
            supabase.table("platillos").update(datos).eq("id", platillo_id).execute()
            actualizados += 1
        else:
            fila = supabase.table("platillos").insert({
                "restaurante_id": restaurante_id, "estacion_id": estacion_para(p.categoria, estaciones, p.nombre), "nombre": p.nombre,
                "precio": p.precio or 0, **datos,
            }).execute()
            platillo_id = fila.data[0]["id"]
            por_nombre[_nombre_parejo(p.nombre)] = platillo_id
            nuevos += 1

        if del_dia and platillo_id not in en_menu:
            supabase.table("menu_dia").insert({
                "restaurante_id": restaurante_id, "fecha": fecha, "platillo_id": platillo_id,
                # Sin tope: con un tope puesto solo (antes 30), el guisado desaparecía del menú al llegar a esa cifra y
                # los pedidos siguientes ya no se podían anotar. El tope lo pone la dueña en Menú del día si lo quiere.
                "porciones_totales": None,
            }).execute()
            en_menu.add(platillo_id)
            agregados_al_dia += 1
            if p.categoria == "GUISADO":
                guisados_de_ese_dia.append({"id": platillo_id, "nombre": p.nombre, "categoria": "GUISADO"})

    corrida_accion = _guardar_corrida(restaurante_id, corrida) if corrida else None
    return {
        "platillos_nuevos": nuevos,
        "platillos_actualizados": actualizados,
        "agregados_al_menu": agregados_al_dia,
        "comida_corrida": corrida_accion,
        "carta_sin_tocar": len(carta_sin_tocar),
        "guisados_que_ya_estaban": repetidos,
    }


# --- Borrar ---

def _en_trozos(ids: list[str], tam: int = 100):
    for i in range(0, len(ids), tam):
        yield ids[i:i + tam]


def borrar_todo(restaurante_id: str) -> dict:
    """Borra todos los platillos (del día y de la carta) para volver a cargar el menú desde cero.

    Los platillos que ya aparecen en algún pedido no se pueden borrar sin romper ese pedido: esos se marcan
    como "se acabó" y se quitan de los menús donde no tienen ventas. La comida corrida se conserva (la siguiente
    foto actualiza su precio y tiempos).
    """
    ids = [p["id"] for p in (supabase.table("platillos").select("id").eq("restaurante_id", restaurante_id).execute().data or [])]
    usados: set[str] = set()
    for trozo in _en_trozos(ids):
        filas = supabase.table("items_pedido").select("platillo_id").in_("platillo_id", trozo).execute().data or []
        usados.update(f["platillo_id"] for f in filas)

    borrar = [i for i in ids if i not in usados]
    for trozo in _en_trozos(borrar):
        # menu_dia se borra solo (ON DELETE CASCADE)
        supabase.table("platillos").delete().eq("restaurante_id", restaurante_id).in_("id", trozo).execute()

    conservar = list(usados)
    for trozo in _en_trozos(conservar):
        supabase.table("platillos").update({"disponible": False}).eq("restaurante_id", restaurante_id).in_("id", trozo).execute()
        supabase.table("menu_dia").delete().eq("restaurante_id", restaurante_id).in_("platillo_id", trozo).eq("porciones_vendidas", 0).execute()

    logger.info("Menú borrado: %s platillos borrados, %s conservados por tener pedidos", len(borrar), len(conservar))
    return {"borrados": len(borrar), "conservados": len(conservar)}
