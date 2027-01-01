"""Clientes que esperan a la dueña: "sí llegamos", "no llegamos", pausas y lo que lee el bot mientras calla."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.services import ai_service, conversaciones, espera
from app.services.conversaciones import Conversacion
from app.services.whatsapp_evolution import CuentaWhatsApp


class TablaFalsa:
    """Imita lo mínimo del cliente de Supabase sobre una lista de filas."""

    def __init__(self, filas: list[dict]):
        self.filas = filas
        self._filtros: list[tuple[str, object]] = []
        self._cambio: dict | None = None
        self._nueva: dict | None = None

    def select(self, *a): return self
    def limit(self, *a): return self
    def order(self, *a, **k): return self

    def eq(self, campo, valor):
        self._filtros.append((campo, valor))
        return self

    def update(self, cambio):
        self._cambio = cambio
        return self

    def insert(self, fila):
        self._nueva = {"id": f"nuevo-{len(self.filas) + 1}", **fila}
        return self

    def upsert(self, fila, on_conflict=None):
        self._nueva = fila
        self._upsert = on_conflict
        return self

    def execute(self):
        coinciden = [f for f in self.filas if all(f.get(c) == v for c, v in self._filtros)]
        if self._nueva is not None:
            claves = getattr(self, "_upsert", None)
            if claves:
                campos = claves.split(",")
                previa = next((f for f in self.filas if all(f.get(c) == self._nueva.get(c) for c in campos)), None)
                if previa:
                    previa.update(self._nueva)
                    return type("R", (), {"data": [previa]})()
            self.filas.append(self._nueva)
            return type("R", (), {"data": [self._nueva]})()
        if self._cambio is not None:
            for f in coinciden:
                f.update(self._cambio)
        return type("R", (), {"data": coinciden})()


@pytest.fixture
def base(monkeypatch):
    tablas = {"sedes_entrega": [], "conversaciones": []}
    falsa = lambda nombre: TablaFalsa(tablas.setdefault(nombre, []))
    monkeypatch.setattr(espera.supabase, "table", falsa)
    monkeypatch.setattr(conversaciones.supabase, "table", falsa)
    monkeypatch.setattr(espera, "cuenta_por_restaurante", lambda rid: CuentaWhatsApp(rid, "cocina_r1"))
    return tablas


def conversacion_en_espera(tablas, lugar="Despacho 5° Familiar"):
    hasta = (datetime.now(timezone.utc) + timedelta(minutes=60)).isoformat()
    tablas["conversaciones"].append({
        "restaurante_id": "r1", "telefono": "521", "pausado_hasta": hasta, "borrador": None,
        "historial": [
            {"rol": "cliente", "texto": "2 corridas con mole al despacho 5 familiar a las 2"},
            {"rol": "asistente", "texto": f"Déjame confirmar si llegamos a {lugar} y ahorita te aviso 🙏"},
        ],
    })


# --- Leer el lugar pendiente ---

def test_lugar_pendiente_sale_del_ultimo_aviso():
    historial = [{"rol": "cliente", "texto": "x"}, {"rol": "asistente", "texto": "Déjame confirmar si llegamos a Despacho 5° Familiar y ahorita te aviso 🙏"}]
    assert espera.lugar_pendiente(historial) == "Despacho 5° Familiar"
    # Si después el bot ya dijo otra cosa, ya no está esperando
    assert espera.lugar_pendiente(historial + [{"rol": "asistente", "texto": "¡Listo!"}]) is None
    # Los mensajes del cliente o de la dueña después del aviso no cuentan
    assert espera.lugar_pendiente(historial + [{"rol": "cliente", "texto": "ok"}, {"rol": "duena", "texto": "sí llegamos"}]) == "Despacho 5° Familiar"
    assert espera.lugar_pendiente([]) is None


# --- Sí llegamos ---

def test_si_llegamos_agrega_el_lugar_quita_la_pausa_y_pide_retomar(base):
    conversacion_en_espera(base)
    d = espera.si_llegamos("r1", "521")
    assert base["sedes_entrega"] == [{"id": "nuevo-1", "restaurante_id": "r1", "nombre": "Despacho 5° Familiar", "activa": True}]
    assert base["conversaciones"][0]["pausado_hasta"] is None
    assert d.instancia == "cocina_r1" and d.lugar == "Despacho 5° Familiar" and d.texto_fijo is None
    assert "SÍ entregan en \"Despacho 5° Familiar\"" in d.aviso and "¡Sí llegamos!" in d.aviso


def test_si_llegamos_reactiva_un_lugar_apagado_en_vez_de_duplicarlo(base):
    base["sedes_entrega"].append({"id": "s-viejo", "restaurante_id": "r1", "nombre": "despacho 5 familiar", "activa": False})
    conversacion_en_espera(base)
    d = espera.si_llegamos("r1", "521")
    assert len(base["sedes_entrega"]) == 1 and base["sedes_entrega"][0]["activa"] is True
    assert d.lugar == "despacho 5 familiar"


def test_no_llegamos_avisa_al_cliente_sin_agregar_el_lugar(base):
    conversacion_en_espera(base)
    d = espera.no_llegamos("r1", "521")
    assert base["sedes_entrega"] == []
    assert base["conversaciones"][0]["pausado_hasta"] is None
    assert d.texto_fijo == "Una disculpa 🙏 por ahora no llegamos a Despacho 5° Familiar. Si te queda bien otro lugar, dime y con gusto te lo llevamos."
    assert d.aviso is None


def test_sin_lugar_pendiente_o_sin_whatsapp_da_error(base, monkeypatch):
    base["conversaciones"].append({"restaurante_id": "r1", "telefono": "999", "historial": [], "borrador": None})
    with pytest.raises(espera.SinLugarPendiente):
        espera.si_llegamos("r1", "999")
    monkeypatch.setattr(espera, "cuenta_por_restaurante", lambda rid: None)
    with pytest.raises(espera.WhatsAppSinConectar):
        espera.no_llegamos("r1", "999")


# --- Pausas y plática guardada ---

def test_la_pausa_de_la_duena_no_recorta_una_pausa_mas_larga(base):
    conversacion_en_espera(base)
    antes = base["conversaciones"][0]["pausado_hasta"]
    conversaciones.pausar("r1", "521", 5)
    assert base["conversaciones"][0]["pausado_hasta"] == antes
    conversaciones.pausar("r1", "521", 120)
    assert base["conversaciones"][0]["pausado_hasta"] > antes


def test_anotar_guarda_sin_contestar(base):
    conversacion_en_espera(base)
    conversaciones.anotar("r1", "521", "duena", "Sí llegamos, ahorita te lo mando")
    historial = base["conversaciones"][0]["historial"]
    assert historial[-1]["rol"] == "duena" and historial[-1]["texto"] == "Sí llegamos, ahorita te lo mando"
    assert "ts" in historial[-1]


def test_la_ia_ve_a_la_duena_y_el_aviso_del_sistema(monkeypatch):
    vistos = []

    def generar(contenido, instrucciones, **k):
        vistos.append(contenido[0].parts[0].text)
        return ai_service.RespuestaIA(accion="RESPONDER", mensaje="ok", transcripcion_audio=None, pedido=None)

    monkeypatch.setattr(ai_service, "_generar", generar)
    historial = [{"rol": "cliente", "texto": "al despacho"}, {"rol": "duena", "texto": "sí llegamos, son $90"}]
    ai_service.interpretar(negocio="X", ahora_local=datetime.now(), catalogo={}, cliente=None, historial=historial,
                           borrador=None, textos=[], audios=[], aviso_sistema="Retoma el pedido")
    texto = vistos[0]
    assert "La dueña: sí llegamos, son $90" in texto
    assert "(sin mensajes nuevos)" in texto
    assert "AVISO DEL SISTEMA (no lo escribió el cliente): Retoma el pedido" in texto


# --- Endpoints ---

def test_endpoints_nuevos_exigen_sesion():
    from app.main import app
    cliente = TestClient(app)
    for ruta in ("/api/v1/admin/whatsapp/en-espera/521/si-llegamos", "/api/v1/admin/whatsapp/en-espera/521/no-llegamos"):
        assert cliente.post(ruta).status_code in (401, 403)


def test_si_llegamos_encola_al_cliente(monkeypatch):
    from app.api.v1 import whatsapp
    from app.core.auth import Personal, get_admin
    from app.main import app

    encolados = []
    monkeypatch.setattr(whatsapp.espera, "si_llegamos", lambda rid, tel: espera.Decision("cocina_r1", tel, "Despacho", aviso="retoma"))
    monkeypatch.setattr(whatsapp.cola, "encolar", lambda t: encolados.append(t))
    app.dependency_overrides[get_admin] = lambda: Personal("u1", "r1", "ADMIN")
    try:
        res = TestClient(app).post("/api/v1/admin/whatsapp/en-espera/521/si-llegamos")
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 200 and res.json() == {"telefono": "521", "lugar": "Despacho"}
    t = encolados[0]
    assert (t.instancia, t.telefono, t.remote_jid, t.mensajes, t.aviso) == ("cocina_r1", "521", "521", [], "retoma")


def test_pedido_a_mano_guarda_el_canal(monkeypatch):
    from app.api import orders
    from app.core.auth import Personal, get_personal
    from app.main import app

    creados = []
    monkeypatch.setattr(orders.pedidos, "datos_restaurante", lambda rid: {"zona_horaria": "America/Mexico_City"})
    monkeypatch.setattr(orders.pedidos, "crear", lambda **k: creados.append(k) or {"pedido_id": "p1", "folio": 7, "total": 85, "lineas": []})
    app.dependency_overrides[get_personal] = lambda: Personal("u1", "r1", "ADMIN")
    try:
        cliente = TestClient(app)
        base = {"sede_id": "s1", "paquetes": [{"paquete_id": "pq", "cantidad": 1, "selecciones": []}]}
        assert cliente.post("/api/v1/admin/manual-order", json={**base, "canal": "WHATSAPP"}).status_code == 200
        assert cliente.post("/api/v1/admin/manual-order", json=base).status_code == 200
        assert cliente.post("/api/v1/admin/manual-order", json={**base, "canal": "OTRO"}).status_code == 422
    finally:
        app.dependency_overrides.clear()
    assert [c["canal"] for c in creados] == ["WHATSAPP", "MOSTRADOR"]
