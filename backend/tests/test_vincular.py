"""Decir quién es un cliente que llegó solo con su código LID."""
from types import SimpleNamespace

import pytest

from app.services import vincular
from app.services import whatsapp_evolution as ev


class Tabla:
    """Imita lo mínimo de supabase.table(...) sobre una lista de filas en memoria."""

    def __init__(self, filas, cambios):
        self.filas, self.cambios = filas, cambios
        self._filtros, self._update = [], None

    def select(self, *a):
        return self

    def update(self, datos):
        self._update = datos
        return self

    def eq(self, campo, valor):
        self._filtros.append(lambda f: f.get(campo) == valor)
        return self

    def neq(self, campo, valor):
        self._filtros.append(lambda f: f.get(campo) != valor)
        return self

    def like(self, campo, patron):
        self._filtros.append(lambda f: str(f.get(campo) or "").startswith(patron.rstrip("%")))
        return self

    def in_(self, campo, valores):
        self._filtros.append(lambda f: f.get(campo) in valores)
        return self

    def execute(self):
        elegidas = [f for f in self.filas if all(c(f) for c in self._filtros)]
        if self._update is not None:
            for f in elegidas:
                f.update(self._update)
            self.cambios.append((self._update, len(elegidas)))
        return SimpleNamespace(data=elegidas)


@pytest.fixture
def base(monkeypatch):
    datos = {
        "clientes": [{"id": "c-lid", "restaurante_id": "r1", "telefono": "lid:999", "nombre": "Blanca",
                      "sede_habitual_id": "s-acme", "costumbre": {"sopa": "Consomé"}}],
        "pedidos": [{"id": "p1", "restaurante_id": "r1", "cliente_telefono": "lid:999", "cliente_id": "c-lid"}],
    }
    cambios, aprendidos = [], []
    monkeypatch.setattr(vincular.supabase, "table", lambda nombre: Tabla(datos[nombre], cambios))
    monkeypatch.setattr(vincular.evolution, "aprender_lid", lambda lid, tel: aprendidos.append((lid, tel)))
    monkeypatch.setattr(vincular.conversaciones, "absorber", lambda *a: {"descartado": None})
    return datos, cambios, aprendidos


def test_cliente_nuevo_por_numero_se_queda_con_todo_lo_del_lid(base):
    datos, _, aprendidos = base
    r = vincular.vincular_lid("r1", "lid:999", "5215511111111", "2026-11-17")
    assert aprendidos == [("lid:999", "5215511111111")]
    assert datos["clientes"][0]["telefono"] == "5215511111111"           # La ficha pasa al número
    assert datos["pedidos"][0]["cliente_telefono"] == "5215511111111"    # Y sus pedidos
    assert r["pedidos_unidos"] == 1 and r["platica_unida"]


def test_si_ya_existia_con_su_numero_se_completa_y_se_unen_los_pedidos(base):
    datos, _, _ = base
    datos["clientes"].append({"id": "c-num", "restaurante_id": "r1", "telefono": "5215511111111", "nombre": "Blanca Campos",
                              "sede_habitual_id": None, "costumbre": None})
    vincular.vincular_lid("r1", "lid:999", "5215511111111", "2026-11-17")
    num = next(c for c in datos["clientes"] if c["id"] == "c-num")
    assert num["nombre"] == "Blanca Campos"                              # Lo que ya tenía no se pisa
    assert num["sede_habitual_id"] == "s-acme" and num["costumbre"] == {"sopa": "Consomé"}
    assert datos["pedidos"][0]["cliente_id"] == "c-num"


def test_pedido_repetido_solo_se_cancela_si_es_de_hoy(base, monkeypatch):
    cancelados = []
    monkeypatch.setattr(vincular.pedidos, "se_puede_cambiar", lambda pid: True)
    monkeypatch.setattr(vincular.pedidos, "cancelar", lambda rid, pid: cancelados.append(pid))
    monkeypatch.setattr(vincular.conversaciones, "absorber",
                        lambda *a: {"descartado": {"pedido_id": "p-viejo", "folio": 9, "fecha": "2026-11-13"}})
    vincular.vincular_lid("r1", "lid:999", "5215511111111", "2026-11-17")
    assert cancelados == []
    monkeypatch.setattr(vincular.conversaciones, "absorber",
                        lambda *a: {"descartado": {"pedido_id": "p-hoy", "folio": 4, "fecha": "2026-11-17"}})
    assert vincular.vincular_lid("r1", "lid:999", "5215511111111", "2026-11-17")["cancelado"] == 4
    assert cancelados == ["p-hoy"]


def test_datos_invalidos(base):
    with pytest.raises(ValueError):
        vincular.vincular_lid("r1", "lid:abc", "5215511111111", "2026-11-17")


