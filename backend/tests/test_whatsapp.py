"""Pruebas de la conexión por Evolution API y del comportamiento humano del bot."""
import asyncio
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.services import cola_salida, humano
from app.services.bot import MensajeEntrante
from app.services.cola_salida import ColaSalida, Trabajo
from app.services.whatsapp_evolution import CuentaWhatsApp, secreto_valido

CDMX = "America/Mexico_City"
L_V = {"dias": [1, 2, 3, 4, 5], "inicio": "09:30", "fin": "19:00"}


# --- Horario ---

@pytest.mark.parametrize("fecha, esperado", [
    (datetime(2026, 11, 10, 9, 30), True),    # Martes al abrir
    (datetime(2026, 11, 10, 18, 59), True),   # Martes justo antes de cerrar
    (datetime(2026, 11, 10, 9, 0), False),    # Martes antes de abrir
    (datetime(2026, 11, 10, 19, 0), False),   # Martes a la hora de cierre
    (datetime(2026, 11, 10, 19, 30), False),  # Martes en la noche
    (datetime(2026, 11, 14, 12, 0), False),   # Sábado a mediodía
    (datetime(2026, 11, 15, 12, 0), False),   # Domingo
])
def test_horario_lunes_a_viernes(fecha, esperado):
    assert humano.en_horario(L_V, CDMX, fecha.replace(tzinfo=ZoneInfo(CDMX))) is esperado


def test_horario_se_juzga_en_la_zona_del_restaurante():
    # 15:30 UTC = 9:30 en CDMX (abierto); 02:00 UTC del miércoles = 20:00 del martes en CDMX (cerrado)
    assert humano.en_horario(L_V, CDMX, datetime(2026, 11, 10, 15, 30, tzinfo=timezone.utc))
    assert not humano.en_horario(L_V, CDMX, datetime(2026, 11, 11, 2, 0, tzinfo=timezone.utc))


def test_horario_vacio_usa_el_de_la_fonda():
    assert humano.en_horario(None, CDMX, datetime(2026, 11, 10, 12, 0, tzinfo=ZoneInfo(CDMX)))
    assert not humano.en_horario(None, CDMX, datetime(2026, 11, 14, 12, 0, tzinfo=ZoneInfo(CDMX)))
    assert humano.describir_horario(None) == "L-V 09:30–19:00"


# --- Tiempos y forma de los mensajes ---

def test_tiempos_humanos_dentro_de_sus_limites():
    for _ in range(200):
        assert 2 <= humano.pausa_lectura() <= 8
        assert 4 <= humano.hueco_entre_respuestas() <= 12
        assert 2 <= humano.duracion_escritura("ok") <= 14
        assert humano.duracion_escritura("x" * 5000) == 14
    # Un texto más largo tarda más en "escribirse" (en promedio)
    corto = sum(humano.duracion_escritura("x" * 20) for _ in range(50))
    largo = sum(humano.duracion_escritura("x" * 50) for _ in range(50))
    assert largo > corto


def test_burbujas():
    assert humano.partir_en_burbujas("¡Hola! ¿Qué te preparo?") == ["¡Hola! ¿Qué te preparo?"]
    assert humano.partir_en_burbujas("") == []
    sin_parrafos = "x" * 600
    assert humano.partir_en_burbujas(sin_parrafos) == [sin_parrafos]

    parrafos = ["Va, te lo anoto.", "2x Comida corrida — $170.00\n" + ("detalle " * 30).strip(), "1x Refresco — $25.00",
                "Total: $195.00", "¿Lo confirmo? Responde *sí* y lo mando a cocina."]
    burbujas = humano.partir_en_burbujas("\n\n".join(parrafos))
    assert len(burbujas) == 3
    assert burbujas[0] == parrafos[0] and burbujas[-1] == parrafos[-1]
    assert "\n\n".join(burbujas) == "\n\n".join(parrafos)  # No se pierde ni se inventa nada


@pytest.mark.parametrize("jid, privado", [
    ("5215511111111@s.whatsapp.net", True),
    ("123456789012345@lid", True),
    ("120363000000000000@g.us", False),
    ("status@broadcast", False),
    ("120363000000000000@newsletter", False),
    ("1234567890@broadcast", False),
    (None, False),
])
def test_solo_chats_privados(jid, privado):
    assert humano.es_chat_privado(jid) is privado


