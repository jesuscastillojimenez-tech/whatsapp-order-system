"""Cotizar y crear pedidos siempre a través de las funciones de la base de datos."""
import logging
import re
import threading
from collections import Counter
from datetime import datetime, time
from typing import Iterable, Optional
from zoneinfo import ZoneInfo

from app.services.database import supabase
from app.services.perfil_cliente import clave as _clave_lugar

logger = logging.getLogger(__name__)

PATRON_ERROR_SQL = re.compile(r"'message':\s*'([^']+)'")

# Lo que se cocina: guisados del día y platillos a la carta. Todo lo demás (sopa, arroz/espagueti, agua,
# guarniciones y cualquier cosa que diga "extra") se arma en empaque y no aparece en la pantalla de cocina.
CATEGORIAS_DE_COCINA = {"GUISADO", "CARTA"}
# "Sopa extra", y también las órdenes sueltas de acompañamiento aunque estén en la carta: "Orden de sopa, consomé, arroz
# o espagueti", "Pieza de aguacate", "Orden de papas a la francesa"… Eso lo arma empaque, no la cocina ni la plancha.
_PATRON_EXTRA = re.compile(
    r"\bextras?\b|^\s*(orden|pieza|porci[oó]n|media orden)\s+de\s+(sopa|consom|arroz|espag|frijol|papa|aguacate|huevo"
    r"|pl[aá]tano|verdura|tortilla|ensalada|agua)"
    # Tampoco se cocina lo que no es comida aunque esté en la carta ("Cubiertos" $5, desechables, servilletas, bolsas)
    r"|^\s*(cubiertos?|desechables?|servilletas?|bolsas?|popotes?)\b"
    # El consomé (o la sopa) que se vende por litro o medio litro se sirve de la olla: lo arma empaque
    r"|\blitros?\b", re.IGNORECASE)
# Un pedido LISTO sí se puede cambiar si nada de lo suyo se pidió a cocina (ver `se_puede_cambiar`)
ESTADOS_QUE_NO_CAMBIAN = {"ENTREGADO", "CANCELADO"}
# Cada platillo que se cocina: PENDIENTE (falta pedirlo a cocina) → PEDIDO (la dueña tocó "Ya lo pedí") → LISTO (empacado)
_AVANCE_EN_COCINA = {"PENDIENTE": 0, "PEDIDO": 1, "LISTO": 2}


def va_a_cocina(categoria: Optional[str], nombre: Optional[str]) -> bool:
    return (categoria or "").upper() in CATEGORIAS_DE_COCINA and not es_extra(nombre)


class PedidoInvalido(Exception):
    """Error de negocio que se le puede mostrar al cliente (ej. 'Ya no alcanzan las porciones de mole')."""


def _mensaje_legible(error: Exception) -> str:
    texto = getattr(error, "message", None) or str(error)
    coincidencia = PATRON_ERROR_SQL.search(texto)
    return coincidencia.group(1) if coincidencia else texto


# Nombre y zona horaria casi nunca cambian y se piden en cada mensaje y en cada lectura: se recuerdan 5 minutos
RESTAURANTE_SEGUNDOS = 300.0
_restaurantes: dict[str, tuple[float, dict]] = {}


def datos_restaurante(restaurante_id: str) -> dict:
    import time as _time
    guardado = _restaurantes.get(restaurante_id)
    if guardado and _time.monotonic() - guardado[0] < RESTAURANTE_SEGUNDOS:
        return dict(guardado[1])
    res = (
        supabase.table("restaurantes")
        .select("id, nombre, zona_horaria")
        .eq("id", restaurante_id)
        .limit(1)
        .execute()
    )
    if not res.data:
        raise LookupError(f"Restaurante {restaurante_id} no existe")
    _restaurantes[restaurante_id] = (_time.monotonic(), dict(res.data[0]))
    return res.data[0]


def ahora_local(zona_horaria: str) -> datetime:
    return datetime.now(ZoneInfo(zona_horaria or "America/Mexico_City"))


def hora_a_timestamp(hora_hhmm: Optional[str], zona_horaria: str) -> Optional[str]:
    """'14:00' -> '2026-10-24T14:00:00-06:00' (hoy, en la zona del negocio)."""
    if not hora_hhmm:
        return None
    coincidencia = re.match(r"^\s*(\d{1,2})(?::(\d{2}))?\s*$", hora_hhmm)
    if not coincidencia:
        return None
    hora, minuto = int(coincidencia.group(1)), int(coincidencia.group(2) or 0)
    if hora > 23 or minuto > 59:
        return None
    hoy = ahora_local(zona_horaria)
    return datetime.combine(hoy.date(), time(hora, minuto), tzinfo=hoy.tzinfo).isoformat()


def es_extra(nombre: Optional[str]) -> bool:
    return bool(_PATRON_EXTRA.search(nombre or ""))


