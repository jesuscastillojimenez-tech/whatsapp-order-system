"""Hora pico: "Con gusto, ya quedó anotado su pedido" si la dueña no contesta (30/11)."""
import asyncio
from datetime import datetime, timezone

from app.services import acuse

ZONA = "America/Mexico_City"  # 19:00 UTC = 13:00 en México


def _ahora(hhmm_utc: str) -> datetime:
    h, m = hhmm_utc.split(":")
    return datetime(2026, 11, 30, int(h), int(m), tzinfo=timezone.utc)


def _msg(rol: str, texto: str, hhmm_utc: str) -> dict:
    return {"rol": rol, "texto": texto, "ts": _ahora(hhmm_utc).isoformat()}


PEDIDO = _msg("cliente", "Me manda una pechuga en crema con arroz y consomé", "19:00")


def test_hora_pico_de_12_a_4():
    assert acuse.en_hora_pico(_ahora("18:00"), ZONA, "12:00", "16:00")       # 12:00
    assert acuse.en_hora_pico(_ahora("21:59"), ZONA, "12:00", "16:00")       # 15:59
    assert not acuse.en_hora_pico(_ahora("17:59"), ZONA, "12:00", "16:00")   # 11:59
    assert not acuse.en_hora_pico(_ahora("22:00"), ZONA, "12:00", "16:00")   # 16:00


def test_responde_si_la_duena_no_ha_contestado():
    assert acuse.por_que_no([PEDIDO], _ahora("19:02"), ZONA, "📋 Como siempre: lugar ACME", None) is None
    # Aunque después el cliente haya dicho "gracias"
    assert acuse.por_que_no([PEDIDO, _msg("cliente", "Gracias", "19:01")], _ahora("19:02"), ZONA, None, None) is None


def test_no_responde_si_la_duena_ya_contesto():
    platica = [PEDIDO, _msg("duena", "Con gusto", "19:01")]
    assert "ya le contestó" in acuse.por_que_no(platica, _ahora("19:02"), ZONA, None, None)
    # Una nota interna del panel no es una respuesta al cliente
    interna = [PEDIDO, _msg("duena", "(Aviso del panel: se acepta el pedido de Milanesa de pollo)", "19:01")]
    assert acuse.por_que_no(interna, _ahora("19:02"), ZONA, None, None) is None
    # Si después de su respuesta el cliente vuelve a escribir y nadie le contesta, sí
    assert acuse.por_que_no(platica + [_msg("cliente", "Que sea con espagueti", "19:03")], _ahora("19:05"), ZONA, None, None) is None


def test_no_responde_dos_veces_al_mismo_mensaje():
    assert "ya se le respondió" in acuse.por_que_no([PEDIDO], _ahora("19:02"), ZONA, None, PEDIDO["ts"])
    # Lo que el sistema ya le mandó queda en la plática y cuenta como contestado
    platica = [PEDIDO, _msg("duena", "(Respuesta automática) Con gusto 😊 ya quedó anotado su pedido", "19:02")]
    assert "ya le contestó" in acuse.por_que_no(platica, _ahora("19:04"), ZONA, None, None)


def test_no_responde_si_al_pedido_le_falta_algo():
    for notas in ("⚠ Revisar: no dijo el lugar", "⚠ Revisar: pidió milanesa de pollo y no está en el menú de hoy",
                  "⚠ Revisar: no dijo sopa (Consomé o Sopa de fideo)", "1 comida SIN ANOTAR: no se supo qué guisado; ⚠ Revisar"):
        assert "por revisar" in acuse.por_que_no([PEDIDO], _ahora("19:02"), ZONA, notas, None)


def test_no_responde_fuera_de_la_hora_pico_ni_a_mensajes_viejos():
    temprano = _msg("cliente", "Una pechuga en crema", "16:30")  # 10:30 de la mañana
    assert "hora pico" in acuse.por_que_no([temprano], _ahora("16:32"), ZONA, None, None)
    # Lo que llega junto al escanear el QR (mensajes de hace rato) no se contesta
    assert "viejo" in acuse.por_que_no([PEDIDO], _ahora("19:20"), ZONA, None, None)
    assert "no ha escrito" in acuse.por_que_no([_msg("duena", "Buen día", "19:00")], _ahora("19:02"), ZONA, None, None)


def test_manda_un_texto_fijo_y_lo_recuerda(monkeypatch):
    from app.services import avisar_bajar, cola_salida

    class Cuenta:
        restaurante_id = "r1"
        bot_activo = True

    mandados = []

    async def mandar(cuenta, telefono, jid, texto, etiqueta):
        mandados.append((telefono, jid, texto, etiqueta))
        return True

    monkeypatch.setattr(acuse.evolution, "cuenta_por_instancia", lambda instancia: Cuenta())
    monkeypatch.setattr(acuse, "_datos", lambda cuenta, tel: {"zona": ZONA, "historial": [PEDIDO], "pedido": {"folio": 7, "estado": "RECIBIDO", "notas": None}})
    monkeypatch.setattr(acuse, "datetime", type("Reloj", (datetime,), {"now": classmethod(lambda cls, tz=None: _ahora("19:02"))}))
    monkeypatch.setattr(avisar_bajar, "jid_para", lambda tel: f"{tel}@s.whatsapp.net")
    monkeypatch.setattr(cola_salida.cola, "mandar_aviso", mandar)
    acuse._respondidos.clear()
    acuse._mandados.clear()

    assert asyncio.run(acuse.responder("inst", "5215511111111"))
    assert len(mandados) == 1 and mandados[0][2] in acuse.TEXTOS and mandados[0][3] == "Respuesta automática"
    # Otra vez sin mensaje nuevo del cliente: ya no manda nada
    assert not asyncio.run(acuse.responder("inst", "5215511111111"))
    assert len(mandados) == 1


def test_no_manda_si_el_pedido_se_cancelo(monkeypatch):
    class Cuenta:
        restaurante_id = "r1"
        bot_activo = True

    monkeypatch.setattr(acuse.evolution, "cuenta_por_instancia", lambda instancia: Cuenta())
    monkeypatch.setattr(acuse, "_datos", lambda cuenta, tel: {"zona": ZONA, "historial": [PEDIDO], "pedido": {"folio": 7, "estado": "CANCELADO", "notas": None}})
    assert not asyncio.run(acuse.responder("inst", "5215522222222"))
