"""Comandas directo a la impresora de tickets: cómo se arma el ticket y qué contesta el backend."""
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import impresora as ruta
from app.core.auth import Personal, get_personal
from app.main import app
from app.services import impresora
from app.services.impresora import ImpresoraError, tickets_de_comandas

COMANDA = {
    "titulo": "1:15 pm ACME y 2:00 pm Kiosko", "subtitulo": "6 pedidos", "estacion": "Plancha",
    "lineas": [
        {"cantidad": 3, "texto": "Pechuga empanizada", "carta": False, "variantes": [
            {"cantidad": 2, "con": "con arroz", "prep": None},
            {"cantidad": 1, "con": "con arroz", "prep": "Muy dorada"}]},
        {"cantidad": 1, "texto": "Chilaquiles verdes con pollo", "carta": True, "variantes": [
            {"cantidad": 1, "con": "con frijoles", "prep": None}]},
    ],
}
AHORA = datetime(2026, 11, 27, 13, 40)


def _renglones(datos: bytes) -> list[str]:
    """El texto que sale en el papel, sin las órdenes de la impresora."""
    limpio = re.sub(rb"\x1b[@2]|\x1bt.|\x1ba.|\x1bE.|\x1b3.|\x1d!.", b"", datos, flags=re.S)
    return limpio.decode("cp850").split("\n")


def test_el_ticket_trae_lo_que_lee_la_cocinera():
    texto = _renglones(tickets_de_comandas([COMANDA], "Cocina Doña Mary", ahora=AHORA))
    # Arriba solo la estación; un renglón por platillo y guarnición, como el papelito de la dueña
    assert [r for r in texto if r.strip()] == [
        "PLANCHA", "1 Chilaq. pollo/", "  frijoles", "2 P.empan./arroz", "1 P.empan./arroz", "  * MUY DORADA"]


def test_juntos_por_carne_sin_titulos():
    lineas = [{"cantidad": n, "texto": t, "variantes": [{"cantidad": n, "con": c, "prep": None}]}
              for n, t, c in ((1, "Milanesa de res", "con arroz"), (2, "Tacos dorados de pollo", "con arroz"),
                              (1, "Costilla en salsa verde", "con arroz y espagueti"), (1, "Chile relleno", "con espagueti"),
                              (3, "Pechuga asada", "con arroz"), (1, "Filete de pescado empanizado", "con arroz"))]
    texto = _renglones(tickets_de_comandas([{"estacion": "Plancha", "titulo": "x", "lineas": lineas}], "N", ahora=AHORA))
    assert [r for r in texto if r.strip()] == [
        "PLANCHA", "3 P.asada/arroz", "2 T.pollo/arroz", "1 Mila/arroz", "1 Cost. s.", "  verde/", "  arroz y espag.",
        "1 Fil. pesc.", "  empan./", "  arroz", "1 Ch.rell./", "  espagueti"]
    # Letra grandota a todo el ancho: 16 letras por renglón en 58 mm
    assert all(len(r) <= 16 for r in texto)


@pytest.mark.parametrize("nombre,corto", [
    ("Pechuga empanizada", "P.empan."), ("Pechuga rellena", "P.rell."), ("Milanesa de res", "Mila"),
    ("Pechuga asada", "P.asada"), ("Tacos dorados de pollo", "T.pollo"), ("Chilaquiles verdes con pollo", "Chilaq. pollo"),
    ("Chuleta a la hawaiana", "Chu.hawa"), ("Bistec encebollado", "Bist. enceb."), ("Chile relleno", "Ch.rell."),
    ("Alambre de pollo", "Alam. pollo"), ("Carne asada", "C.asada"), ("Ensalada de pollo o de carne", "Ens. pollo o carne"),
    ("Pechuga en crema", "P.crema"),
])
def test_todo_abreviado_como_el_papelito(nombre, corto):
    assert impresora.abreviar(nombre) == corto


@pytest.mark.parametrize("platillo,grupo", [
    ("Empanadas de pollo rellenas de jamón con queso", "POLLO"), ("Bistec de cerdo en salsa pasilla", "CERDO"),
    ("Bistec encebollado", "RES"), ("Chilaquiles verdes con carne asada", "RES"), ("Pollo en pipián", "POLLO"),
    ("Cochinita pibil", "CERDO"), ("Ensalada de atún", "PESCADO"), ("Tortitas de papa con ensalada", "OTROS"),
    ("Chilaquiles verdes con huevo", "OTROS"), ("Alambre de pollo", "POLLO"), ("Pechuga rellena", "POLLO"),
])
def test_grupo_de_cada_platillo(platillo, grupo):
    assert impresora.grupo_de(platillo) == grupo