def catalogo_del_dia(restaurante_id: str) -> dict:
    res = supabase.rpc("catalogo_del_dia", {"p_restaurante_id": restaurante_id}).execute()
    catalogo = res.data or {"platillos": [], "paquetes": [], "sedes": [], "modificadores": []}
    # Lo que dice "extra" ("Agua extra", "Sopa extra") se vende aparte: nunca es una opción de los tiempos de la
    # comida corrida, aunque en el menú tenga la misma categoría que el guisado.
    for paquete in catalogo.get("paquetes") or []:
        for tiempo in paquete.get("tiempos") or []:
            tiempo["opciones"] = [o for o in tiempo.get("opciones") or [] if not es_extra(o.get("nombre"))]
    return catalogo


def nombre_de_lugar(texto: Optional[str]) -> Optional[str]:
    """Limpia el lugar que dijo el cliente ('  despacho 5 familiar.' -> 'Despacho 5 familiar')."""
    nombre = " ".join((texto or "").split()).strip(" .,-")[:80]
    return nombre[:1].upper() + nombre[1:] if _clave_lugar(nombre) else None


def claves_del_lugar(nombre: Optional[str]) -> set[str]:
    """Cómo se puede decir un lugar: su nombre, su nombre sin apodos y cada apodo entre paréntesis.

    "LMN - Foro Verde - Local 14 (QRS)" se reconoce como "LMN - Foro Verde - Local 14" y como "QRS".
    Varios apodos van separados por coma: "Notaría - Torre Laguna (Notaría, Laguna)".
    """
    nombre = nombre or ""
    apodos = [a for grupo in re.findall(r"\(([^)]*)\)", nombre) for a in grupo.split(",")]
    sin_apodos = re.sub(r"\([^)]*\)", " ", nombre)
    return {c for c in (_clave_lugar(nombre), _clave_lugar(sin_apodos), *(_clave_lugar(a) for a in apodos)) if c}


def lugar_de_entrega(sedes: list[dict], sede_id: Optional[str], texto: Optional[str]) -> Optional[dict]:
    """El lugar de la lista (activo) que pidió el cliente, aunque lo escriba distinto. None si no está en la lista.

    El bot nunca da de alta lugares: la lista la decide la dueña en el panel.
    """
    conocida = next((s for s in sedes if s["id"] == sede_id), None)
    if conocida:
        return conocida
    clave = _clave_lugar(texto)
    if not clave:
        return None
    return next((s for s in sedes if clave in claves_del_lugar(s["nombre"])), None)


_LUGARES_VAGOS = {"oficina", "la oficina", "trabajo", "el trabajo", "aqui", "aquí", "casa", "mi casa", "donde siempre",
                  "lo de siempre", "el mismo lugar", "mismo lugar", "aca", "acá"}


def asegurar_lugar(restaurante_id: str, texto: Optional[str]) -> Optional[dict]:
    """Modo cuaderno: el lugar que dijo el cliente entra solo a la lista (o se reactiva si ya existía).

    Devuelve {"id", "nombre", "nuevo": bool} o None si el texto no es un lugar concreto ("la oficina", "aquí").
    """
    nombre = nombre_de_lugar(texto)
    if not nombre or nombre.lower() in _LUGARES_VAGOS or len(_clave_lugar(nombre)) < 3:
        return None
    todos = supabase.table("sedes_entrega").select("id, nombre, activa").eq("restaurante_id", restaurante_id).execute().data or []
    existente = next((s for s in todos if _clave_lugar(nombre) in claves_del_lugar(s["nombre"]) and s["nombre"] != LUGAR_POR_CONFIRMAR), None)
    if existente:
        if not existente.get("activa"):
            supabase.table("sedes_entrega").update({"activa": True}).eq("id", existente["id"]).execute()
        return {"id": existente["id"], "nombre": existente["nombre"], "nuevo": False}
    nueva = supabase.table("sedes_entrega").insert({"restaurante_id": restaurante_id, "nombre": nombre, "activa": True}).execute()
    logger.info("Lugar nuevo dado de alta por el cuaderno: %s", nombre)
    return {"id": nueva.data[0]["id"], "nombre": nombre, "nuevo": True}


def cotizar(restaurante_id: str, items: list[dict], paquetes: list[dict]) -> dict:
    try:
        res = supabase.rpc(
            "cotizar_pedido",
            {"p_restaurante_id": restaurante_id, "p_items": items, "p_paquetes": paquetes},
        ).execute()
    except Exception as e:
        raise PedidoInvalido(_mensaje_legible(e)) from e
    return res.data