def test_buscar_contactos_por_palabras(monkeypatch):
    monkeypatch.setattr(ev, "contactos", lambda inst: [
        {"telefono": "1", "nombre": "Blanca Campos ACME"}, {"telefono": "2", "nombre": "Blanca Tortillas"},
        {"telefono": "3", "nombre": "Gerardo ACME"}])
    assert [c["telefono"] for c in ev.buscar_contactos("i", "blanca campos")] == ["1"]
    assert [c["telefono"] for c in ev.buscar_contactos("i", "Blanca")] == ["2", "1"]
    assert [c["telefono"] for c in ev.buscar_contactos("i", "acme")] == ["3", "1"]
    assert ev.buscar_contactos("i", "") == []


def test_consultas_a_evolution_reintentan_cortes_de_red(monkeypatch):
    import httpx
    import time
    llamadas = []

    def post(url, **k):
        llamadas.append(url)
        if len(llamadas) < 3:
            raise httpx.ReadError("[WinError 10035]")
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(ev.httpx, "post", post)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    assert ev._post("chat/findMessages/i", {}).status_code == 200 and len(llamadas) == 3


def test_cada_hilo_tiene_su_propio_cliente_de_supabase():
    import threading
    from app.services import database
    clientes = []
    hilos = [threading.Thread(target=lambda: clientes.append(id(database.cliente_del_hilo()))) for _ in range(3)]
    for h in hilos: h.start()
    for h in hilos: h.join()
    assert len(set(clientes)) == 3
    assert database.cliente_del_hilo() is database.cliente_del_hilo()  # En el mismo hilo se reutiliza


def test_al_vincular_se_cancela_el_pedido_identico_de_hoy(base, monkeypatch):
    datos, _, _ = base
    datos["pedidos"] = [
        {"id": "p10", "folio": 10, "restaurante_id": "r1", "cliente_telefono": "lid:999", "fecha_operacion": "2026-11-17", "estado": "PREPARANDO"},
        {"id": "p19", "folio": 19, "restaurante_id": "r1", "cliente_telefono": "5215511111111", "fecha_operacion": "2026-11-17", "estado": "PREPARANDO"},
        {"id": "p20", "folio": 20, "restaurante_id": "r1", "cliente_telefono": "5215511111111", "fecha_operacion": "2026-11-17", "estado": "PREPARANDO"},
    ]
    firmas = {"p10": "pescado x2", "p19": "pescado x2", "p20": "otra comida"}
    cancelados = []
    monkeypatch.setattr(vincular.pedidos, "guardado", lambda pid: {"firma": firmas[pid]})
    monkeypatch.setattr(vincular.pedidos, "se_puede_cambiar", lambda pid: True)
    monkeypatch.setattr(vincular.pedidos, "cancelar", lambda rid, pid: cancelados.append(pid))
    monkeypatch.setattr(vincular.conversaciones, "cargar", lambda rid, tel: SimpleNamespace(borrador={"pedido_id": "p19"}))
    r = vincular.vincular_lid("r1", "lid:999", "5215511111111", "2026-11-17")
    assert cancelados == ["p10"] and r["cancelado"] == 10   # Se queda el del chat (#19); el #20 es otra comida


def test_al_encender_se_une_lo_que_quedo_con_codigo_y_ya_tiene_numero(base, monkeypatch):
    datos, _, _ = base
    datos["conversaciones"] = []
    datos["clientes"].append({"id": "c-otro", "restaurante_id": "r1", "telefono": "lid:777", "nombre": "Sin número"})
    monkeypatch.setattr(vincular.evolution, "mapa_lid_a_telefono", lambda *a: {"999": "5215512345678"})
    monkeypatch.setattr(vincular, "_cancelar_identicos_de_hoy", lambda *a: None)
    assert vincular.unir_conocidos("r1", "2026-11-17") == 1
    assert datos["pedidos"][0]["cliente_telefono"] == "5215512345678"
    assert datos["clientes"][0]["telefono"] == "5215512345678"
    assert datos["clientes"][1]["telefono"] == "lid:777"  # De este no se sabe el número: no se toca


def test_lugar_por_confirmar_no_tapa_el_lugar_que_se_sabia_con_el_codigo(base, monkeypatch):
    datos, _, _ = base
    datos["clientes"].append({"id": "c-num", "restaurante_id": "r1", "telefono": "5215512345678", "nombre": "Blanca",
                              "sede_habitual_id": "s-interno"})
    monkeypatch.setattr(vincular.pedidos, "es_lugar_por_confirmar", lambda sid: sid == "s-interno")
    vincular.unir_cliente_y_pedidos("r1", "lid:999", "5215512345678")
    assert datos["clientes"][1]["sede_habitual_id"] == "s-acme"
    assert datos["pedidos"][0]["cliente_id"] == "c-num" and datos["pedidos"][0]["cliente_telefono"] == "5215512345678"


