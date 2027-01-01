import asyncio

import pytest

from app.services import ai_service, bot, pedidos
from app.services.agrupador import AgrupadorMensajes
from app.services.conversaciones import Conversacion

CATALOGO = {
    "platillos": [
        {"id": "p-refresco", "nombre": "Refresco 600 ml", "precio": 25, "categoria": "BEBIDA"},
        {"id": "p-mole", "nombre": "Mole con pollo", "precio": 75, "categoria": "GUISADO"},
    ],
    "paquetes": [{
        "id": "pq-corrida", "nombre": "Comida corrida", "precio": 85,
        "tiempos": [
            {"id": "t-sopa", "nombre": "Sopa", "categoria": "SOPA", "opciones": [{"id": "p-fideo", "nombre": "Sopa de fideo"}]},
            {"id": "t-guisado", "nombre": "Guisado", "categoria": "GUISADO", "opciones": [{"id": "p-mole", "nombre": "Mole con pollo"}]},
        ],
    }],
    "sedes": [{"id": "s-biblioteca", "nombre": "Biblioteca Central"}, {"id": "s-oficinas", "nombre": "Oficinas centro"}],
}

COTIZACION = {
    "total": 195,
    "lineas": [
        {"tipo": "PAQUETE", "nombre": "Comida corrida", "cantidad": 2, "subtotal": 170,
         "selecciones": [{"nombre": "Sopa de fideo"}, {"nombre": "Mole con pollo"}]},
        {"tipo": "PLATILLO", "nombre": "Refresco 600 ml", "cantidad": 1, "subtotal": 25, "modificadores": []},
    ],
}


def respuesta_ia(accion, pedido=None, mensaje="¡Va!"):
    return ai_service.RespuestaIA(accion=accion, mensaje=mensaje, transcripcion_audio=None, pedido=pedido)


def pedido_ia(sede_id="s-biblioteca", platillo_id="p-refresco", hora="14:00", lugar=None):
    return ai_service.PedidoIA(
        platillos=[ai_service.PlatilloIA(platillo_id=platillo_id, cantidad=1, notas=None, modificadores=[])],
        paquetes=[ai_service.PaqueteIA(
            paquete_id="pq-corrida", cantidad=2, notas="sin cebolla",
            selecciones=[ai_service.SeleccionIA(tiempo_id="t-guisado", platillo_id="p-mole")], omitidos=[],
        )],
        sede_id=sede_id, lugar_entrega=lugar, hora_entrega=hora, metodo_pago=None, nombre_cliente="Ana",
    )


# --- Utilidades ---

def test_hora_se_guarda_en_zona_local_y_no_en_utc():
    ts = pedidos.hora_a_timestamp("14:00", "America/Mexico_City")
    assert ts.endswith("T14:00:00-06:00")
    assert pedidos.hora_a_timestamp("25:00", "America/Mexico_City") is None
    assert pedidos.hora_a_timestamp(None, "America/Mexico_City") is None


def test_resumen_lo_calcula_la_base_de_datos():
    texto = pedidos.resumen_texto(COTIZACION, "Biblioteca", "14:00", None)
    assert "2x Comida corrida — $170.00" in texto
    assert "Sopa de fideo · Mole con pollo" in texto
    assert "*Total: $195.00*" in texto


def test_error_sql_legible():
    error = Exception("{'message': 'Ya no alcanzan las porciones de Mole con pollo', 'code': 'P0001'}")
    assert pedidos._mensaje_legible(error) == "Ya no alcanzan las porciones de Mole con pollo"


def test_esquema_compatible_con_gemini():
    from google.genai import _transformers
    esquema = _transformers.t_schema(None, ai_service.RespuestaIA)
    assert esquema is not None


# --- Flujo de confirmación ---