def test_telefono_de_key():
    assert humano.telefono_de_key({"remoteJid": "5215511111111@s.whatsapp.net"}) == "5215511111111"
    assert humano.telefono_de_key({"remoteJid": "5215511111111:12@s.whatsapp.net"}) == "5215511111111"
    assert humano.telefono_de_key({"remoteJid": "999@lid", "senderPn": "5215522222222@s.whatsapp.net"}) == "5215522222222"
    assert humano.telefono_de_key({"remoteJid": "999@lid", "remoteJidAlt": "5215533333333@s.whatsapp.net"}) == "5215533333333"
    assert humano.telefono_de_key({"remoteJid": "999@lid"}) is None


def test_fusible_corta_al_llegar_al_limite():
    f = humano.Fusible(max_hora=3, max_dia=4, max_cliente_hora=2)
    assert f.permitir("i", "ana", 0)
    f.registrar("i", "ana", 0)
    f.registrar("i", "ana", 1)
    assert not f.permitir("i", "ana", 2)           # Ana ya tuvo 2 en la hora
    assert f.permitir("i", "luis", 2)
    f.registrar("i", "luis", 2)
    assert not f.permitir("i", "pepe", 3)          # 3 en la última hora para todo el número
    assert f.permitir("i", "ana", 3601)            # Pasó la hora
    f.registrar("i", "pepe", 3601)
    assert not f.permitir("i", "beto", 3602)       # 4 en el día


def test_secreto_del_webhook():
    assert secreto_valido("secreto-de-prueba")
    assert not secreto_valido("otro")
    assert not secreto_valido("")


# --- Webhook ---

URL = "/api/v1/webhooks/evolution/secreto-de-prueba"
CLIENTE_JID = "5215511111111@s.whatsapp.net"


def _evento(jid=CLIENTE_JID, texto="Hola, ¿qué hay hoy?", msg_id="M1", from_me=False, ts=None,
            key_extra=None, mensaje=None, tipo="conversation", instancia="cocina_r1"):
    key = {"remoteJid": jid, "fromMe": from_me, "id": msg_id, **(key_extra or {})}
    return {
        "event": "messages.upsert",
        "instance": instancia,
        "data": {
            "key": key,
            "pushName": "Ana",
            "message": mensaje if mensaje is not None else {"conversation": texto},
            "messageType": tipo,
            "messageTimestamp": int(ts if ts is not None else time.time()),
        },
    }


@pytest.fixture
def api(monkeypatch):
    from app.api.v1 import webhooks
    from app.main import app

    estado = {
        "cuenta": CuentaWhatsApp("r1", "cocina_r1"),
        "vistos": set(),
        "pausados": set(),
        "pausas": [],
        "encolados": [],
        "anotados": [],
    }
    monkeypatch.setattr(webhooks.settings, "BOT_MODO", "conversar")  # Estas pruebas son del modo que contesta
    monkeypatch.setattr(webhooks, "cuenta_por_instancia", lambda i: estado["cuenta"] if i == "cocina_r1" else None)
    monkeypatch.setattr(webhooks.pedidos, "datos_restaurante", lambda rid: {"zona_horaria": CDMX})
    monkeypatch.setattr(humano, "en_horario", lambda horario, zona, ahora=None: True)

    def registrar(msg_id, rid):
        nuevo = msg_id not in estado["vistos"]
        estado["vistos"].add(msg_id)
        return nuevo

    monkeypatch.setattr(webhooks.conversaciones, "registrar_mensaje_nuevo", registrar)
    monkeypatch.setattr(webhooks.conversaciones, "esta_pausado", lambda rid, tel: tel in estado["pausados"])
    monkeypatch.setattr(webhooks.conversaciones, "pausar", lambda rid, tel, minutos: estado["pausas"].append((tel, minutos)))
    monkeypatch.setattr(webhooks.cola, "es_del_bot", lambda msg_id, jid, tel=None: msg_id == "BOT1")
    monkeypatch.setattr(webhooks.conversaciones, "anotar", lambda rid, tel, rol, texto: estado["anotados"].append((rol, texto)))
    monkeypatch.setattr(webhooks.agrupador, "agregar", lambda clave, evento: estado["encolados"].append((clave, evento)))
    return TestClient(app), estado