def test_la_copia_con_codigo_ya_no_sale_repetida_en_la_lista_de_clientes(base, monkeypatch):
    datos, _, _ = base
    datos["clientes"][0]["total_pedidos"] = 2
    datos["clientes"].append({"id": "c-num", "restaurante_id": "r1", "telefono": "5215512345678", "nombre": "Blanca", "total_pedidos": 3})
    monkeypatch.setattr(vincular.pedidos, "es_lugar_por_confirmar", lambda sid: False)
    vincular.unir_cliente_y_pedidos("r1", "lid:999", "5215512345678")
    assert datos["clientes"][1]["total_pedidos"] == 5 and datos["clientes"][0]["total_pedidos"] == 0



# --- El número escrito a mano por la dueña ---

@pytest.fixture
def manuales(monkeypatch):
    """Los vínculos hechos a mano, en memoria (sin tocar backend/datos)."""
    guardados: dict[str, str] = {}
    monkeypatch.setattr(vincular, "_leer_manuales", lambda: dict(guardados))
    monkeypatch.setattr(vincular, "_recordar_manual", lambda lid, tel: guardados.update({lid: tel}))
    return guardados


def test_diez_digitos_se_guardan_como_los_usa_whatsapp(base):
    datos, _, _ = base
    assert vincular.normalizar_telefono("r1", "55 1234 5678") == "5215512345678"
    assert vincular.normalizar_telefono("r1", "+52 1 55 1234 5678") == "5215512345678"
    # Si ese cliente ya existe con la otra forma (52 + 10), se usa la que ya existe para no partirlo en dos
    datos["clientes"].append({"id": "c2", "restaurante_id": "r1", "telefono": "525512345678"})
    assert vincular.normalizar_telefono("r1", "5512345678") == "525512345678"
    with pytest.raises(ValueError):
        vincular.normalizar_telefono("r1", "12345")


def test_ponerle_numero_a_mano_a_un_cliente_sin_numero(base, manuales):
    datos, _, aprendidos = base
    r = vincular.poner_telefono("r1", "lid:999", "55 1111 1111", "2026-11-18")
    assert aprendidos == [("lid:999", "5215511111111")] and manuales == {"lid:999": "5215511111111"}
    assert datos["clientes"][0]["telefono"] == "5215511111111" and datos["pedidos"][0]["cliente_telefono"] == "5215511111111"
    assert r["pedidos_unidos"] == 1


def test_corregir_un_numero_mal_puesto_pasa_todo_y_los_codigos_que_ella_vinculo(base, manuales):
    datos, _, aprendidos = base
    vincular.poner_telefono("r1", "lid:999", "5511111111", "2026-11-18")   # Lo puso mal…
    aprendidos.clear()
    r = vincular.poner_telefono("r1", "5215511111111", "5522222222", "2026-11-18")  # …y lo corrige
    assert aprendidos == [("lid:999", "5215522222222")] and manuales == {"lid:999": "5215522222222"}
    assert datos["clientes"][0]["telefono"] == "5215522222222" and datos["pedidos"][0]["cliente_telefono"] == "5215522222222"
    assert r["telefono"] == "5215522222222" and r["pedidos_unidos"] == 1


def test_si_el_numero_ya_es_de_otro_cliente_pregunta_antes_de_juntar(base, manuales):
    datos, cambios, aprendidos = base
    datos["clientes"].append({"id": "c-num", "restaurante_id": "r1", "telefono": "5215533333333", "nombre": "Blanca Prado", "total_pedidos": 7})
    r = vincular.poner_telefono("r1", "lid:999", "5533333333", "2026-11-18")
    assert r == {"confirmar": True, "telefono": "5215533333333", "nombre": "Blanca Prado", "total_pedidos": 7}
    assert not aprendidos and not cambios and datos["pedidos"][0]["cliente_telefono"] == "lid:999"   # No tocó nada
    vincular.poner_telefono("r1", "lid:999", "5533333333", "2026-11-18", juntar=True)
    assert datos["pedidos"][0]["cliente_telefono"] == "5215533333333" and datos["pedidos"][0]["cliente_id"] == "c-num"


def test_numero_a_mano_invalido_o_igual(base, manuales):
    with pytest.raises(ValueError):
        vincular.poner_telefono("r1", "lid:999", "123", "2026-11-18")
    with pytest.raises(ValueError):
        vincular.poner_telefono("r1", "5215511111111", "5511111111", "2026-11-18")
    with pytest.raises(ValueError):
        vincular.poner_telefono("r1", "", "5511111111", "2026-11-18")