def crear(
    restaurante_id: str,
    sede_id: str,
    telefono: Optional[str],
    nombre: Optional[str],
    items: list[dict],
    paquetes: list[dict],
    hora_programada: Optional[str] = None,
    metodo_pago: Optional[str] = None,
    canal: str = "WHATSAPP",
    notas: Optional[str] = None,
) -> dict:
    """Devuelve {"pedido_id", "folio", "total", "lineas"}."""
    try:
        res = supabase.rpc(
            "crear_pedido_transaccional",
            {
                "p_restaurante_id": restaurante_id,
                "p_sede_id": sede_id,
                "p_cliente_telefono": telefono,
                "p_cliente_nombre": nombre,
                "p_metodo_pago": metodo_pago or "Efectivo",
                "p_hora_entrega_programada": hora_programada,
                "p_items": items,
                "p_paquetes": paquetes,
                "p_canal": canal,
                "p_notas": notas,
            },
        ).execute()
    except Exception as e:
        raise PedidoInvalido(_mensaje_legible(e)) from e
    _separar_cocina_y_empaque(res.data["pedido_id"])
    return res.data


def _items_con_platillo(pedido_id: str) -> list[dict]:
    return (
        supabase.table("items_pedido")
        .select("id, cantidad, estado_preparacion, platillo_id, pedido_paquete_id, platillos(nombre, categoria, del_dia)")
        .eq("pedido_id", pedido_id)
        .execute()
        .data
        or []
    )


def _separar_cocina_y_empaque(pedido_id: str) -> None:
    """Lo que viene DENTRO de una comida del día y no se cocina (su sopa, su arroz, su agua) queda listo desde el
    inicio: no sale en cocina y se empaca junto con el guisado, que es lo que se tacha.

    Los extras SUELTOS (una sopa extra, cubiertos, huevo o plátano, una orden de arroz) ya NO nacen listos (23/11): en
    Empaque llevan su propia palomita, igual que una comida, y un pedido de puros extras no nace "empacado". No salen
    en Comandas porque no son de cocina (`va_a_cocina`), sin importar su estado.

    Si falla no se pierde el pedido: solo saldría completo en cocina, como antes.
    """
    try:
        de_empaque = [
            i["id"] for i in _items_con_platillo(pedido_id)
            if i.get("pedido_paquete_id")
            and not va_a_cocina((i.get("platillos") or {}).get("categoria"), (i.get("platillos") or {}).get("nombre"))
        ]
        if de_empaque:
            supabase.table("items_pedido").update({"estado_preparacion": "LISTO"}).in_("id", de_empaque).execute()
    except Exception as e:  # noqa: BLE001
        logger.error("No se pudo separar cocina y empaque del pedido %s: %s", pedido_id, e)


def se_puede_cambiar(pedido_id: str) -> bool:
    """True mientras nada de este pedido se haya pedido a cocina y no esté entregado ni cancelado.

    En cuanto un platillo que se cocina deja de estar PENDIENTE (ya se pidió a cocina o ya está empacado) el pedido no
    se rehace. Un pedido sin nada que cocinar (solo extras) nace con todo LISTO y SÍ se puede cambiar: antes el bot ya
    no lo tocaba y lo que el cliente pedía después se perdía (pedido #39 del 18/11).
    """
    fila = supabase.table("pedidos").select("estado").eq("id", pedido_id).limit(1).execute().data
    if not fila or fila[0]["estado"] in ESTADOS_QUE_NO_CAMBIAN:
        return False
    for i in _items_con_platillo(pedido_id):
        p = i.get("platillos") or {}
        if va_a_cocina(p.get("categoria"), p.get("nombre")) and (i.get("estado_preparacion") or "PENDIENTE") != "PENDIENTE":
            return False
    return True


def cancelar(restaurante_id: str, pedido_id: str) -> bool:
    """Cancela el pedido y regresa sus porciones al menú del día. False si ya no se podía cancelar."""
    fila = (
        supabase.table("pedidos").select("estado, fecha_operacion")
        .eq("id", pedido_id).eq("restaurante_id", restaurante_id).limit(1).execute().data
    )
    if not fila or fila[0]["estado"] in ("ENTREGADO", "CANCELADO"):
        return False
    supabase.table("pedidos").update({"estado": "CANCELADO"}).eq("id", pedido_id).eq("restaurante_id", restaurante_id).execute()
    regresar: dict[str, int] = {}
    for i in _items_con_platillo(pedido_id):
        if (i.get("platillos") or {}).get("del_dia"):
            regresar[i["platillo_id"]] = regresar.get(i["platillo_id"], 0) + int(i.get("cantidad") or 0)
    for platillo_id, cantidad in regresar.items():
        filas = (
            supabase.table("menu_dia").select("id, porciones_vendidas")
            .eq("restaurante_id", restaurante_id).eq("fecha", fila[0]["fecha_operacion"]).eq("platillo_id", platillo_id)
            .execute().data or []
        )
        for f in filas:
            nuevo = max(0, int(f.get("porciones_vendidas") or 0) - cantidad)
            supabase.table("menu_dia").update({"porciones_vendidas": nuevo}).eq("id", f["id"]).execute()
    return True