@pytest.fixture
def base_falsa(monkeypatch):
    """cotizar/crear/cancelar falsos. estado["preparando"] simula que cocina ya terminó algo."""
    estado = {"creados": [], "cancelados": [], "preparando": set(), "cotizado": None}

    def cotizar_falso(restaurante_id, items, paquetes):
        estado["cotizado"] = (items, paquetes)
        return COTIZACION

    def crear_falso(**kwargs):
        estado["creados"].append(kwargs)
        n = len(estado["creados"])
        return {"pedido_id": f"uuid-{n}", "folio": 6 + n, "total": 195}

    monkeypatch.setattr(pedidos, "cotizar", cotizar_falso)
    monkeypatch.setattr(pedidos, "crear", crear_falso)
    monkeypatch.setattr(pedidos, "cancelar", lambda rid, pid: estado["cancelados"].append(pid) or True)
    monkeypatch.setattr(pedidos, "se_puede_cambiar", lambda pid: pid not in estado["preparando"])
    return estado


def _proponer(conv, ia=None):
    return bot._ejecutar(ia or respuesta_ia("PROPONER_PEDIDO", pedido_ia()), conv, "r1", "America/Mexico_City",
                         CATALOGO, "5215511111111", "Ana")


def test_proponer_anota_el_pedido_sin_esperar_confirmacion(base_falsa):
    conv = Conversacion("r1", "5215511111111")
    texto = _proponer(conv)

    assert "ya quedó anotado tu pedido *#7*" in texto and "$195.00" in texto
    assert "¿Lo confirmo?" not in texto and "/pedido/" not in texto
    creado = base_falsa["creados"][0]
    assert creado["sede_id"] == "s-biblioteca" and creado["telefono"] == "5215511111111" and creado["nombre"] == "Ana"
    assert creado["hora_programada"].endswith("14:00:00-06:00")
    assert creado["paquetes"][0]["selecciones"] == [{"tiempo_id": "t-guisado", "platillo_id": "p-mole"}]
    assert conv.borrador["pedido_id"] == "uuid-1" and conv.borrador["folio"] == 7


def test_correccion_reemplaza_el_pedido_anotado(base_falsa):
    conv = Conversacion("r1", "5215511111111")
    _proponer(conv)
    texto = _proponer(conv, respuesta_ia("PROPONER_PEDIDO", pedido_ia(hora="15:00")))
    assert "corregí tu pedido *#8*" in texto
    assert base_falsa["cancelados"] == ["uuid-1"]          # El anterior se cancela...
    assert conv.borrador["pedido_id"] == "uuid-2"           # ...y queda el corregido


def test_correccion_con_pedido_ya_en_preparacion_pasa_a_la_duena(base_falsa):
    conv = Conversacion("r1", "5215511111111")
    _proponer(conv)
    base_falsa["preparando"].add("uuid-1")
    texto = _proponer(conv)
    assert "ya está en preparación" in texto and conv.pasar_a_la_duena
    assert len(base_falsa["creados"]) == 1 and base_falsa["cancelados"] == []


def test_si_despues_de_anotado_no_crea_otro(base_falsa):
    conv = Conversacion("r1", "5215511111111")
    _proponer(conv)
    texto = bot._ejecutar(respuesta_ia("CONFIRMAR_PEDIDO", mensaje="¡Gracias! 🙌"), conv, "r1", "America/Mexico_City",
                          CATALOGO, "5215511111111", "Ana")
    assert texto == "¡Gracias! 🙌" and len(base_falsa["creados"]) == 1


def test_cancelar_pedido_anotado(base_falsa):
    conv = Conversacion("r1", "5215511111111")
    _proponer(conv)
    bot._ejecutar(respuesta_ia("CANCELAR_PEDIDO", mensaje="Va, lo cancelé"), conv, "r1", "America/Mexico_City",
                  CATALOGO, "5215511111111", "Ana")
    assert base_falsa["cancelados"] == ["uuid-1"] and conv.borrador is None


def test_cancelar_pedido_en_preparacion_no_se_cancela(base_falsa):
    conv = Conversacion("r1", "5215511111111")
    _proponer(conv)
    base_falsa["preparando"].add("uuid-1")
    texto = bot._ejecutar(respuesta_ia("CANCELAR_PEDIDO"), conv, "r1", "America/Mexico_City", CATALOGO, "5215511111111", "Ana")
    assert "ya está en preparación" in texto and base_falsa["cancelados"] == [] and conv.pasar_a_la_duena


