"""Avisos de Hoy por foto o nota de voz: la foto ya no avisa si ese cliente tiene pedido hoy (aunque esté guardado
con su otra clave: su código "lid:…" o su número con o sin el 1 de celular)."""
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.services import sin_pedido
from app.services import whatsapp_evolution as evolution

CDMX = "America/Mexico_City"


class Tabla:
    """Imita lo mínimo de supabase.table(...) sobre una lista de filas en memoria (solo lectura)."""

    def __init__(self, filas):
        self.filas, self._filtros = filas, []

    def select(self, *a):
        return self

    def eq(self, campo, valor):
        self._filtros.append(lambda f: f.get(campo) == valor)
        return self

    def neq(self, campo, valor):
        self._filtros.append(lambda f: f.get(campo) != valor)
        return self

    def in_(self, campo, valores):
        self._filtros.append(lambda f: f.get(campo) in valores)
        return self

    def gte(self, *a):
        return self

    def execute(self):
        return SimpleNamespace(data=[f for f in self.filas if all(c(f) for c in self._filtros)])


@pytest.fixture
def hoy(monkeypatch):
    ahora = datetime.now(ZoneInfo(CDMX))
    datos = {"conversaciones": [], "clientes": [], "pedidos": [], "mapa": {}, "consultas": [],
             "fecha": ahora.date().isoformat(), "ts": ahora.isoformat()}

    def tabla(nombre):
        datos["consultas"].append(nombre)
        return Tabla(datos[nombre])

    monkeypatch.setattr(sin_pedido.supabase, "table", tabla)
    monkeypatch.setattr(evolution, "mapa_lid_a_telefono", lambda *a, **k: datos["mapa"])
    return datos


def _chat(datos, telefono, texto=sin_pedido.FOTO, borrador=None):
    datos["conversaciones"].append({"restaurante_id": "r1", "telefono": telefono, "borrador": borrador,
                                    "historial": [{"rol": "cliente", "texto": texto, "ts": datos["ts"]}]})


def _pedido(datos, telefono, estado="RECIBIDO", fecha=None):
    datos["pedidos"].append({"restaurante_id": "r1", "cliente_telefono": telefono, "estado": estado,
                             "fecha_operacion": fecha or datos["fecha"]})


def _avisos(datos):
    return [(a["telefono"], a["tipo"]) for a in sin_pedido.de_hoy("r1", CDMX)]


def test_foto_sin_pedido_si_avisa(hoy):
    _chat(hoy, "5215511111111")
    _pedido(hoy, "5215599999999")   # El pedido es de otro cliente
    assert _avisos(hoy) == [("5215511111111", "foto")]


def test_foto_sin_aviso_cuando_el_pedido_esta_con_la_otra_clave(hoy):
    # Mandó el comprobante por un chat que llegó con su código; su pedido está anotado con su número
    hoy["mapa"] = {"999": "5215511111111"}
    _chat(hoy, "lid:999")
    _pedido(hoy, "5215511111111")
    assert _avisos(hoy) == []


def test_foto_sin_aviso_con_el_pedido_bajo_su_codigo_o_sin_el_1_de_celular(hoy):
    hoy["mapa"] = {"999": "525511111111"}
    _chat(hoy, "5215511111111")     # La plática está con su número…
    _pedido(hoy, "lid:999")         # …y el pedido con su código (el mapa lo trae sin el 1 de celular)
    _chat(hoy, "525522222222")
    _pedido(hoy, "5215522222222")   # 52… y 521… son el mismo número
    assert _avisos(hoy) == []


def test_foto_con_el_pedido_en_su_misma_platica_tampoco_avisa(hoy):
    # Tiene pedido de hoy pero su plática quedó sin él (p. ej. el pedido se anotó a mano en el panel)
    _chat(hoy, "5215511111111")
    _pedido(hoy, "5215511111111")
    assert _avisos(hoy) == []


def test_pedido_cancelado_o_de_otro_dia_no_quita_el_aviso(hoy):
    _chat(hoy, "5215511111111")
    _pedido(hoy, "5215511111111", estado="CANCELADO")
    _pedido(hoy, "5215511111111", fecha="2020-01-01")
    assert _avisos(hoy) == [("5215511111111", "foto")]


def test_la_nota_de_voz_y_la_duda_siguen_avisando_aunque_tenga_pedido(hoy):
    hoy["mapa"] = {"999": "5215511111111"}
    _chat(hoy, "lid:999", texto=sin_pedido.NOTA_DE_VOZ)
    _pedido(hoy, "5215511111111")
    _chat(hoy, "5215533333333", texto="Me manda un omelette", borrador={"sin_anotar": "no está en el menú", "fecha": hoy["fecha"]})
    _pedido(hoy, "5215533333333")
    assert sorted(_avisos(hoy)) == [("5215533333333", "duda"), ("lid:999", "voz")]


def test_sin_fotos_no_se_consultan_los_pedidos(hoy):
    _chat(hoy, "5215511111111", texto=sin_pedido.NOTA_DE_VOZ)
    assert _avisos(hoy) == [("5215511111111", "voz")] and "pedidos" not in hoy["consultas"]


def test_si_no_se_pueden_leer_los_pedidos_el_aviso_se_queda(hoy, monkeypatch):
    _chat(hoy, "5215511111111")
    _pedido(hoy, "5215511111111")
    tabla = sin_pedido.supabase.table

    def sin_pedidos(nombre):
        if nombre == "pedidos":
            raise ConnectionError("WinError 10053")
        return tabla(nombre)

    monkeypatch.setattr(sin_pedido.supabase, "table", sin_pedidos)
    assert _avisos(hoy) == [("5215511111111", "foto")]   # Ante la duda se avisa: es mejor que callar