def test_webhook_con_secreto_incorrecto_se_rechaza(api):
    cliente, estado = api
    res = cliente.post("/api/v1/webhooks/evolution/otro", json=_evento())
    assert res.status_code == 401 and estado["encolados"] == []


def test_mensaje_en_horario_se_encola_una_sola_vez(api):
    cliente, estado = api
    for _ in range(2):  # Evolution puede repetir el evento
        assert cliente.post(URL, json=_evento()).status_code == 200
    assert len(estado["encolados"]) == 1
    clave, evento = estado["encolados"][0]
    assert clave == ("cocina_r1", "5215511111111")
    assert evento.texto == "Hola, ¿qué hay hoy?" and evento.nombre_perfil == "Ana" and evento.remote_jid == CLIENTE_JID


@pytest.mark.parametrize("jid", ["120363000000000000@g.us", "status@broadcast", "120363000000000000@newsletter"])
def test_grupos_estados_y_canales_se_ignoran(api, jid):
    cliente, estado = api
    cliente.post(URL, json=_evento(jid=jid, key_extra={"participant": CLIENTE_JID}))
    assert estado["encolados"] == [] and estado["pausas"] == []


def test_fuera_de_horario_no_se_toca(api, monkeypatch):
    cliente, estado = api
    monkeypatch.setattr(humano, "en_horario", lambda horario, zona, ahora=None: False)
    cliente.post(URL, json=_evento())
    assert estado["encolados"] == [] and estado["vistos"] == set()


