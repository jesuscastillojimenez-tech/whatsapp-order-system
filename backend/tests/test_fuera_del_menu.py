"""Pedidos de algo que no está en el menú: alerta con Aceptar / Rechazar (caso del 27/11)."""
import pytest

from app.services import fuera_del_menu as f


def test_saca_lo_que_pidio_y_no_hay():
    assert f.platillos_pedidos("pidió chilaquiles verdes con chuleta y no está en el menú de hoy") == ["chilaquiles verdes con chuleta"]
    assert f.platillos_pedidos("⚠ Revisar: no dijo el lugar; pidió \"omelete de jamón\" y no está en el menú de hoy") == ["omelete de jamón"]
    # Una sopa o un agua que no hay no es una comida: eso ya lo dice el pedido en Hoy
    assert f.platillos_pedidos("pidió sopa de verdura y no está en el menú de hoy; pidió agua de horchata y no está en el menú") == []
    assert f.platillos_pedidos("no dijo sopa") == []
    # No junta dos avisos en un solo platillo larguísimo (30/11): cada "pidió…" llega hasta su ";"
    assert f.platillos_pedidos("pidió Chilaquiles con huevo y pollo: se anotó Chilaquiles verdes con pollo (revisar precio); "
                               "pidió sopa de verduras y no está en el menú de hoy") == []
    assert f.platillos_pedidos("no dijo el lugar; pidió milanesa de pollo y no está en el menú de hoy; no dijo si la sopa "
                               "y arroz son para ambas comidas") == ["milanesa de pollo"]


def test_avisos_de_chats_sin_anotar_y_de_pedidos_a_los_que_les_falto_algo():
    sin_anotar = [
        {"telefono": "521", "nombre": "Andrés", "hora": "t1", "ultimo_texto": "gracias",
         "motivo": "pidió chilaquiles verdes con chuleta y no está en el menú de hoy"},
        {"telefono": "522", "nombre": None, "hora": "t2", "ultimo_texto": "x", "motivo": "falta cargar el menú del día"},
        {"telefono": "523", "nombre": None, "hora": "t3", "ultimo_texto": "algo", "motivo": "no se entendió qué pidió"},
    ]
    pedidos_hoy = [
        {"id": "p1", "folio": 7, "cliente_telefono": "524", "cliente_nombre": "Ara", "created_at": "t0",
         "notas": "⚠ Revisar: pidió omelete de jamón y no está en el menú de hoy", "sedes_entrega": {"nombre": "ACME"}},
        {"id": "p2", "folio": 8, "cliente_telefono": "525", "notas": "⚠ Revisar: pidió sopa de verdura y no está en el menú de hoy"},
    ]
    avisos = f.avisos_de(sin_anotar, pedidos_hoy, {})
    assert [(a["telefono"], a["platillos"], a["folio"]) for a in avisos] == [
        ("523", [], None), ("521", ["chilaquiles verdes con chuleta"], None), ("524", ["omelete de jamón"], 7)]
    # Lo que ya se aceptó o rechazó no vuelve a salir
    decididos = {avisos[1]["clave"]: {"decision": "rechazado"}}
    assert "521" not in [a["telefono"] for a in f.avisos_de(sin_anotar, pedidos_hoy, decididos)]


def test_sugiere_como_anotarlo_si_ya_existe():
    platillos = [{"nombre": "Chilaquiles verdes con chuleta", "categoria": "GUISADO", "precio": 0},
                 {"nombre": "Chilaquiles verdes con pollo", "categoria": "CARTA", "precio": 90}]
    assert f.sugerencia("chilaquiles verdes con chuleta", platillos, 80) == {
        "nombre": "Chilaquiles verdes con chuleta", "como": "dia", "precio": None, "pendiente": False}
    assert f.sugerencia("Chilaquiles verdes con pollo", platillos, 80) == {
        "nombre": "Chilaquiles verdes con pollo", "como": "carta", "precio": 90.0, "pendiente": False}
    # Uno nuevo se acepta con un toque: se anota con el precio de la comida del día, de mientras, y queda pendiente
    # de precio para el cierre (30/11: en la hora pico no se pregunta nada)
    assert f.sugerencia("omelete de jamón", platillos, 80) == {"nombre": "Omelete de jamón", "como": "carta", "precio": 80, "pendiente": True}
    assert f.sugerencia("omelete de jamón", platillos) == {"nombre": "Omelete de jamón", "como": "dia", "precio": None, "pendiente": False}
    # De la carta pero sin precio: se cobra como la comida del día
    sin_precio = [{"nombre": "Consomé de litro", "categoria": "CARTA", "precio": 0}]
    assert f.sugerencia("consomé de litro", sin_precio, 80) == {"nombre": "Consomé de litro", "como": "carta", "precio": 80, "pendiente": False}
    assert f.sugerencia("consomé de litro", sin_precio)["como"] == "dia"


