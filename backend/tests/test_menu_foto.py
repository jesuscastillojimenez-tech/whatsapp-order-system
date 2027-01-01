"""Pruebas de la carga del menú por foto (sin llamar a Gemini ni a Supabase)."""
from fastapi.testclient import TestClient

from app.services import menu_foto
from app.services.menu_foto import ComidaCorridaLeida, MenuLeido, PlatilloLeido


def _p(nombre, categoria="GUISADO", precio=None, solo=False):
    return PlatilloLeido(nombre=nombre, categoria=categoria, precio=precio, solo_en_corrida=solo)


def test_normalizar_limpia_duplicados_categorias_y_precios():
    menu = MenuLeido(
        platillos=[
            _p("  mole con pollo ", "guisado"),
            _p("Mole con pollo"),                        # Duplicado
            _p("Sopa de fideo", "SOPA", precio=30, solo=True),  # Solo en corrida: sin precio suelto
            _p("Refresco", "CARTA", precio=25, solo=True),      # La carta nunca es solo en corrida
            _p("Cosa rara", "INVENTADA", precio=-5),      # Categoría desconocida y precio inválido
            _p("   "),
        ],
        comida_corrida=ComidaCorridaLeida(nombre=" ", precio=-1, incluye=["sopa", "GUISADO", "GUISADO", "PIZZA"], descripcion=None),
        dudas=None,
    )
    limpio = menu_foto.normalizar(menu)
    nombres = [p.nombre for p in limpio.platillos]
    assert nombres == ["Mole con pollo", "Sopa de fideo", "Refresco", "Cosa rara"]
    sopa, refresco, rara = limpio.platillos[1], limpio.platillos[2], limpio.platillos[3]
    assert sopa.precio is None and sopa.solo_en_corrida
    assert refresco.precio == 25 and not refresco.solo_en_corrida
    assert rara.categoria == "GUISADO" and rara.precio is None
    assert limpio.comida_corrida.nombre == "Comida corrida"
    assert limpio.comida_corrida.precio == 0
    assert limpio.comida_corrida.incluye == ["SOPA", "GUISADO"]


def test_leer_foto_sin_platillos_avisa(monkeypatch):
    vacio = MenuLeido(platillos=[], comida_corrida=None, dudas=None)
    monkeypatch.setattr(menu_foto.ai_service, "_generar", lambda *a, **k: vacio)
    try:
        menu_foto.leer_foto(b"x", "image/jpeg")
        assert False, "debió fallar"
    except menu_foto.FotoIlegible as e:
        assert "No encontré platillos" in str(e)


def test_endpoints_del_menu_exigen_sesion():
    from app.main import app
    cliente = TestClient(app)
    assert cliente.post("/api/v1/admin/menu/leer-foto", json={"imagen_base64": "eA=="}).status_code in (401, 403)
    assert cliente.post("/api/v1/admin/menu/aplicar", json={"fecha": "2026-11-13", "platillos": []}).status_code in (401, 403)


def test_la_carta_va_a_la_plancha_y_los_guisados_a_su_estacion():
    from app.services.menu_foto import estacion_para
    ambas = [{"id": "e-cocina", "nombre": "Cocina"}, {"id": "e-plancha", "nombre": "Plancha"}]
    assert estacion_para("CARTA", ambas) == "e-plancha"
    assert estacion_para("GUISADO", ambas) == "e-cocina"
    assert estacion_para("SOPA", ambas) == "e-cocina"
    solo_cocina = [{"id": "e-cocina", "nombre": "Cocina"}]
    assert estacion_para("CARTA", solo_cocina) == "e-cocina"  # Sin Plancha todo va a la única estación