def test_mensaje_de_antes_de_abrir_no_se_contesta(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    monkeypatch.setattr(webhooks, "_desde_apertura", lambda cuenta: time.time() - 2 * 3600)  # Abrió hace 2 h
    cliente.post(URL, json=_evento(ts=time.time() - 3 * 3600))  # Antes de abrir (o de ayer)
    assert estado["encolados"] == []


def test_mensaje_atrasado_de_hoy_si_se_contesta(api, monkeypatch):
    # P. ej. llegó con la compu apagada: es de hoy y después de abrir
    from app.api.v1 import webhooks
    cliente, estado = api
    monkeypatch.setattr(webhooks, "_desde_apertura", lambda cuenta: time.time() - 2 * 3600)
    cliente.post(URL, json=_evento(ts=time.time() - 3600))
    assert len(estado["encolados"]) == 1


def test_sin_leer_desde_apertura_vuelve_la_regla_de_10_minutos(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    monkeypatch.setattr(webhooks.settings, "BOT_LEER_DESDE_APERTURA", False)
    cliente.post(URL, json=_evento(ts=time.time() - 3600))
    assert estado["encolados"] == []


def test_inicio_de_hoy_en_la_zona_del_restaurante():
    ahora = datetime(2026, 11, 13, 18, 0, tzinfo=timezone.utc)  # 12:00 en CDMX
    inicio = humano.inicio_de_hoy(L_V, CDMX, ahora)
    assert (inicio.hour, inicio.minute, inicio.date().isoformat()) == (9, 30, "2026-11-13")
    assert inicio.utcoffset() == ZoneInfo(CDMX).utcoffset(datetime(2026, 11, 13, 12, 0))


def _historial(*mensajes):
    """Evento MESSAGES_SET de Evolution (historial al vincular). mensajes: (jid, id, de_la_duena, texto, hace_segundos)."""
    return {"event": "messages.set", "instance": "cocina_r1", "data": [
        {"key": {"remoteJid": jid, "fromMe": duena, "id": mid}, "pushName": "Ana",
         "message": {"conversation": texto}, "messageType": "conversation", "messageTimestamp": int(time.time() - hace)}
        for jid, mid, duena, texto, hace in mensajes
    ]}


def test_historial_al_vincular_atiende_lo_pendiente_de_hoy(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    monkeypatch.setattr(webhooks, "_desde_apertura", lambda cuenta: time.time() - 4 * 3600)
    otro = "5215599999999@s.whatsapp.net"
    luis = "5215577777777@s.whatsapp.net"
    cliente.post(URL, json=_historial(
        (CLIENTE_JID, "V1", False, "Ayer quería tacos", 5 * 3600),            # Antes de abrir: se ignora
        (CLIENTE_JID, "H1", False, "Hola, ¿hay comida corrida?", 3 * 3600),
        (CLIENTE_JID, "D1", True, "Sí, hay mole", 2 * 3600),                 # La dueña contestó...
        (CLIENTE_JID, "H2", False, "Mándame 2 a la oficina", 3600),          # ...pero el cliente siguió: pendiente
        (otro, "O1", False, "¿A qué hora cierran?", 2 * 3600),
        (otro, "O2", True, "A las 7", 3000),                                 # Lo último lo dijo la dueña: atendido
        (luis, "L1", False, "Quiero una corrida", 1800),                     # Nadie le contestó: pendiente
        ("120363000000000000@g.us", "G1", False, "Grupo", 600),              # Grupo: nunca
    ))
    pendientes = sorted((clave[1], e.texto) for clave, e in estado["encolados"])
    assert pendientes == [("5215511111111", "Mándame 2 a la oficina"), ("5215577777777", "Quiero una corrida")]
    # Lo que se habló hoy queda como contexto, una sola vez, también en el chat que ya estaba atendido
    assert sorted(estado["anotados"]) == sorted([
        ("cliente", "Hola, ¿hay comida corrida?"), ("duena", "Sí, hay mole"),
        ("cliente", "¿A qué hora cierran?"), ("duena", "A las 7"),
    ])
    assert estado["pausas"] == []  # Mensajes viejos de la dueña no pausan al cliente ahora


def test_historial_repetido_no_contesta_dos_veces(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    monkeypatch.setattr(webhooks, "_desde_apertura", lambda cuenta: time.time() - 4 * 3600)
    evento = _historial((CLIENTE_JID, "H1", False, "Una corrida porfa", 600))
    cliente.post(URL, json=evento)
    cliente.post(URL, json=evento)
    cliente.post(URL, json=_evento(msg_id="H1", texto="Una corrida porfa", ts=time.time() - 600))  # Y también por upsert
    assert len(estado["encolados"]) == 1


def test_historial_con_bot_apagado_no_hace_nada(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    monkeypatch.setattr(webhooks, "_desde_apertura", lambda cuenta: time.time() - 4 * 3600)
    estado["cuenta"] = CuentaWhatsApp("r1", "cocina_r1", bot_activo=False)
    cliente.post(URL, json=_historial((CLIENTE_JID, "H1", False, "Una corrida", 600)))
    assert estado["encolados"] == [] and estado["anotados"] == []


def test_instancia_desconocida_no_se_procesa(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(instancia="otra"))
    assert estado["encolados"] == []


def test_lid_usa_el_telefono_real(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(jid="999@lid", key_extra={"senderPn": "5215522222222@s.whatsapp.net"}))
    clave, evento = estado["encolados"][0]
    assert clave == ("cocina_r1", "5215522222222") and evento.remote_jid == "999@lid"


def test_si_contesta_la_duena_el_bot_se_pausa_5_minutos(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(from_me=True, msg_id="DUENA1", texto="Hola Ana, ahorita te lo mando"))
    assert estado["pausas"] == [("5215511111111", 5.0)]
    assert estado["encolados"] == []
    assert estado["anotados"] == [("duena", "Hola Ana, ahorita te lo mando")]  # El bot sabrá lo que dijo


def test_mensaje_del_propio_bot_no_pausa(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(from_me=True, msg_id="BOT1"))
    assert estado["pausas"] == [] and estado["encolados"] == [] and estado["anotados"] == []


def test_cliente_pausado_no_recibe_respuesta_del_bot(api):
    cliente, estado = api
    estado["pausados"].add("5215511111111")
    for _ in range(2):  # Repetido: se guarda una sola vez
        cliente.post(URL, json=_evento(texto="Es en el despacho 5, piso 3"))
    cliente.post(URL, json=_evento(msg_id="A9", tipo="audioMessage", mensaje={"audioMessage": {}}))
    assert estado["encolados"] == []  # El bot no contesta...
    assert estado["anotados"] == [("cliente", "Es en el despacho 5, piso 3"), ("cliente", "[nota de voz]")]  # ...pero lee


def test_bot_apagado_no_encola(api):
    cliente, estado = api
    estado["cuenta"] = CuentaWhatsApp("r1", "cocina_r1", bot_activo=False)
    cliente.post(URL, json=_evento())
    assert estado["encolados"] == []


def test_reacciones_y_stickers_se_ignoran(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(msg_id="R1", tipo="reactionMessage", mensaje={"reactionMessage": {"text": "👍"}}))
    cliente.post(URL, json=_evento(msg_id="S1", tipo="stickerMessage", mensaje={"stickerMessage": {}}))
    assert estado["encolados"] == []


def test_nota_de_voz_y_texto_largo(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(msg_id="A1", tipo="audioMessage", mensaje={"audioMessage": {"seconds": 4}}))
    cliente.post(URL, json=_evento(msg_id="T1", tipo="extendedTextMessage", mensaje={"extendedTextMessage": {"text": "2 corridas"}}))
    audio, texto = (e for _, e in estado["encolados"])
    assert audio.tipo == "audio" and audio.media_id == "A1"
    assert texto.tipo == "text" and texto.texto == "2 corridas"


def test_endpoints_de_admin_exigen_sesion(api):
    cliente, _ = api
    assert cliente.get("/api/v1/admin/whatsapp/estado").status_code in (401, 403)
    assert cliente.post("/api/v1/admin/whatsapp/conectar").status_code in (401, 403)
    assert cliente.put("/api/v1/admin/whatsapp/bot", json={"bot_activo": False}).status_code in (401, 403)
    assert cliente.get("/api/v1/admin/whatsapp/en-espera").status_code in (401, 403)
    assert cliente.post("/api/v1/admin/whatsapp/en-espera/521/reanudar").status_code in (401, 403)
    assert cliente.post("/api/v1/admin/manual-order", json={}).status_code in (401, 403)


# --- Cola de salida ---

def _mensaje(n=1):
    return MensajeEntrante(wa_message_id=f"M{n}", tipo="text", texto=f"mensaje {n}", remote_jid=CLIENTE_JID)


@pytest.fixture
def entorno_cola(monkeypatch):
    """Cola con tiempos en cero y Evolution/IA simulados. Mide cuántos clientes se atienden a la vez."""
    registro = {
        "cuenta": CuentaWhatsApp("r1", "cocina_r1"),
        "atendidos": [],
        "enviados": [],
        "leidos": [],
        "en_curso": 0,
        "max_en_curso": 0,
        "horario": lambda: True,
        "pausado": lambda: False,
    }
    candado = threading.Lock()

    for nombre in ("pausa_lectura", "duracion_escritura", "pausa_entre_burbujas", "hueco_entre_respuestas"):
        monkeypatch.setattr(humano, nombre, lambda *a: 0)
    monkeypatch.setattr(humano, "en_horario", lambda *a, **k: registro["horario"]())
    monkeypatch.setattr(cola_salida.evolution, "cuenta_por_instancia", lambda i: registro["cuenta"])
    monkeypatch.setattr(cola_salida, "_zona", lambda rid: CDMX)
    monkeypatch.setattr(cola_salida.conversaciones, "esta_pausado", lambda rid, tel: registro["pausado"]())
    monkeypatch.setattr(cola_salida.evolution, "mostrar_escribiendo", lambda *a: None)
    monkeypatch.setattr(cola_salida.evolution, "marcar_leido", lambda c, jid, ids: registro["leidos"].append(ids))

    def atender(cuenta, telefono, mensajes):
        with candado:
            registro["en_curso"] += 1
            registro["max_en_curso"] = max(registro["max_en_curso"], registro["en_curso"])
        time.sleep(0.02)
        with candado:
            registro["en_curso"] -= 1
        registro["atendidos"].append((telefono, [m.texto for m in mensajes]))
        return f"Respuesta para {telefono}"

    def enviar(cuenta, jid, texto, escribiendo_ms=0):
        registro["enviados"].append((jid, texto))
        return f"BOT-{len(registro['enviados'])}"

    monkeypatch.setattr(cola_salida.bot, "atender", atender)
    monkeypatch.setattr(cola_salida.evolution, "enviar_texto", enviar)
    return registro


def _correr(cola: ColaSalida, trabajos: list, esperar=lambda: True, limite=3.0):
    async def escenario():
        for t in trabajos:
            cola.encolar(t)
        cola.iniciar()
        inicio = time.monotonic()
        while (cola.pendientes or not esperar()) and time.monotonic() - inicio < limite:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)  # Deja terminar al que está en curso
        await cola.detener()

    asyncio.run(escenario())


def _fusible(**k):
    return humano.Fusible(max_hora=k.get("max_hora", 100), max_dia=100, max_cliente_hora=k.get("max_cliente_hora", 100))


def test_cola_atiende_de_uno_en_uno_y_en_orden(entorno_cola):
    cola = ColaSalida(_fusible())
    trabajos = [Trabajo("cocina_r1", tel, f"{tel}@s.whatsapp.net", [_mensaje()]) for tel in ("111", "222", "333")]
    _correr(cola, trabajos, esperar=lambda: len(entorno_cola["enviados"]) == 3)
    assert entorno_cola["max_en_curso"] == 1
    assert [t for t, _ in entorno_cola["atendidos"]] == ["111", "222", "333"]
    assert len(entorno_cola["enviados"]) == 3
    assert cola.es_del_bot("BOT-1", None)  # Recuerda lo que mandó para no confundirlo con la dueña


def test_cola_junta_mensajes_del_mismo_cliente(entorno_cola):
    cola = ColaSalida(_fusible())
    trabajos = [Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje(1)]), Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje(2)])]
    _correr(cola, trabajos, esperar=lambda: entorno_cola["enviados"])
    assert entorno_cola["atendidos"] == [("111", ["mensaje 1", "mensaje 2"])]
    assert entorno_cola["leidos"] == [["M1", "M2"]]