@pytest.mark.parametrize("categoria, nombre, cocina", [
    ("GUISADO", "Gorditas de chicharrón", True),
    ("CARTA", "Milanesa de res", True),
    ("GUISADO", "Sopa extra", False),
    ("GUISADO", "Espagueti EXTRA", False),
    ("GUARNICION", "Arroz extra", False),
    ("SOPA", "Sopa de estrellita", False),
    ("ARROZ", "Espagueti", False),
    ("BEBIDA_DIA", "Agua de naranja", False),
    ("GUARNICION", "Orden de papas a la francesa", False),
    (None, "Algo", False),
])
def test_que_va_a_cocina(categoria, nombre, cocina):
    assert pedidos.va_a_cocina(categoria, nombre) is cocina


def test_al_crear_lo_que_viene_en_la_comida_y_no_es_de_cocina_queda_listo(monkeypatch):
    """La sopa y el agua de una comida del día nacen listas; los extras sueltos no (llevan su palomita en Empaque)."""
    items = [
        {"id": "i1", "pedido_paquete_id": "pp1", "platillos": {"nombre": "Gorditas", "categoria": "GUISADO"}},
        {"id": "i2", "pedido_paquete_id": "pp1", "platillos": {"nombre": "Sopa de estrellita", "categoria": "SOPA"}},
        {"id": "i3", "pedido_paquete_id": "pp1", "platillos": {"nombre": "Agua de naranja", "categoria": "BEBIDA_DIA"}},
        {"id": "i4", "pedido_paquete_id": None, "platillos": {"nombre": "Sopa extra", "categoria": "GUISADO"}},
        {"id": "i5", "pedido_paquete_id": None, "platillos": {"nombre": "Cubiertos", "categoria": "CARTA"}},
        {"id": "i6", "pedido_paquete_id": None, "platillos": {"nombre": "Pechuga asada", "categoria": "CARTA"}},
    ]
    marcados = []

    class Tabla:
        def update(self, datos): self.datos = datos; return self
        def in_(self, col, ids): marcados.append((self.datos, list(ids))); return self
        def execute(self): return None

    monkeypatch.setattr(pedidos, "_items_con_platillo", lambda pid: items)
    monkeypatch.setattr(pedidos.supabase, "table", lambda nombre: Tabla())
    pedidos._separar_cocina_y_empaque("p1")
    assert marcados == [({"estado_preparacion": "LISTO"}, ["i2", "i3"])]


def test_sin_lugar_pregunta_en_vez_de_elegir_uno(monkeypatch):
    monkeypatch.setattr(pedidos, "cotizar", lambda *a: pytest.fail("no debe cotizar sin lugar"))
    conv = Conversacion("r1", "52155")
    texto = bot._ejecutar(respuesta_ia("PROPONER_PEDIDO", pedido_ia(sede_id=None)), conv, "r1", "America/Mexico_City", CATALOGO, "52155", None)
    assert "¿A dónde te lo llevamos?" in texto and "Biblioteca Central" in texto
    assert conv.borrador is None


def test_lugar_dicho_distinto_usa_el_conocido():
    sede = pedidos.lugar_de_entrega(CATALOGO["sedes"], None, "  biblioteca   SUPERIOR. ")
    assert sede["id"] == "s-biblioteca"


def test_id_de_lugar_conocido_se_respeta():
    assert pedidos.lugar_de_entrega(CATALOGO["sedes"], "s-oficinas", "otra cosa")["nombre"] == "Oficinas centro"