LUGAR_POR_CONFIRMAR = "⚠ Lugar por confirmar"


_candado_lugar_interno = threading.Lock()


def lugar_por_confirmar(restaurante_id: str) -> dict:
    """Lugar interno para anotar pedidos sin lugar claro. Está INACTIVO: no sale en listas ni se le ofrece a nadie.

    Con candado: varias lecturas a la vez (hasta 3) creaban cada una su propio lugar interno.
    """
    with _candado_lugar_interno:
        res = (
            supabase.table("sedes_entrega").select("id, nombre")
            .eq("restaurante_id", restaurante_id).eq("nombre", LUGAR_POR_CONFIRMAR).limit(1).execute().data
        )
        if res:
            return res[0]
        nueva = supabase.table("sedes_entrega").insert(
            {"restaurante_id": restaurante_id, "nombre": LUGAR_POR_CONFIRMAR, "activa": False}
        ).execute()
        return {"id": nueva.data[0]["id"], "nombre": LUGAR_POR_CONFIRMAR}


def _epoch(ts) -> Optional[float]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# --- Qué lleva un pedido: sus renglones, su firma (¿es la misma comida?) y qué cambió ---

# Lo que el cliente pidió EN VEZ del arroz o el espagueti ("Con frijoles en vez de arroz"). Cambia lo que se prepara,
# así que cuenta para saber si el pedido es el mismo. Hoy solo viene en la nota del renglón.
_EN_VEZ_DE_GUARNICION = re.compile(r"\ben\s+(?:vez|lugar)\s+de(?:l)?\s+(?:el\s+|la\s+)?(?:arroz|espag\w*|pasta|guarnici\w*)", re.IGNORECASE)
_GUARNICIONES_CONOCIDAS = (("frijol", "frijoles"), ("ensalad", "ensalada"), ("verdur", "verduras"))
_GUARNICION_DE_SIEMPRE = re.compile(r"^(arroz|espag|pasta)")
_SIN_PESO_EN_GUARNICION = {"con", "pide", "pidio", "quiere", "lleva", "va", "que", "sea", "le", "se", "de", "la", "el", "los",
                           "las", "un", "una", "unos", "unas", "su", "sus", "por", "favor", "cambiar", "cambia", "cambio",
                           "solo", "y", "o", "para", "a", "al"}


def guarnicion_cambiada(notas: Optional[str]) -> Optional[str]:
    """Con qué va el platillo en vez de arroz o espagueti, leído de la nota del renglón: "Con frijoles en vez de arroz" →
    "frijoles"; "Pide ensalada en lugar del espagueti" → "ensalada". None si la nota no dice ningún cambio.

    Solo cuenta la frase con "en vez de" / "en lugar de": un "con frijoles" a secas puede ser un extra, y "arroz en
    lugar de consomé" cambia la sopa, no la guarnición. Función pura.
    """
    for frase in re.split(r"[.;\n]", notas or ""):
        cambio = _EN_VEZ_DE_GUARNICION.search(frase)
        if not cambio:
            continue
        antes = _clave_lugar(frase[:cambio.start()])
        # La más cercana al "en vez de" ("sin crema, con ensalada en vez de arroz"); un "sin frijoles" no cuenta
        conocidas = [(antes.rfind(raiz), nombre) for raiz, nombre in _GUARNICIONES_CONOCIDAS
                     if raiz in antes and f"sin {raiz}" not in antes]
        if conocidas:
            return max(conocidas)[1]
        palabras = [w for w in antes.split() if w not in _SIN_PESO_EN_GUARNICION and not w.isdigit()]
        if palabras and not any(_GUARNICION_DE_SIEMPRE.match(w) for w in palabras):
            return palabras[0]  # Otra cosa ("papas en vez de arroz"). El espagueti o el arroz ya van en la opción elegida
    return None


def _renglon(tipo: str, fila: Optional[str], de_que: str, opciones: Iterable, cantidad, notas: Optional[str],
             partes: list[tuple[Optional[str], Optional[str], Optional[str]]], respaldo: Optional[str]) -> dict:
    """Un renglón del pedido: una comida corrida con sus opciones o un platillo suelto.

    `partes`: (categoría, nombre, estado de preparación) de cada platillo del renglón.
    - "clave": qué comida es (paquete + opciones, o platillo; más la guarnición cambiada). Dos renglones con la misma
      clave son la misma comida, vengan juntos ("2 iguales") o separados ("1 + 1").
    - "texto": cómo se le dice en un aviso: lo que se cocina y con qué va ("Pechuga en crema con arroz").
    - "estado": qué tan avanzado va su platillo de cocina (PENDIENTE, PEDIDO o LISTO); None si no lleva nada que cocinar.
    """
    guarnicion = guarnicion_cambiada(notas)
    cocina = [(nombre, estado) for categoria, nombre, estado in partes if nombre and va_a_cocina(categoria, nombre)]
    con_que = guarnicion or next((n.lower() for c, n, _ in partes if n and (c or "").upper() == "ARROZ"), None)
    texto = " y ".join(nombre for nombre, _ in cocina) or respaldo or "?"
    if cocina and con_que:
        texto = f"{texto} con {con_que}"
    estados = [estado or "PENDIENTE" for _, estado in cocina]
    return {
        "fila": fila, "tipo": tipo,
        "clave": (tipo, str(de_que), tuple(sorted(str(o) for o in opciones)), guarnicion or ""),
        "cantidad": int(cantidad or 0), "notas": notas or None, "texto": texto.replace(";", ","),
        "sopa": next((n.lower() for c, n, _ in partes if n and (c or "").upper() == "SOPA"), None),
        "estado": max(estados, key=lambda e: _AVANCE_EN_COCINA.get(e, 0)) if estados else None,
    }