def test_si_cierra_el_horario_antes_de_enviar_no_se_manda(entorno_cola):
    respuestas = iter([True])  # Abierto al empezar, cerrado al momento de enviar
    entorno_cola["horario"] = lambda: next(respuestas, False)
    _correr(ColaSalida(_fusible()), [Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje()])],
            esperar=lambda: entorno_cola["atendidos"])
    assert entorno_cola["atendidos"] and entorno_cola["enviados"] == []


def test_si_la_duena_contesta_mientras_el_bot_escribe_no_se_manda(entorno_cola):
    respuestas = iter([False])
    entorno_cola["pausado"] = lambda: next(respuestas, True)
    _correr(ColaSalida(_fusible()), [Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje()])],
            esperar=lambda: entorno_cola["atendidos"])
    assert entorno_cola["enviados"] == []


def test_bot_apagado_no_contesta_aunque_ya_estuviera_formado(entorno_cola):
    entorno_cola["cuenta"] = CuentaWhatsApp("r1", "cocina_r1", bot_activo=False)
    _correr(ColaSalida(_fusible()), [Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje()])], limite=0.3)
    assert entorno_cola["atendidos"] == [] and entorno_cola["enviados"] == []


def test_fusible_detiene_respuestas_de_mas(entorno_cola):
    cola = ColaSalida(_fusible(max_cliente_hora=1))

    async def escenario():
        cola.iniciar()
        cola.encolar(Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje(1)]))
        while len(entorno_cola["enviados"]) < 1:
            await asyncio.sleep(0.01)
        cola.encolar(Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje(2)]))
        await asyncio.sleep(0.2)
        await cola.detener()

    asyncio.run(escenario())
    assert len(entorno_cola["atendidos"]) == 1 and len(entorno_cola["enviados"]) == 1


