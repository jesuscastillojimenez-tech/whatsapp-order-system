"""Empaque → "📣 Avisar que bajen" (27/11)."""
import asyncio

from app.services import avisar_bajar
from app.services.cola_salida import cola


def test_un_mensaje_por_chat_y_sin_repetir_lo_ya_avisado():
    pedidos = [
        {"id": "p1", "cliente_telefono": "5215511111111"},
        {"id": "p2", "cliente_telefono": "5215511111111"},  # Mismo chat, otro pedido: un solo mensaje
        {"id": "p3", "cliente_telefono": "5215522222222"},
        {"id": "p4", "cliente_telefono": "lid:999"},
        {"id": "p5", "cliente_telefono": None},
    ]
    chats, saltados = avisar_bajar.chats_a_avisar(pedidos, {"p3": "13:00"}, repetir=False)
    assert chats == [
        {"telefono": "5215511111111", "pedido_ids": ["p1", "p2"]},
        {"telefono": "lid:999", "pedido_ids": ["p4"]},
    ]
    assert saltados == 1
    chats, saltados = avisar_bajar.chats_a_avisar(pedidos, {"p3": "13:00"}, repetir=True)
    assert [c["telefono"] for c in chats] == ["5215511111111", "5215522222222", "lid:999"] and saltados == 0


def test_recuerda_solo_lo_de_hoy(tmp_path, monkeypatch):
    monkeypatch.setattr(avisar_bajar.settings, "AVISOS_BAJAR_ARCHIVO", str(tmp_path / "avisos.json"))
    avisar_bajar.anotar_avisados("2026-11-26", ["viejo"], "14:00")
    avisar_bajar.anotar_avisados("2026-11-27", ["p1", "p2"], "13:05")
    assert avisar_bajar.avisados_hoy("2026-11-27") == {"p1": "13:05", "p2": "13:05"}
    assert avisar_bajar.avisados_hoy("2026-11-26") == {}


def test_prefiere_el_numero_y_si_no_el_codigo(monkeypatch):
    import app.services.whatsapp_evolution as evolution
    monkeypatch.setattr(evolution, "mapa_lid_a_telefono", lambda: {"777": "5215533333333"})
    assert avisar_bajar.jid_para("5215533333333") == "5215533333333@s.whatsapp.net"
    assert avisar_bajar.jid_para("lid:777") == "5215533333333@s.whatsapp.net"
    assert avisar_bajar.jid_para("lid:888") == "888@lid"


def test_lo_mandado_cuenta_como_del_bot_y_queda_en_la_platica(monkeypatch):
    from app.services import cola_salida

    anotado, registrados = [], []
    escribiendo = []
    monkeypatch.setattr(cola_salida.evolution, "mostrar_escribiendo", lambda cuenta, jid, ms: escribiendo.append((jid, ms)))
    monkeypatch.setattr(cola_salida.evolution, "enviar_texto", lambda cuenta, jid, texto, *a: "ID-AVISO")
    monkeypatch.setattr(cola_salida.conversaciones, "registrar_mensaje_nuevo", lambda mid, rid: registrados.append(mid) or True)
    monkeypatch.setattr(cola_salida.conversaciones, "anotar", lambda rid, tel, rol, texto, mid=None: anotado.append((tel, rol, texto, mid)))

    class Cuenta:
        restaurante_id = "r1"

    ok = asyncio.run(cola.mandar_aviso(Cuenta(), "5215511111111", "5215511111111@s.whatsapp.net", "Baja por tu pedido"))
    assert ok
    assert cola.es_del_bot("ID-AVISO", None)
    assert registrados == ["ID-AVISO"]
    assert len(escribiendo) == 1 and 1000 <= escribiendo[0][1] <= 1600  # Sale "escribiendo…" antes
    assert anotado == [("5215511111111", "duena", "(Aviso desde Empaque) Baja por tu pedido", "ID-AVISO")]


def test_si_evolution_falla_no_se_marca(monkeypatch):
    from app.services import cola_salida

    monkeypatch.setattr(cola_salida.evolution, "mostrar_escribiendo", lambda *a: None)
    monkeypatch.setattr(cola_salida.evolution, "enviar_texto", lambda *a: None)

    class Cuenta:
        restaurante_id = "r1"

    assert asyncio.run(cola.mandar_aviso(Cuenta(), "521", "521@s.whatsapp.net", "x")) is False