def _categorias_del_catalogo(catalogo: Optional[dict]) -> tuple[dict, dict]:
    """({platillo: categoría}, {tiempo de la corrida: categoría}) del catálogo del día."""
    por_platillo = {str(p["id"]): p.get("categoria") for p in (catalogo or {}).get("platillos") or []}
    por_tiempo: dict[str, Optional[str]] = {}
    for paquete in (catalogo or {}).get("paquetes") or []:
        for tiempo in paquete.get("tiempos") or []:
            por_tiempo[str(tiempo["id"])] = tiempo.get("categoria")
            for opcion in tiempo.get("opciones") or []:
                por_platillo.setdefault(str(opcion["id"]), tiempo.get("categoria"))
    return por_platillo, por_tiempo


def _categoria_por_tiempo(nombre: Optional[str]) -> Optional[str]:
    """Sin catálogo a la mano: la categoría por cómo se llama el tiempo ("Guisado", "Sopa o consomé", "Arroz")."""
    clave = _clave_lugar(nombre)
    return next((categoria for raices, categoria in ((("guisado", "plato fuerte"), "GUISADO"), (("sopa", "consom"), "SOPA"),
                                                     (("arroz", "espag", "guarnic", "pasta"), "ARROZ"))
                 if any(r in clave for r in raices)), None)


def lineas_de_cotizacion(cotizacion: dict, catalogo: Optional[dict] = None) -> list[dict]:
    """Los renglones de una cotización, con la misma forma que `guardado()["lineas"]` (sin fila ni estado: no existen
    todavía). Con el `catalogo` del día el texto sale completo ("Chile relleno con arroz")."""
    por_platillo, por_tiempo = _categorias_del_catalogo(catalogo)
    lineas = []
    for l in cotizacion.get("lineas") or []:
        if l.get("tipo") == "PAQUETE":
            selecciones = l.get("selecciones") or []
            partes = [(por_tiempo.get(str(s.get("tiempo_id"))) or por_platillo.get(str(s.get("platillo_id")))
                       or _categoria_por_tiempo(s.get("tiempo")), s.get("nombre"), None) for s in selecciones]
            lineas.append(_renglon("PAQUETE", None, l.get("paquete_id"), [s.get("platillo_id") for s in selecciones],
                                   l.get("cantidad"), l.get("notas"), partes, l.get("nombre")))
        else:
            partes = [(por_platillo.get(str(l.get("platillo_id"))), l.get("nombre"), None)]
            lineas.append(_renglon("PLATILLO", None, l.get("platillo_id"), (), l.get("cantidad"), l.get("notas"), partes, l.get("nombre")))
    return lineas


def _firma(lineas: Iterable[dict]) -> str:
    """La comida del pedido SUMADA: cuántas de cada clave. "2 iguales" y "1 + 1" dan la misma firma."""
    cuenta: Counter = Counter()
    for l in lineas:
        cuenta[l["clave"]] += l["cantidad"]
    return repr(sorted((clave, n) for clave, n in cuenta.items() if n > 0))


def firma_de_cotizacion(cotizacion: dict) -> str:
    """Lo que se prepara (platillos, opciones de la corrida, cuántas de cada una y la guarnición cambiada), sin lugar,
    hora ni el resto de las notas, y sin importar cómo vengan agrupados los renglones."""
    return _firma(lineas_de_cotizacion(cotizacion))


def _notas_del_item(item: dict) -> Optional[str]:
    return (item.get("modificadores_json") or {}).get("notas") or None


