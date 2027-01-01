"""Candado de las ventas: la contraseña se revisa en el backend."""
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import ventas
from app.core.auth import Personal, get_admin
from app.main import app

URL = "/api/v1/admin/ventas/abrir"


@pytest.fixture
def cliente(monkeypatch):
    app.dependency_overrides[get_admin] = lambda: Personal(user_id="u1", restaurante_id="r1", rol="ADMIN")
    monkeypatch.setattr(ventas.settings, "PANEL_CLAVE_VENTAS", "clave-de-prueba")

    async def sin_espera(s):
        return None

    monkeypatch.setattr(ventas.asyncio, "sleep", sin_espera)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_con_la_contrasena_correcta_se_abre(cliente):
    r = cliente.post(URL, json={"clave": " clave-de-prueba "})
    assert r.status_code == 200 and r.json() == {"abierto": True}


def test_con_otra_contrasena_no(cliente):
    r = cliente.post(URL, json={"clave": "comedor"})
    assert r.status_code == 403 and r.json()["detail"] == "Contraseña incorrecta"


def test_sin_contrasena_configurada_no_se_abre_nunca(cliente, monkeypatch):
    monkeypatch.setattr(ventas.settings, "PANEL_CLAVE_VENTAS", "")
    assert cliente.post(URL, json={"clave": ""}).status_code == 503


def test_sin_sesion_no_se_puede_ni_intentar():
    app.dependency_overrides.clear()
    assert TestClient(app).post(URL, json={"clave": "clave-de-prueba"}).status_code in (401, 403)


def test_cancelar_un_pedido_exige_sesion():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).post("/api/v1/admin/pedidos/abc/cancelar").status_code in (401, 403)