def test_el_guisado_del_dia_que_se_hace_en_la_plancha_va_a_la_plancha():
    """Regla de la dueña (20/11): los chilaquiles con chuleta son del día pero se hacen en la plancha."""
    from app.services.menu_foto import es_de_plancha, estacion_para
    ambas = [{"id": "e-cocina", "nombre": "Cocina"}, {"id": "e-plancha", "nombre": "Plancha"}]
    for nombre in ("Chilaquiles verdes con chuleta", "Filete de pescado empanizado con ensalada", "Pollo asado con papas",
                   "Pechuga a la plancha", "Milanesa de res", "Arrachera con nopales", "CHULETA ASADA",
                   "Tacos dorados de papa con queso", "Flautas doradas de pollo",
                   # 26/11: las empanadas son del día pero se hacen en la plancha
                   "Empanadas de pollo rellenas de jamón con queso con ensalada y papas fritas", "Empanada de queso"):
        assert es_de_plancha(nombre), nombre
        assert estacion_para("GUISADO", ambas, nombre) == "e-plancha"
    # 25/11: el bistec en salsa es un guisado de olla; "bistec" ya no manda a la plancha, ni nada que vaya en salsa
    for nombre in ("Cochinita pibil con cebolla morada y habaneros", "Chile relleno de quesillo en caldillo de jitomate",
                   "Pechuga en crema de poblano", "Costilla de cerdo en salsa verde con nopales", "Pollo con mole rojo",
                   "Bistec de cerdo en salsa pasilla con nopales", "Bistec encebollado", "Chuleta en salsa verde", "", None):
        assert not es_de_plancha(nombre), nombre
        assert estacion_para("GUISADO", ambas, nombre) == "e-cocina"
    # Solo los guisados: una sopa con esa palabra no se va a la plancha
    assert estacion_para("SOPA", ambas, "Sopa de tortilla asada") == "e-cocina"


def test_cargar_un_menu_no_toca_la_carta_que_ya_existe():
    """Solo cambian los menús del día: lo que ya está en la carta se queda como está (precio, si hay, tipo)."""
    from app.services.menu_foto import sin_la_carta_guardada
    actuales = [
        {"id": "c1", "nombre": "Pechuga asada", "del_dia": False},
        {"id": "d1", "nombre": "Arroz", "del_dia": True},
    ]
    leidos = [_p("pechuga asada", "GUISADO", 95), _p("Arroz", "ARROZ", solo=True), _p("Mole con pollo"), _p("Torta de milanesa", "CARTA", 60)]
    aplica, intactos = sin_la_carta_guardada(leidos, actuales)
    assert [p.nombre for p in aplica] == ["Arroz", "Mole con pollo", "Torta de milanesa"]  # Lo del día y la carta NUEVA
    assert intactos == ["pechuga asada"]


def test_el_mismo_guisado_escrito_de_otra_forma_se_reconoce():
    # 24/11: el menú quedó con el mismo guisado dos veces y los pedidos se partieron entre los dos nombres
    largo = "Pollo estilo oriental (pollo en cuadritos con brócoli, zanahoria, chayote papa con salsa de soya)"
    assert menu_foto.mismo_guisado(largo, "Pollo estilo orientalcon brocoli,zanahorias,papas chayote")
    assert menu_foto.mismo_guisado("Longaniza con papas en salsa verde", "Longaniza en salsa verde con papas")
    assert menu_foto.mismo_guisado("Albondigas en salsa chipotle", "Albóndigas en salsa chipotle")
    assert menu_foto.mismo_guisado("Chile relleno", "Chile relleno de quesillo en caldillo de jitomate")
    # Guisados distintos que empiezan igual
    assert not menu_foto.mismo_guisado("Costilla de cerdo en pipián", "Costilla de cerdo en salsa verde con nopales")
    assert not menu_foto.mismo_guisado("Pollo en pipian", "Pollo con mole rojo (pierna o muslo)")
    assert not menu_foto.mismo_guisado("Pollo", "Pollo en salsa verde con champiñones")   # Muy corto para decidir
    assert not menu_foto.mismo_guisado("", "Pollo")