def guardado(pedido_id: str) -> Optional[dict]:
    """El pedido tal como está en la base: su firma (para saber si la comida es la misma), sus datos de entrega (para
    corregirlos sin rehacerlo) y sus renglones ("lineas": fila, clave, cantidad, notas, texto y estado en cocina)."""
    p = (
        supabase.table("pedidos").select("sede_id, hora_entrega_programada, cliente_nombre, cliente_telefono, notas, created_at")
        .eq("id", pedido_id).limit(1).execute().data
    )
    if not p:
        return None
    paquetes = supabase.table("pedido_paquetes").select("id, paquete_id, cantidad, notas").eq("pedido_id", pedido_id).execute().data or []
    items = (
        supabase.table("items_pedido")
        .select("id, platillo_id, cantidad, pedido_paquete_id, estado_preparacion, modificadores_json, platillos(nombre, categoria)")
        .eq("pedido_id", pedido_id).execute().data or []
    )

    def parte(i: dict) -> tuple:
        platillo = i.get("platillos") or {}
        return platillo.get("categoria"), platillo.get("nombre"), i.get("estado_preparacion")

    lineas, del_paquete = [], {}
    for i in items:
        if i.get("pedido_paquete_id"):
            del_paquete.setdefault(i["pedido_paquete_id"], []).append(i)
        else:
            lineas.append(_renglon("PLATILLO", i.get("id"), i["platillo_id"], (), i["cantidad"], _notas_del_item(i),
                                   [parte(i)], (i.get("platillos") or {}).get("nombre")))
    for pp in paquetes:
        suyos = del_paquete.get(pp["id"], [])
        # La nota de la comida corrida se guarda en su renglón y repetida en cada uno de sus platillos
        notas = pp.get("notas") or next((_notas_del_item(i) for i in suyos if _notas_del_item(i)), None)
        nombre = next(((i.get("modificadores_json") or {}).get("paquete") for i in suyos if (i.get("modificadores_json") or {}).get("paquete")), None)
        lineas.append(_renglon("PAQUETE", pp["id"], pp["paquete_id"], [i["platillo_id"] for i in suyos], pp["cantidad"],
                               notas, [parte(i) for i in suyos], nombre or "Comida corrida"))
    return {**p[0], "firma": _firma(lineas), "hora_epoch": _epoch(p[0]["hora_entrega_programada"]), "lineas": lineas}


def diferencia(guardadas: Optional[list[dict]], nuevas: Optional[list[dict]]) -> str:
    """Qué se quita y qué se agrega entre los renglones guardados y los que ahora se leyeron, para el aviso:
    "quita 1 Chile relleno / agrega 1 Pechuga en crema con arroz". "" si es la misma comida. Nunca lleva ";" (el aviso va
    dentro de la línea "⚠ Revisar: …", que se separa con punto y coma). Función pura."""
    def contar(lineas: Optional[list[dict]]) -> tuple[Counter, dict]:
        cuenta, renglon = Counter(), {}
        for l in lineas or []:
            cuenta[l["clave"]] += int(l.get("cantidad") or 0)
            renglon.setdefault(l["clave"], l)
        return cuenta, renglon

    antes, de_antes = contar(guardadas)
    ahora, de_ahora = contar(nuevas)
    quita, agrega = antes - ahora, ahora - antes
    # Mismo platillo y guarnición de los dos lados: lo que cambió es la sopa, y entonces hay que decirla
    iguales = {de_antes[c]["texto"] for c in quita} & {de_ahora[c]["texto"] for c in agrega}

    def decir(cuenta: Counter, renglon: dict) -> str:
        return ", ".join(
            f"{n} {renglon[c]['texto']}" + (f" ({renglon[c].get('sopa') or 'sin sopa'})" if renglon[c]["texto"] in iguales else "")
            for c, n in cuenta.items())

    partes = [f"quita {decir(quita, de_antes)}" if quita else "", f"agrega {decir(agrega, de_ahora)}" if agrega else ""]
    return " / ".join(x for x in partes if x).replace(";", ",")


def actualizar_entrega(pedido_id: str, cambios: dict) -> None:
    """Corrige nombre, lugar, hora o avisos de un pedido sin rehacerlo (no cambia su número ni lo que se cocina)."""
    if cambios:
        supabase.table("pedidos").update(cambios).eq("id", pedido_id).execute()


# --- La nota de cada comida: qué lleva, para quién es, cómo la quiere ---

# Así empieza el aviso de comidas iguales que son de personas distintas y ya no se pueden separar (ya se pidieron)
VA_SEPARADO = "va separado"
_DICE_PARA_QUIEN = re.compile(r"(?:^|[.;\n(]\s*)(?:para|a nombre de)\s", re.IGNORECASE)
_DICE_QUE_LLEVA = re.compile(r"\blleva\b|solo el platillo", re.IGNORECASE)


def _pierde_datos(vieja: Optional[str], nueva: Optional[str]) -> bool:
    """¿La nota nueva ya no dice para quién es o qué lleva, y la guardada sí? Entonces la lectura salió más pobre y no
    se cambia: es preferible quedarse con lo que ya se sabía."""
    return any(p.search(vieja or "") and not p.search(nueva or "") for p in (_DICE_PARA_QUIEN, _DICE_QUE_LLEVA))