class _Tabla:
    """Una tabla de mentiras con lo justo de la forma de consultar de Supabase."""

    def __init__(self, base, nombre):
        self.base, self.nombre, self.filtros, self.cambio = base, nombre, [], None

    def select(self, *_):
        return self

    def update(self, cambio):
        self.cambio = cambio
        return self

    def eq(self, campo, valor):
        self.filtros.append(lambda f: f.get(campo) == valor)
        return self

    def in_(self, campo, valores):
        self.filtros.append(lambda f: f.get(campo) in valores)
        return self

    def is_(self, campo, _nulo):
        self.filtros.append(lambda f: f.get(campo) is None)
        return self

    def limit(self, _):
        return self

    def execute(self):
        filas = [f for f in self.base[self.nombre] if all(c(f) for c in self.filtros)]
        if self.cambio is not None:
            for f in filas:
                f.update(self.cambio)
        return type("R", (), {"data": filas})()


def test_lo_aceptado_con_un_toque_queda_pendiente_y_al_cierre_se_le_pone_precio(tmp_path, monkeypatch):
    pedido_hoy = {"id": "p1", "total": 80.0, "estado": "LISTO", "fecha_operacion": "2026-11-30"}
    pedido_cancelado = {"id": "p2", "total": 80.0, "estado": "CANCELADO", "fecha_operacion": "2026-11-30"}
    base = {
        "platillos": [{"id": "m1", "restaurante_id": "r1", "nombre": "Omelete de jamón", "categoria": "CARTA", "precio": 80, "disponible": True}],
        "pedidos": [pedido_hoy, pedido_cancelado],
        "items_pedido": [
            {"id": "i1", "platillo_id": "m1", "pedido_paquete_id": None, "cantidad": 2, "precio_unitario": 80, "pedido_id": "p1", "pedidos": pedido_hoy},
            {"id": "i2", "platillo_id": "m1", "pedido_paquete_id": None, "cantidad": 1, "precio_unitario": 80, "pedido_id": "p2", "pedidos": pedido_cancelado},
        ],
    }
    monkeypatch.setattr(f, "supabase", type("S", (), {"table": staticmethod(lambda nombre: _Tabla(base, nombre))})())
    monkeypatch.setattr(f.settings, "PRECIOS_PENDIENTES_ARCHIVO", str(tmp_path / "p.json"))

    f.anotar_pendiente("r1", "2026-11-30", "Omelete de jamón", 80.0, "521", 12)
    f.anotar_pendiente("r1", "2026-11-30", "Omelete de jamón", 80.0, "522", 15)  # El mismo platillo no se repite
    lista = f.precios_pendientes("r1", al_cierre=True)
    assert lista["al_cierre"] and [(p["nombre"], p["precio"], p["pedidos"]) for p in lista["pendientes"]] == [("Omelete de jamón", 80.0, 1)]

    with pytest.raises(ValueError, match="precio"):
        f.poner_precio("r1", "m1", "Omelette de jamón", 0, True)
    hecho = f.poner_precio("r1", "m1", "Omelette de jamón", 95, True)
    assert hecho["pedidos_corregidos"] == 1
    assert base["platillos"][0]["nombre"] == "Omelette de jamón" and base["platillos"][0]["precio"] == 95
    # El pedido que lo llevaba (2 × $80) sube $30; el cancelado no se toca
    assert pedido_hoy["total"] == 110.0 and base["items_pedido"][0]["precio_unitario"] == 95
    assert pedido_cancelado["total"] == 80.0 and base["items_pedido"][1]["precio_unitario"] == 80
    assert f.precios_pendientes("r1", al_cierre=True)["pendientes"] == []
    with pytest.raises(ValueError, match="ya no está pendiente"):
        f.poner_precio("r1", "m1", "Omelette de jamón", 95, True)


def test_muestra_el_mensaje_en_que_lo_pidio():
    historial = [
        {"rol": "cliente", "texto": "Buenos días! quiero chilaquiles verdes con chuleta, consomé y arroz", "ts": "12:47"},
        {"rol": "duena", "texto": "Perfecto", "ts": "12:50"},
        {"rol": "cliente", "texto": "Me avisan cuando estén aquí", "ts": "15:05"},
    ]
    assert f.mensaje_del_pedido(historial, ["chilaquiles verdes con chuleta"])["ts"] == "12:47"
    assert f.mensaje_del_pedido(historial, ["no se entendió"])["ts"] == "15:05"


def test_lo_decidido_se_recuerda_solo_hoy(tmp_path, monkeypatch):
    monkeypatch.setattr(f.settings, "FUERA_DEL_MENU_ARCHIVO", str(tmp_path / "f.json"))
    f.decidir("2026-11-26", "viejo", "rechazado")
    f.decidir("2026-11-27", f.clave("521", None, "chilaquiles"), "rechazado")
    assert list(f.decisiones("2026-11-27")) == ["521|chat|chilaquiles"]
    assert f.rechazado_el_chat("2026-11-27", "521") and not f.rechazado_el_chat("2026-11-27", "522")
    assert f.decisiones("2026-11-26") == {}


@pytest.mark.parametrize("nombre, como, precio, error", [
    ("", "dia", None, "cómo se llama"),
    ("Omelete", "otro", None, "comida del día o de la carta"),
    ("Omelete", "carta", None, "precio"),
])
def test_aceptar_pide_lo_necesario(nombre, como, precio, error):
    class Cuenta:
        restaurante_id = "r1"

    with pytest.raises(ValueError, match=error):
        f.aceptar(Cuenta(), "k", "521", nombre, como, precio, "America/Mexico_City")