def test_respuesta_larga_sale_en_varias_burbujas(entorno_cola, monkeypatch):
    largo = "\n\n".join(["Va, te lo anoto.", "2x Comida corrida " + "x" * 300, "¿Lo confirmo?"])
    monkeypatch.setattr(cola_salida.bot, "atender", lambda c, t, m: largo)
    _correr(ColaSalida(_fusible()), [Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje()])],
            esperar=lambda: len(entorno_cola["enviados"]) == 3)
    assert [t for _, t in entorno_cola["enviados"]] == largo.split("\n\n")


def test_aviso_de_lugar_nuevo_se_envia_y_luego_pausa(entorno_cola, monkeypatch):
    pausas = []
    monkeypatch.setattr(cola_salida.bot, "atender", lambda c, t, m: cola_salida.bot.Respuesta("Déjame confirmar si llegamos a X y ahorita te aviso 🙏", 60))
    monkeypatch.setattr(cola_salida.conversaciones, "pausar", lambda rid, tel, minutos: pausas.append((tel, minutos, len(entorno_cola["enviados"]))))
    _correr(ColaSalida(_fusible()), [Trabajo("cocina_r1", "111", CLIENTE_JID, [_mensaje()])], esperar=lambda: pausas)
    assert len(entorno_cola["enviados"]) == 1
    assert pausas == [("111", 60, 1)]  # Se pausó con el aviso ya enviado