def notas_por_corregir(guardadas: Optional[list[dict]], nuevas: Optional[list[dict]]) -> tuple[list[dict], Optional[str]]:
    """Con la MISMA comida (misma firma), qué notas de renglón hay que corregir. Compara los renglones guardados
    (`guardado()["lineas"]`) con los que ahora se leyeron (`lineas_de_cotizacion`), comida por comida.

    Regresa (cambios, separado):
    - cambios: [{"tipo", "fila", "notas"}] para `corregir_notas`: renglones que siguen siendo los mismos y solo cambió
      su nota ("Lleva: consomé y espagueti" → "Lleva: lentejas y espagueti").
    - separado: el aviso "va separado: 1 Para Jorge. · 1 Para FBR." cuando lo guardado junta comidas ("2 ×") que ahora
      se leen en renglones distintos (son de personas distintas, o llevan cosas distintas): eso no se arregla cambiando
      una nota, hay que rehacer el pedido. None si no pasa.
    Nunca propone una nota que pierda el "Para …" o el "Lleva: …" que ya estaba. Función pura.
    """
    def por_clave(lineas: Optional[list[dict]]) -> dict:
        juntas: dict = {}
        for l in lineas or []:
            juntas.setdefault(l["clave"], []).append(l)
        return juntas

    def pareja(l: dict) -> str:
        return _clave_lugar(l.get("notas"))

    def unidades(lineas: list[dict]) -> Counter:
        return Counter(n for l in lineas for n in [pareja(l)] * max(1, int(l.get("cantidad") or 1)))

    antes, ahora = por_clave(guardadas), por_clave(nuevas)
    cambios: list[dict] = []
    separados: list[str] = []
    for clave, filas in antes.items():
        leidas = ahora.get(clave) or []
        if not leidas or unidades(filas) == unidades(leidas):
            continue
        if len(filas) == len(leidas) and sorted(l["cantidad"] for l in filas) == sorted(l["cantidad"] for l in leidas):
            # Los mismos renglones: los que ya dicen lo mismo se emparejan primero; a los demás se les cambia la nota
            libres = list(leidas)
            pendientes = []
            for f in filas:
                igual = next((l for l in libres if l["cantidad"] == f["cantidad"] and pareja(l) == pareja(f)), None)
                if igual is not None:
                    libres.remove(igual)
                else:
                    pendientes.append(f)
            for f in pendientes:
                nueva = next((l for l in libres if l["cantidad"] == f["cantidad"]), None)
                if nueva is None:
                    continue
                libres.remove(nueva)
                if f.get("fila") and not _pierde_datos(f.get("notas"), nueva.get("notas")):
                    cambios.append({"tipo": f["tipo"], "fila": f["fila"], "notas": nueva.get("notas")})
        elif len(leidas) > len(filas) and not any(_pierde_datos(f.get("notas"), l.get("notas")) for f in filas for l in leidas):
            separados.append(" · ".join(f"{l['cantidad']} {(l.get('notas') or 'sin nota').replace(';', ',').strip()}" for l in leidas))
    return cambios, (f"{VA_SEPARADO}: {' · '.join(separados)}" if separados else None)


def corregir_notas(cambios: list[dict]) -> None:
    """Cambia la nota de renglones de un pedido sin rehacerlo (no cambia su número, lo que se cocina ni en qué va). La
    nota de una comida corrida vive en su renglón y repetida en cada uno de sus platillos; la de un platillo suelto, en él."""
    for c in cambios:
        nota = (c.get("notas") or "").strip() or None
        if c.get("tipo") == "PAQUETE":
            supabase.table("pedido_paquetes").update({"notas": nota}).eq("id", c["fila"]).execute()
            items = supabase.table("items_pedido").select("id, modificadores_json").eq("pedido_paquete_id", c["fila"]).execute().data or []
        else:
            items = supabase.table("items_pedido").select("id, modificadores_json").eq("id", c["fila"]).execute().data or []
        for i in items:
            supabase.table("items_pedido").update(
                {"modificadores_json": {**(i.get("modificadores_json") or {}), "notas": nota}}).eq("id", i["id"]).execute()


def poner_nombre_al_cliente(restaurante_id: str, telefono: str, nombre: str) -> None:
    """El nombre de la ficha del cliente (pantalla Clientes), sin tocar sus pedidos."""
    supabase.table("clientes").update({"nombre": nombre}).eq("restaurante_id", restaurante_id).eq("telefono", telefono).execute()


def _del_chat_hoy(restaurante_id: str, telefono: str, hoy: str) -> list[dict]:
    """Pedidos de hoy (no cancelados) de este chat, del más nuevo al más viejo, con el nombre de su lugar."""
    return (
        supabase.table("pedidos").select("id, sede_id, notas, sedes_entrega(nombre)")
        .eq("restaurante_id", restaurante_id).eq("cliente_telefono", telefono).eq("fecha_operacion", hoy)
        .neq("estado", "CANCELADO").order("created_at", desc=True).execute().data or []
    )