def test_lugar_que_no_esta_en_la_lista_pasa_a_la_duena(monkeypatch):
    """El bot no da de alta lugares ni toma el pedido: avisa y deja la conversación a la dueña."""
    monkeypatch.setattr(pedidos, "cotizar", lambda *a: pytest.fail("no debe cotizar con un lugar desconocido"))
    monkeypatch.setattr(pedidos.supabase, "table", lambda *a: pytest.fail("no debe crear lugares"))
    conv = Conversacion("r1", "52155")
    texto = bot._ejecutar(respuesta_ia("PROPONER_PEDIDO", pedido_ia(sede_id=None, lugar="despacho 5° familiar.")),
                          conv, "r1", "America/Mexico_City", CATALOGO, "52155", None)
    assert texto == "Déjame confirmar si llegamos a Despacho 5° familiar y ahorita te aviso 🙏"
    assert conv.pasar_a_la_duena and conv.borrador is None


def test_id_inventado_por_la_ia_no_llega_a_la_base(monkeypatch):
    monkeypatch.setattr(pedidos, "cotizar", lambda *a: pytest.fail("no debe cotizar ids inventados"))
    conv = Conversacion("r1", "52155")
    texto = bot._ejecutar(respuesta_ia("PROPONER_PEDIDO", pedido_ia(platillo_id="inventado")), conv, "r1", "America/Mexico_City", CATALOGO, "52155", None)
    assert "no ubiqué" in texto


def test_porciones_agotadas_se_explican_al_cliente(monkeypatch):
    def sin_porciones(*a):
        raise pedidos.PedidoInvalido("Solo quedan 1 porciones de Mole con pollo")

    monkeypatch.setattr(pedidos, "cotizar", sin_porciones)
    conv = Conversacion("r1", "52155")
    texto = bot._ejecutar(respuesta_ia("PROPONER_PEDIDO", pedido_ia()), conv, "r1", "America/Mexico_City", CATALOGO, "52155", None)
    assert "solo quedan 1 porciones de Mole con pollo" in texto
    assert conv.borrador is None


def test_confirmar_crea_pedido_con_el_borrador_guardado(monkeypatch):
    creado = {}

    def crear_falso(**kwargs):
        creado.update(kwargs)
        return {"pedido_id": "uuid-1", "folio": 7, "total": 195}

    monkeypatch.setattr(pedidos, "crear", crear_falso)
    conv = Conversacion("r1", "52155", borrador={
        "items": [{"platillo_id": "p-refresco", "cantidad": 1}], "paquetes": [],
        "sede_id": "s-biblioteca", "hora_programada": None, "metodo_pago": None, "total": 25, "resumen": "...",
    })
    texto = bot._ejecutar(respuesta_ia("CONFIRMAR_PEDIDO"), conv, "r1", "America/Mexico_City", CATALOGO, "52155", "Ana")

    assert "#7" in texto and "/pedido/" not in texto  # Sin enlace: no abre en el celular del cliente
    assert creado["sede_id"] == "s-biblioteca" and creado["telefono"] == "52155"
    assert conv.borrador["pedido_id"] == "uuid-1"  # Queda como anotado: un "sí" después no crea otro


def test_confirmar_sin_borrador_no_crea_nada(monkeypatch):
    monkeypatch.setattr(pedidos, "crear", lambda **k: pytest.fail("no hay nada que confirmar"))
    conv = Conversacion("r1", "52155")
    texto = bot._ejecutar(respuesta_ia("CONFIRMAR_PEDIDO", mensaje="¿Qué te preparo?"), conv, "r1", "America/Mexico_City", CATALOGO, "52155", None)
    assert texto == "¿Qué te preparo?"


# --- Agrupador ---

def test_agrupador_junta_mensajes_seguidos():
    procesados = []

    async def procesar(clave, eventos):
        procesados.append((clave, list(eventos)))

    async def escenario():
        agrupador = AgrupadorMensajes(0.05, procesar)
        agrupador.agregar("ana", "hola")
        agrupador.agregar("ana", "quiero 2 corridas")
        agrupador.agregar("luis", "menú?")
        await asyncio.sleep(0.2)

    asyncio.run(escenario())
    assert ("ana", ["hola", "quiero 2 corridas"]) in procesados
    assert ("luis", ["menú?"]) in procesados
    assert len(procesados) == 2