def test_ningun_renglon_se_sale_del_rollo():
    larga = {"estacion": "Guisados del día", "titulo": "x", "lineas": [
        {"cantidad": 12, "texto": "Pollo en salsa de chile pasilla con nopales y papas cambray", "variantes": [
            {"cantidad": 12, "con": "con arroz", "prep": "Picar la pechuga en pedacitos y sin cebolla encima"}]}]}
    for ancho, columnas in ((58, 32), (80, 48)):
        for r in _renglones(tickets_de_comandas([larga], "Negocio", ancho, ahora=AHORA)):
            assert len(r) <= columnas, r


def test_la_estacion_va_en_letra_grande_y_lo_de_la_cocinera_en_negritas():
    datos = tickets_de_comandas([COMANDA], "", ahora=AHORA)
    assert datos.startswith(b"\x1b@\x1bt\x02")  # Reiniciar y tabla con acentos
    assert b"\x1d!\x11\x1bEPLANCHA" not in datos  # (las órdenes van antes del texto, no pegadas al revés)
    assert b"\x1d!\x11\x1bE\x01PLANCHA" in datos
    # Los platillos: doble de alto y de ancho, negritas y más espacio entre renglones; lo de la cocinera igual, abajo
    assert b"\x1d!\x11\x1bE\x01\x1b3F1 Chilaq. pollo/\n  frijoles\n2 P.empan./arroz\n1 P.empan./arroz\n  * MUY DORADA\n" in datos
    assert datos.endswith(b"\x1b2\n\n\n\n")  # Regresa el espacio normal y avanza para cortar


def test_acentos_y_n_con_tilde():
    datos = tickets_de_comandas([{"estacion": "Guisados del día", "titulo": "Notaría", "lineas": [
        {"cantidad": 1, "texto": "Consomé de pollo", "variantes": []}]}], "Señora", ahora=AHORA)
    texto = "\n".join(_renglones(datos))
    assert "GUISADOS DEL DÍA" in texto and "Consomé" in texto


def test_comanda_vacia_no_imprime_nada():
    assert tickets_de_comandas([{"titulo": "x", "lineas": []}], "") == b"\x1b@\x1bt\x02"


@pytest.fixture
def cliente(monkeypatch):
    app.dependency_overrides[get_personal] = lambda: Personal(user_id="u1", restaurante_id="r1", rol="COCINERO")
    mandados = []
    monkeypatch.setattr(ruta, "mandar_a_la_impresora", lambda impresora_, datos: mandados.append((impresora_, datos)))
    yield TestClient(app), mandados
    app.dependency_overrides.clear()


def test_imprimir_manda_a_la_impresora_configurada(cliente, monkeypatch):
    c, mandados = cliente
    monkeypatch.setattr(ruta.settings, "IMPRESORA_COMANDAS", "Comandas 58mm")
    r = c.post("/api/v1/admin/impresora/comandas", json={"comandas": [COMANDA], "negocio": "N", "ancho": 58})
    assert r.status_code == 200 and r.json() == {"impreso": True}
    assert mandados[0][0] == "Comandas 58mm" and b"PLANCHA" in mandados[0][1]


def test_sin_nada_que_imprimir(cliente):
    c, mandados = cliente
    r = c.post("/api/v1/admin/impresora/comandas", json={"comandas": [{"titulo": "x", "lineas": []}]})
    assert r.status_code == 400 and not mandados


def test_si_la_impresora_no_responde_se_avisa(cliente, monkeypatch):
    c, _ = cliente

    def falla(*_):
        raise ImpresoraError("La impresora no respondió")

    monkeypatch.setattr(ruta, "mandar_a_la_impresora", falla)
    r = c.post("/api/v1/admin/impresora/comandas", json={"comandas": [COMANDA]})
    assert r.status_code == 503 and r.json()["detail"] == "La impresora no respondió"


def test_fuera_de_windows_avisa_en_vez_de_tronar(monkeypatch):
    monkeypatch.setattr(impresora.sys, "platform", "linux")
    with pytest.raises(ImpresoraError):
        impresora.mandar_a_la_impresora("X", b"hola")


def test_sin_sesion_no_imprime():
    assert TestClient(app).post("/api/v1/admin/impresora/comandas", json={"comandas": [COMANDA]}).status_code in (401, 403)