def cuenta_de_lineas(lineas: Optional[Iterable[dict]]) -> Counter:
    """Cuántas comidas de cada clave llevan esos renglones (los de `guardado()` o los de `lineas_de_cotizacion`)."""
    cuenta: Counter = Counter()
    for l in lineas or []:
        cuenta[l["clave"]] += int(l.get("cantidad") or 0)
    return +cuenta


def anotados_hoy_en_el_chat(restaurante_id: str, telefono: str, hoy: str) -> list[dict]:
    """Los pedidos de hoy (no cancelados) de este chat con lo que lleva cada uno, del más nuevo al más viejo:
    [{"pedido_id", "created_at", "cuenta"}]. Sirve para no anotar dos veces lo que ya está en otro pedido del chat."""
    anotados = []
    for p in _del_chat_hoy(restaurante_id, telefono, hoy):
        g = guardado(p["id"])
        if g:
            anotados.append({"pedido_id": p["id"], "created_at": g.get("created_at"), "cuenta": cuenta_de_lineas(g.get("lineas"))})
    return anotados


def sede_de_hoy_del_chat(restaurante_id: str, telefono: str, hoy: str, excepto: Optional[str] = None) -> Optional[str]:
    """El lugar (id) de otro pedido de hoy del mismo chat, si ya tiene uno de verdad (no "por confirmar")."""
    for p in _del_chat_hoy(restaurante_id, telefono, hoy):
        if p["id"] != excepto and p.get("sede_id") and (p.get("sedes_entrega") or {}).get("nombre") != LUGAR_POR_CONFIRMAR:
            return p["sede_id"]
    return None


def sin_aviso_de_lugar(notas: Optional[str]) -> Optional[str]:
    """Quita de las notas lo del lugar ("no dijo el lugar", "lugar por confirmar: …") cuando ya se sabe."""
    if not notas:
        return None
    lineas = []
    for linea in notas.split("\n"):
        m = re.match(r"^(⚠\s*Revisar:|📋\s*Como siempre:)\s*(.*)$", linea)
        if not m:
            if linea.strip():
                lineas.append(linea.strip())
            continue
        resto = [s.strip() for s in m.group(2).split(";") if s.strip() and "lugar" not in s.lower()]
        if resto:
            lineas.append(f"{m.group(1)} {'; '.join(resto)}")
    return "\n".join(lineas) or None


def igualar_lugar_del_chat(restaurante_id: str, telefono: str, hoy: str, sede_id: str) -> int:
    """Varios pedidos del mismo chat van al mismo lugar: los de hoy que siguen "por confirmar" pasan a `sede_id`."""
    cambiados = 0
    for p in _del_chat_hoy(restaurante_id, telefono, hoy):
        if p["id"] and (p.get("sedes_entrega") or {}).get("nombre") == LUGAR_POR_CONFIRMAR:
            supabase.table("pedidos").update({"sede_id": sede_id, "notas": sin_aviso_de_lugar(p.get("notas"))}).eq("id", p["id"]).execute()
            cambiados += 1
    return cambiados


def es_lugar_por_confirmar(sede_id) -> bool:
    if not sede_id:
        return True
    fila = supabase.table("sedes_entrega").select("nombre").eq("id", sede_id).limit(1).execute().data
    return not fila or fila[0]["nombre"] == LUGAR_POR_CONFIRMAR


def fecha_de(pedido_id: str) -> Optional[str]:
    fila = supabase.table("pedidos").select("fecha_operacion").eq("id", pedido_id).limit(1).execute().data
    return str(fila[0]["fecha_operacion"]) if fila else None


def url_seguimiento(base: str, pedido_id: str) -> str:
    return f"{base.rstrip('/')}/pedido/{pedido_id}"


def resumen_texto(cotizacion: dict, sede: Optional[str], hora: Optional[str], metodo_pago: Optional[str]) -> str:
    """Resumen calculado por la base de datos (nunca por la IA)."""
    lineas = ["*Tu pedido:*"]
    for linea in cotizacion.get("lineas", []):
        lineas.append(f"• {linea['cantidad']}x {linea['nombre']} — ${float(linea['subtotal']):.2f}")
        if linea.get("tipo") == "PAQUETE" and linea.get("selecciones"):
            lineas.append("   " + " · ".join(s["nombre"] for s in linea["selecciones"]))
        extras = [m["nombre"] for m in linea.get("modificadores") or []]
        if extras:
            lineas.append("   + " + ", ".join(extras))
        if linea.get("notas"):
            lineas.append(f"   _{linea['notas']}_")
    if sede:
        lineas.append(f"📍 Entrega: {sede}")
    lineas.append(f"🕑 Hora: {hora}" if hora else "🕑 Lo antes posible")
    lineas.append(f"*Total: ${float(cotizacion['total']):.2f}* ({metodo_pago or 'Efectivo'})")
    return "\n".join(lineas)