def test_cola_reconoce_al_bot_por_telefono_mientras_envia():
    c = ColaSalida(_fusible())
    c._enviando.update(("5215511111111",))
    assert c.es_del_bot("X", "otro@lid", "5215511111111")
    assert not c.es_del_bot("X", "otro@lid", "5215500000000")


def test_texto_fijo_se_manda_sin_ia_y_se_anota(entorno_cola, monkeypatch):
    anotados = []
    monkeypatch.setattr(cola_salida.bot, "atender", lambda *a: pytest.fail("no debe usar la IA"))
    monkeypatch.setattr(cola_salida.conversaciones, "anotar", lambda rid, tel, rol, texto: anotados.append((tel, rol, texto)))
    _correr(ColaSalida(_fusible()), [Trabajo("cocina_r1", "111", "111", [], texto_fijo="Una disculpa, no llegamos")],
            esperar=lambda: anotados)
    assert entorno_cola["enviados"] == [("111", "Una disculpa, no llegamos")]
    assert entorno_cola["leidos"] == []  # Sin mensajes nuevos no se marca nada como leído
    assert anotados == [("111", "asistente", "Una disculpa, no llegamos")]


def test_aviso_del_sistema_llega_a_la_ia(entorno_cola, monkeypatch):
    recibidos = []

    def atender(cuenta, telefono, mensajes, aviso=None):
        recibidos.append(aviso)
        return cola_salida.bot.Respuesta("¡Sí llegamos! Tu pedido: ...")

    monkeypatch.setattr(cola_salida.bot, "atender", atender)
    _correr(ColaSalida(_fusible()), [Trabajo("cocina_r1", "111", "111", [], aviso="La dueña confirmó")],
            esperar=lambda: entorno_cola["enviados"])
    assert recibidos == ["La dueña confirmó"]
    assert entorno_cola["enviados"] == [("111", "¡Sí llegamos! Tu pedido: ...")]


def test_mapa_lid_se_guarda_y_sobrevive_a_un_cierre_de_sesion(monkeypatch, tmp_path):
    import subprocess
    from types import SimpleNamespace
    from app.services import whatsapp_evolution as ev

    monkeypatch.setattr(ev.settings, "MAPA_LID_ARCHIVO", str(tmp_path / "datos" / "mapa_lid.json"))
    monkeypatch.setattr(ev, "_mapa_lid", {})
    salida = {"texto": 'lid-mapping-111_reverse.json "5215511111111@s.whatsapp.net"\n'}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=salida["texto"]))
    assert ev.mapa_lid_a_telefono(max_segundos=0) == {"111": "5215511111111"}

    # WhatsApp cerró la sesión: Evolution ya no tiene archivos, pero la copia sigue
    salida["texto"] = 'lid-mapping-222_reverse.json "5215522222222:3@s.whatsapp.net"\n'
    assert ev.mapa_lid_a_telefono(max_segundos=0) == {"111": "5215511111111", "222": "5215522222222"}

    def sin_docker(*a, **k):
        raise OSError("docker apagado")

    monkeypatch.setattr(subprocess, "run", sin_docker)
    monkeypatch.setattr(ev, "_mapa_lid", {})  # Backend recién encendido
    assert ev.mapa_lid_a_telefono(max_segundos=0) == {"111": "5215511111111", "222": "5215522222222"}
