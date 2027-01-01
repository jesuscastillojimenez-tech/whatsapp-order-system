"""Modo cuaderno: el bot nunca contesta; lee la plática de hoy y anota el pedido."""
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.services import ai_service, bot, conversaciones, humano, pedidos
from app.services.conversaciones import Conversacion
from app.services.perfil_cliente import PerfilCliente
from app.services.whatsapp_evolution import CuentaWhatsApp

CDMX = "America/Mexico_City"
URL = "/api/v1/webhooks/evolution/secreto-de-prueba"
CLIENTE_JID = "5215511111111@s.whatsapp.net"

CATALOGO = {
    "platillos": [
        {"id": "p-pechuga", "nombre": "Pechuga asada", "precio": 90, "categoria": "CARTA"},
        {"id": "p-sopa-extra", "nombre": "Sopa extra", "precio": 20, "categoria": "GUISADO"},
    ],
    "paquetes": [{
        "id": "pq-corrida", "nombre": "Comida corrida", "precio": 80,
        "tiempos": [
            {"id": "t-sopa", "nombre": "Sopa", "categoria": "SOPA", "obligatorio": False,
             "opciones": [{"id": "p-consome", "nombre": "Consomé"}, {"id": "p-estrellita", "nombre": "Sopa de estrellita"}]},
            {"id": "t-arroz", "nombre": "Arroz", "categoria": "ARROZ", "obligatorio": False,
             "opciones": [{"id": "p-arroz", "nombre": "Arroz"}, {"id": "p-espagueti", "nombre": "Espagueti"}]},
            {"id": "t-guisado", "nombre": "Guisado", "categoria": "GUISADO", "obligatorio": True,
             "opciones": [{"id": "p-chile", "nombre": "Chile relleno"}, {"id": "p-gorditas", "nombre": "Gorditas"}]},
            {"id": "t-agua", "nombre": "Agua", "categoria": "BEBIDA_DIA", "obligatorio": True,
             "opciones": [{"id": "p-naranja", "nombre": "Agua de naranja"}]},
        ],
    }],
    "sedes": [{"id": "s-acme", "nombre": "ACME Plaza Azul"}],
}


# --- Webhook: guarda y agenda lectura, nunca contesta ---

def _evento(texto="Les encargo una comida de chile relleno", msg_id="M1", from_me=False, ts=None, push="Gerardo ACME"):
    return {"event": "messages.upsert", "instance": "cocina_r1", "data": {
        "key": {"remoteJid": CLIENTE_JID, "fromMe": from_me, "id": msg_id}, "pushName": push,
        "message": {"conversation": texto}, "messageType": "conversation",
        "messageTimestamp": int(ts if ts is not None else time.time()),
    }}


@pytest.fixture
def api(monkeypatch):
    from app.api.v1 import webhooks
    from app.main import app

    estado = {"cuenta": CuentaWhatsApp("r1", "cocina_r1"), "vistos": set(), "anotados": [], "lecturas": [], "encolados": []}
    monkeypatch.setattr(webhooks.settings, "BOT_MODO", "cuaderno")
    monkeypatch.setattr(webhooks, "cuenta_por_instancia", lambda i: estado["cuenta"] if i == "cocina_r1" else None)
    monkeypatch.setattr(webhooks.pedidos, "datos_restaurante", lambda rid: {"zona_horaria": CDMX})

    def registrar(msg_id, rid):
        nuevo = msg_id not in estado["vistos"]
        estado["vistos"].add(msg_id)
        return nuevo

    monkeypatch.setattr(webhooks.conversaciones, "registrar_mensaje_nuevo", registrar)
    monkeypatch.setattr(webhooks.conversaciones, "anotar",
                        lambda rid, tel, rol, texto, mid=None, ts=None: estado["anotados"].append((tel, rol, texto)))
    monkeypatch.setattr(webhooks.conversaciones, "absorber", lambda *a: None)
    monkeypatch.setattr(webhooks.vincular, "unir_cliente_y_pedidos", lambda *a: 0)
    estado["mapa"] = {}
    monkeypatch.setattr(webhooks, "mapa_lid_a_telefono", lambda *a: estado["mapa"])
    monkeypatch.setattr(webhooks, "_lid_juntados", set())
    monkeypatch.setattr(webhooks.conversaciones, "pausar", lambda *a: pytest.fail("en cuaderno no se pausa a nadie"))
    estado["esperas"], estado["preparados"] = [], []
    monkeypatch.setattr(bot, "preparar_lectura", lambda cuenta, telefono: estado["preparados"].append(telefono))
    monkeypatch.setattr(webhooks.lector, "agregar", lambda clave, nombre, espera=None: (
        estado["lecturas"].append((clave, nombre)), estado["esperas"].append(espera)))
    monkeypatch.setattr(webhooks.agrupador, "agregar", lambda *a: estado["encolados"].append(a))
    monkeypatch.setattr(webhooks.cola, "encolar", lambda *a: pytest.fail("en cuaderno nunca se contesta"))
    return TestClient(app), estado


def test_mensaje_del_cliente_se_guarda_y_se_lee_sin_contestar(api):
    cliente, estado = api
    for _ in range(2):  # Evolution puede repetirlo
        assert cliente.post(URL, json=_evento()).status_code == 200
    assert estado["anotados"] == [("5215511111111", "cliente", "Les encargo una comida de chile relleno")]
    assert estado["lecturas"] == [(("cocina_r1", "5215511111111"), "Gerardo ACME")]
    assert 4.0 < estado["esperas"][0] <= 5.0 and len(estado["esperas"]) == 1  # Trae comida: se lee pronto (5 s desde que llegó)
    assert estado["preparados"] == ["5215511111111"]  # Mientras espera, adelanta su historial
    assert estado["encolados"] == []


def test_mensaje_de_la_duena_tambien_cuenta_y_no_pausa(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(texto="Se lo mandamos como siempre", msg_id="D1", from_me=True))
    assert estado["anotados"] == [("5215511111111", "duena", "Se lo mandamos como siempre")]
    assert estado["lecturas"] == [(("cocina_r1", "5215511111111"), None)]
    assert 9.0 < estado["esperas"][0] <= 10.0  # Lo que escribe la dueña espera lo normal
    assert estado["preparados"] == []


def test_fuera_de_horario_igual_se_anota(api, monkeypatch):
    cliente, estado = api
    monkeypatch.setattr(humano, "en_horario", lambda *a, **k: False)
    cliente.post(URL, json=_evento())
    assert len(estado["lecturas"]) == 1


def test_mensaje_de_ayer_no_se_anota(api):
    cliente, estado = api
    cliente.post(URL, json=_evento(ts=time.time() - 2 * 86400))
    assert estado["anotados"] == [] and estado["lecturas"] == []


def test_bot_apagado_no_anota(api):
    cliente, estado = api
    estado["cuenta"] = CuentaWhatsApp("r1", "cocina_r1", bot_activo=False)
    cliente.post(URL, json=_evento())
    assert estado["anotados"] == [] and estado["lecturas"] == []


def _msg(jid, mid, texto, hace, duena=False, push=None):
    return {"key": {"remoteJid": jid, "fromMe": duena, "id": mid}, "pushName": push, "message": {"conversation": texto},
            "messageType": "conversation", "messageTimestamp": int(time.time() - hace)}


def test_historial_al_vincular_lee_todo_lo_de_hoy_aun_sin_numero(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    fusionados = {}
    monkeypatch.setattr(webhooks.conversaciones, "fusionar", lambda rid, tel, entradas: fusionados.setdefault(tel, []).extend(entradas))
    laura_lid = "222222222222222@lid"  # Sin número: WhatsApp solo manda su código
    cliente.post(URL, json={"event": "messages.set", "instance": "cocina_r1", "data": [
        _msg(laura_lid, "D1", "1 -1:30", 600, duena=True),
        _msg(laura_lid, "C1", "Un menú con consomé, arroz y pollo en salsa verde", 900, push="Laura Campos ACME"),
        _msg(laura_lid, "V1", "De hace 3 días", 3 * 86400),
        _msg(CLIENTE_JID, "G1", "2 comidas a la ACME", 1200, push="Gerardo ACME"),
        _msg("120363000000000000@g.us", "X1", "Grupo", 100),
    ]})
    assert [(h["rol"], h["texto"]) for h in fusionados["lid:222222222222222"]] == [
        ("duena", "1 -1:30"), ("cliente", "Un menú con consomé, arroz y pollo en salsa verde"),
    ]
    assert [h["id"] for h in fusionados["5215511111111"]] == ["G1"]
    assert sorted(estado["lecturas"]) == sorted([
        (("cocina_r1", "lid:222222222222222"), "Laura Campos ACME"), (("cocina_r1", "5215511111111"), "Gerardo ACME"),
    ])
    assert {"D1", "C1", "G1"} <= estado["vistos"] and "V1" not in estado["vistos"]
    # Si después llega como mensaje nuevo, no se repite
    cliente.post(URL, json=_evento(msg_id="G1", texto="2 comidas a la ACME"))
    assert estado["anotados"] == []


def test_mensaje_con_numero_junta_la_platica_guardada_por_lid(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    juntados, repetidos = [], []
    monkeypatch.setattr(webhooks.conversaciones, "absorber",
                        lambda rid, tel, lid: juntados.append((tel, lid)) or {"descartado": {"pedido_id": "p2", "folio": 40}})
    monkeypatch.setattr(webhooks.bot, "cancelar_repetido", lambda rid, tel, d: repetidos.append(d["folio"]))
    evento = _evento(msg_id="N1", texto="¿Ya viene mi comida?")
    evento["data"]["key"] = {"remoteJid": "222222222222222@lid", "fromMe": False, "id": "N1",
                             "senderPn": "5215544444444@s.whatsapp.net"}
    cliente.post(URL, json=evento)
    assert juntados == [("5215544444444", "lid:222222222222222")]
    assert repetidos == [40]  # El pedido repetido (el más nuevo) se manda cancelar
    assert estado["anotados"] == [("5215544444444", "cliente", "¿Ya viene mi comida?")]


def test_evolution_cambia_el_lid_por_numero_y_se_junta_con_el_mapa(api, monkeypatch):
    """En vivo, Evolution manda el número en lugar del LID: el LID se encuentra en el mapa de WhatsApp."""
    from app.api.v1 import webhooks
    cliente, estado = api
    juntados = []
    estado["mapa"] = {"333333333333333": "5215511111111"}
    monkeypatch.setattr(webhooks.conversaciones, "absorber", lambda rid, tel, lid: juntados.append((tel, lid)) or {"descartado": None})
    cliente.post(URL, json=_evento(msg_id="N2", texto="¿Ya viene?"))
    cliente.post(URL, json=_evento(msg_id="N3", texto="Gracias"))
    assert juntados == [("5215511111111", "lid:333333333333333")]  # Una sola vez


def test_historial_usa_el_numero_si_se_conoce_el_lid(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    fusionados = {}
    estado["mapa"] = {"222222222222222": "5215544444444"}
    monkeypatch.setattr(webhooks.conversaciones, "fusionar", lambda rid, tel, entradas: fusionados.setdefault(tel, []).extend(entradas))
    cliente.post(URL, json={"event": "messages.set", "instance": "cocina_r1", "data": [
        _msg("222222222222222@lid", "C1", "Un menú con consomé", 900, push="Laura"),
        _msg("999999999999@lid", "C2", "Una corrida", 800),
    ]})
    assert set(fusionados) == {"5215544444444", "lid:999999999999"}


def test_juntar_platicas_sin_repetir():
    base = [{"rol": "cliente", "texto": "Les encargo 2 comidas", "ts": "2026-11-13T17:18:00+00:00"}]
    nuevas = [
        {"rol": "cliente", "texto": "Les encargo 2 comidas", "ts": "2026-11-13T17:17:00+00:00", "id": "G1"},  # Ya estaba
        {"rol": "duena", "texto": "Se lo mandamos como siempre", "ts": "2026-11-13T17:23:00+00:00", "id": "D1"},
        {"rol": "cliente", "texto": "Buenos días", "ts": "2026-11-13T17:10:00+00:00", "id": "C0"},
    ]
    juntas = conversaciones._juntar(base, nuevas)
    assert [h["texto"] for h in juntas] == ["Buenos días", "Les encargo 2 comidas", "Se lo mandamos como siempre"]
    assert conversaciones._juntar(juntas, nuevas) == juntas  # Llega otra vez: nada cambia


# --- anotar_desde_chat: arma y anota el pedido ---

def _leido(paquetes=(), platillos=(), sede_id="s-acme", lugar="ACME", hora="13:30", cancelado=False, adicional=False,
           faltantes=(), hay=True, costumbre=()):
    pedido = ai_service.PedidoIA(
        platillos=list(platillos), paquetes=list(paquetes), sede_id=sede_id, lugar_entrega=lugar, hora_entrega=hora,
        metodo_pago=None, nombre_cliente="Gerardo",
    ) if hay else None
    return ai_service.PedidoLeido(hay_pedido=hay, cancelado=cancelado, pedido_adicional=adicional, pedido=pedido,
                                  faltantes=list(faltantes), de_costumbre=list(costumbre), pedido_a_las=None)


def _corrida(selecciones, omitidos=()):
    return ai_service.PaqueteIA(paquete_id="pq-corrida", cantidad=1, notas=None, omitidos=list(omitidos),
                                selecciones=[ai_service.SeleccionIA(tiempo_id=t, platillo_id=p) for t, p in selecciones])


def _pechuga(notas="Lleva: sopa, espagueti y agua"):
    return ai_service.PlatilloIA(platillo_id="p-pechuga", cantidad=1, notas=notas, modificadores=[])


@pytest.fixture
def cuaderno(monkeypatch):
    estado = {"leido": None, "creados": [], "cancelados": [], "preparando": set(), "borrador": None,
              "historial": [{"rol": "cliente", "texto": "Les encargo 2 comidas, en ACME", "ts": "x"}], "lugar_interno": 0}
    monkeypatch.setattr(pedidos, "datos_restaurante", lambda rid: {"nombre": "El Comedor", "zona_horaria": CDMX})
    monkeypatch.setattr(pedidos, "catalogo_del_dia", lambda rid: CATALOGO)
    def cotizar(rid, items, paquetes):
        # Como la base: líneas con lo que importa (sin las notas)
        lineas = [{"tipo": "PLATILLO", "nombre": "x", "subtotal": 0, "modificadores": [],
                   "platillo_id": i["platillo_id"], "cantidad": i["cantidad"]} for i in items]
        lineas += [{"tipo": "PAQUETE", "nombre": "Comida corrida", "subtotal": 0, "paquete_id": p["paquete_id"],
                    "cantidad": p["cantidad"],
                    "selecciones": [{"platillo_id": s["platillo_id"], "nombre": "x"} for s in p["selecciones"]]} for p in paquetes]
        estado["ultima_cotizacion"] = {"total": 170, "lineas": lineas}
        return estado["ultima_cotizacion"]

    monkeypatch.setattr(pedidos, "cotizar", cotizar)
    monkeypatch.setattr(pedidos, "fecha_de", lambda pid: None)
    estado["guardados"], estado["actualizados"] = {}, []

    estado["recibidos"] = {}

    def actualizar(pid, cambios):
        if set(cambios) == {"created_at"}:  # La hora del mensaje con que pidió (no es una corrección del pedido)
            estado["recibidos"][pid] = cambios["created_at"]
            return
        estado["actualizados"].append((pid, cambios))
        g = estado["guardados"][pid]
        g.update({k: v for k, v in cambios.items() if k != "hora_entrega_programada"})
        if "hora_entrega_programada" in cambios:
            g["hora_epoch"] = pedidos._epoch(cambios["hora_entrega_programada"])

    monkeypatch.setattr(pedidos, "guardado", lambda pid: estado["guardados"].get(pid))
    monkeypatch.setattr(pedidos, "actualizar_entrega", actualizar)
    monkeypatch.setattr(pedidos, "es_lugar_por_confirmar", lambda sid: sid in (None, "s-interno"))

    def crear(**k):
        estado["creados"].append(k)
        n = len(estado["creados"])
        estado["guardados"][f"uuid-{n}"] = {
            "firma": pedidos.firma_de_cotizacion(estado["ultima_cotizacion"]), "sede_id": k["sede_id"],
            "hora_epoch": pedidos._epoch(k["hora_programada"]), "cliente_nombre": k["nombre"],
            "cliente_telefono": k["telefono"], "notas": k["notas"],
        }
        estado.setdefault("lineas", {})[f"uuid-{n}"] = pedidos.lineas_de_cotizacion(estado["ultima_cotizacion"])
        return {"pedido_id": f"uuid-{n}", "folio": n, "total": 170}

    def lugar_interno(rid):
        estado["lugar_interno"] += 1
        return {"id": "s-interno", "nombre": pedidos.LUGAR_POR_CONFIRMAR}

    monkeypatch.setattr(pedidos, "crear", crear)
    monkeypatch.setattr(pedidos, "cancelar", lambda rid, pid: estado["cancelados"].append(pid) or True)
    monkeypatch.setattr(pedidos, "se_puede_cambiar", lambda pid: pid not in estado["preparando"])
    monkeypatch.setattr(pedidos, "lugar_por_confirmar", lugar_interno)
    monkeypatch.setattr(conversaciones, "cargar", lambda rid, tel: Conversacion(rid, tel, list(estado["historial"]), estado["borrador"]))
    monkeypatch.setattr(conversaciones, "de_hoy", lambda historial, zona: historial)
    monkeypatch.setattr(conversaciones, "guardar_borrador", lambda rid, tel, b: estado.update(borrador=b))
    monkeypatch.setattr(bot.perfil_cliente, "cargar", lambda *a: PerfilCliente())
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"nombre_whatsapp": "Gerardo ACME"})
    estado["previos"] = {"platica": [], "nombre_en_contactos": None, "nombre_whatsapp_anterior": None}
    estado["llamadas_ia"] = []
    monkeypatch.setattr(bot, "_antecedentes", lambda *a: estado["previos"])
    monkeypatch.setattr(bot, "_nombre_en_contactos", lambda *a: estado["previos"].get("nombre_en_contactos"))
    estado["lugar_del_chat"], estado["igualados"] = None, []
    monkeypatch.setattr(pedidos, "sede_de_hoy_del_chat", lambda rid, tel, hoy, excepto=None: estado["lugar_del_chat"])
    monkeypatch.setattr(pedidos, "igualar_lugar_del_chat", lambda rid, tel, hoy, sid: estado["igualados"].append(sid) or 0)
    monkeypatch.setattr(pedidos, "anotados_hoy_en_el_chat", lambda rid, tel, hoy: [
        {"pedido_id": pid, "created_at": g.get("created_at") or estado["recibidos"].get(pid), "cuenta": pedidos.cuenta_de_lineas(estado.get("lineas", {}).get(pid))}
        for pid, g in reversed(list(estado["guardados"].items())) if pid not in estado["cancelados"]])

    def extraer(*a, **k):
        estado["llamadas_ia"].append(a)
        estado.setdefault("modelos_ia", []).append(k.get("modelos"))
        return estado["leido"]

    monkeypatch.setattr(ai_service, "extraer_pedido", extraer)
    estado["ficha_ia"], estado["fichas_pedidas"], estado["fichas_guardadas"] = None, [], []

    def resumir(negocio, sedes, anteriores):
        estado["fichas_pedidas"].append(len(anteriores))
        return estado["ficha_ia"]

    monkeypatch.setattr(ai_service, "resumir_costumbre", resumir)  # Nunca llama a Gemini en pruebas
    estado["lugares_nuevos"] = []

    def asegurar(rid, texto):
        if not texto or texto.lower() in ("la oficina", "aquí"):
            return None
        estado["lugares_nuevos"].append(texto)
        return {"id": "s-nuevo", "nombre": texto, "nuevo": True}

    monkeypatch.setattr(pedidos, "asegurar_lugar", asegurar)
    return estado


def _anotar(como_nuevo=True):
    # En estas pruebas cada lectura simula que llegó algo nuevo al chat (la IA "lee" otra cosa)
    if como_nuevo:
        bot.olvidar_lecturas()
    return bot.anotar_desde_chat(CuentaWhatsApp("r1", "cocina_r1"), "5215566666666", "Gerardo ACME")


def test_caso_gerardo_carta_con_sopa_y_arroz_sin_extras(cuaderno):
    cuaderno["leido"] = _leido(
        paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-arroz")])],
        platillos=[_pechuga()],
    )
    r = _anotar()
    assert r["accion"] == "anotado" and r["notas"] is None
    creado = cuaderno["creados"][0]
    assert [i["platillo_id"] for i in creado["items"]] == ["p-pechuga"]          # Sin "Sopa extra"
    assert creado["items"][0]["notas"] == "Lleva: sopa, espagueti y agua"
    assert creado["sede_id"] == "s-acme" and creado["hora_programada"].endswith("13:30:00-06:00")
    assert cuaderno["borrador"]["pedido_id"] == "uuid-1"


def test_falta_sopa_se_anota_sin_sopa_y_se_marca_revisar(cuaderno):
    # No dijo sopa ni consomé y no tiene costumbre: NO se le pone ninguna (antes salía con consomé sin pedirlo)
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-gorditas"), ("t-arroz", "p-arroz")])])
    r = _anotar()
    assert r["accion"] == "anotado"
    selecciones = {s["tiempo_id"]: s["platillo_id"] for s in cuaderno["creados"][0]["paquetes"][0]["selecciones"]}
    assert "t-sopa" not in selecciones and selecciones["t-arroz"] == "p-arroz"
    assert "no dijo sopa (Consomé o Sopa de estrellita)" in cuaderno["creados"][0]["notas"]
    assert "se puso" not in cuaderno["creados"][0]["notas"]


def test_falta_arroz_tampoco_se_rellena(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-gorditas"), ("t-sopa", "p-consome")])])
    _anotar()
    selecciones = {s["tiempo_id"] for s in cuaderno["creados"][0]["paquetes"][0]["selecciones"]}
    assert "t-arroz" not in selecciones and "t-sopa" in selecciones
    assert "no dijo arroz (Arroz o Espagueti)" in cuaderno["creados"][0]["notas"]


def test_sin_decir_sopa_pero_con_costumbre_si_se_pone(cuaderno, monkeypatch):
    # Su ficha dice que siempre lleva consomé: se le pone y queda como "Como siempre", sin aviso de revisar
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": {"sopa": "Consomé", "arroz": "Espagueti"}})
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-gorditas")])])
    _anotar()
    selecciones = {s["tiempo_id"]: s["platillo_id"] for s in cuaderno["creados"][0]["paquetes"][0]["selecciones"]}
    assert selecciones["t-sopa"] == "p-consome" and selecciones["t-arroz"] == "p-espagueti"
    notas = cuaderno["creados"][0]["notas"]
    assert "Como siempre" in notas and "consomé" in notas and "no dijo sopa" not in notas


def test_tiempo_que_la_base_exige_se_rellena_con_aviso():
    # Si un negocio deja la sopa como obligatoria en la base, sin ella el pedido se rechazaría: se pone y se avisa
    catalogo = {"platillos": [], "paquetes": [{"id": "pq", "tiempos": [
        {"id": "t-sopa", "nombre": "Sopa", "categoria": "SOPA", "obligatorio": True,
         "opciones": [{"id": "p-consome", "nombre": "Consomé"}, {"id": "p-fideo", "nombre": "Sopa de fideo"}]},
        {"id": "t-guisado", "nombre": "Guisado", "categoria": "GUISADO", "obligatorio": True,
         "opciones": [{"id": "p-chile", "nombre": "Chile relleno"}, {"id": "p-mole", "nombre": "Mole"}]},
    ]}]}
    pedido = ai_service.PedidoIA(
        platillos=[], paquetes=[ai_service.PaqueteIA(paquete_id="pq", cantidad=1, notas=None, omitidos=[],
                                                     selecciones=[ai_service.SeleccionIA(tiempo_id="t-guisado", platillo_id="p-chile")])],
        sede_id=None, lugar_entrega=None, hora_entrega=None, metodo_pago=None, nombre_cliente=None)
    _, paquetes, avisos, _ = bot._armar_para_cuaderno(pedido, catalogo, PerfilCliente())
    assert {s["tiempo_id"] for s in paquetes[0]["selecciones"]} == {"t-guisado", "t-sopa"}
    assert avisos == ["no dijo sopa (se puso Consomé)"]


def test_sin_arroz_si_lo_pidio_no_se_rellena(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome")], omitidos=["ARROZ"])])
    _anotar()
    assert "t-arroz" not in {s["tiempo_id"] for s in cuaderno["creados"][0]["paquetes"][0]["selecciones"]}
    assert cuaderno["creados"][0]["notas"] is None


def test_lugar_nuevo_se_da_de_alta_solo(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])],
                               sede_id=None, lugar="Despacho 5")
    _anotar()
    creado = cuaderno["creados"][0]
    assert creado["sede_id"] == "s-nuevo" and cuaderno["lugares_nuevos"] == ["Despacho 5"]
    assert "lugar nuevo dado de alta: Despacho 5" in creado["notas"]


def test_lugar_vago_o_sin_lugar_usa_el_interno(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])],
                               sede_id=None, lugar="la oficina")
    _anotar()
    creado = cuaderno["creados"][0]
    assert creado["sede_id"] == "s-interno" and "lugar por confirmar: la oficina" in creado["notas"]


def test_la_ia_recibe_la_platica_de_dias_anteriores_y_el_contacto(cuaderno):
    cuaderno["previos"] = {"platica": [{"fecha": "12/11", "rol": "cliente", "texto": "Soy Karen, a LMN porfa"}],
                           "nombre_en_contactos": "Karen LMN", "nombre_whatsapp_anterior": None}
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    negocio, ahora, catalogo, cliente, historial, anotado, anteriores = cuaderno["llamadas_ia"][0]
    assert anteriores == cuaderno["previos"]["platica"] and cliente["nombre_en_contactos"] == "Karen LMN"


def test_misma_lectura_no_duplica(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    r = _anotar()
    assert r["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 1


def test_si_solo_cambia_la_redaccion_no_se_cambia_el_pedido(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga("Lleva: consomé, arroz y agua")])
    _anotar()
    cuaderno["leido"] = _leido(platillos=[_pechuga("Lleva consomé y arroz, con agua")], faltantes=["revisar nota de voz"])
    r = _anotar()
    assert r["accion"] == "actualizado" and len(cuaderno["creados"]) == 1 and cuaderno["cancelados"] == []
    assert cuaderno["actualizados"] == [("uuid-1", {"notas": "⚠ Revisar: revisar nota de voz"})]  # Solo el aviso


def _corrida_chile():
    return _corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])


def test_nombre_lugar_y_hora_se_corrigen_sin_cambiar_el_numero(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], sede_id=None, lugar=None, hora=None)
    cuaderno["leido"].pedido.nombre_cliente = None
    _anotar()
    assert cuaderno["creados"][0]["sede_id"] == "s-interno"
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], hora="13:30")  # Ahora sí: ACME, 13:30 y "Gerardo"
    r = _anotar()
    assert r["accion"] == "actualizado" and len(cuaderno["creados"]) == 1 and cuaderno["cancelados"] == []
    cambios = cuaderno["actualizados"][0][1]
    assert cambios["sede_id"] == "s-acme" and cambios["cliente_nombre"] == "Gerardo"
    assert cambios["hora_entrega_programada"].endswith("13:30:00-06:00") and cambios["notas"] is None


def test_lugar_que_puso_la_duena_se_respeta(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], sede_id=None, lugar=None)
    _anotar()
    cuaderno["guardados"]["uuid-1"]["sede_id"] = "s-acme"  # La dueña le asignó ACME desde el panel
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], sede_id=None, lugar=None)
    r = _anotar()
    assert cuaderno["guardados"]["uuid-1"]["sede_id"] == "s-acme"
    assert "lugar" not in (cuaderno["guardados"]["uuid-1"]["notas"] or "")  # Ya no avisa "no dijo el lugar"
    assert r["accion"] in ("actualizado", "sin_cambios") and len(cuaderno["creados"]) == 1


def test_cambio_de_comida_reemplaza_el_pedido(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])  # Cambió la pechuga por una corrida
    r = _anotar()
    assert r["accion"] == "corregido" and cuaderno["cancelados"] == ["uuid-1"] and cuaderno["borrador"]["pedido_id"] == "uuid-2"


def test_pedido_ya_terminado_no_se_toca_salvo_que_sea_otro(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    cuaderno["preparando"].add("uuid-1")
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    assert _anotar()["accion"] == "no_se_cambia" and len(cuaderno["creados"]) == 1
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], adicional=True)
    assert _anotar()["accion"] == "anotado" and len(cuaderno["creados"]) == 2 and cuaderno["cancelados"] == []


def _mensaje(rol, hhmm, texto):
    return {"rol": rol, "texto": texto, "ts": f"2026-11-23T{hhmm}+00:00"}


def test_el_pedido_aparte_no_se_anota_dos_veces(cuaderno):
    """23/11, Jorge: "me manda otra… aparte de la otra comida" creó el #72 y, al contestar "ok, gracias", el #73 igual."""
    cuaderno["historial"] = [_mensaje("cliente", "17:09:45", "Me manda consomé, arroz y pechuga")]
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    cuaderno["preparando"].add("uuid-1")
    cuaderno["historial"] += [_mensaje("cliente", "19:33:27", "Me manda una sopa, arroz y chile relleno"),
                              _mensaje("cliente", "19:34:58", "Aparte de la otra comida.")]
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], adicional=True)
    assert _anotar()["accion"] == "anotado" and len(cuaderno["creados"]) == 2
    # El cliente solo da las gracias: la IA vuelve a decir "es otro pedido", pero ya está anotado
    cuaderno["historial"] += [_mensaje("duena", "19:35:40", "Claro"), _mensaje("cliente", "19:35:57", "Ok.gracias.")]
    r = _anotar()
    assert r["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 2 and cuaderno["cancelados"] == []
    # Tampoco si la IA dice con qué mensaje lo pidió y es el mismo del pedido ya anotado, aunque haya escrito algo más
    cuaderno["historial"] += [_mensaje("cliente", "19:40:00", "Es para Jorge de seguridad")]
    cuaderno["guardados"]["uuid-2"]["created_at"] = "2026-11-23T19:33:27+00:00"  # Como en la base: la hora de su mensaje
    cuaderno["leido"].pedido_a_las = "13:33"
    assert _anotar()["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 2


def test_otra_igual_con_un_mensaje_nuevo_si_se_anota(cuaderno):
    cuaderno["historial"] = [_mensaje("cliente", "17:09:45", "Me manda sopa, arroz y chile relleno")]
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    _anotar()
    cuaderno["historial"] += [_mensaje("cliente", "19:33:27", "Mándeme otra igual, aparte")]
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], adicional=True)
    assert _anotar()["accion"] == "anotado" and len(cuaderno["creados"]) == 2
    # Y al releer (sin nada nuevo) no sale una tercera
    cuaderno["historial"] += [_mensaje("cliente", "19:36:00", "Gracias")]
    assert _anotar()["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 2


def test_con_varios_pedidos_en_el_chat_no_se_repite_lo_de_los_otros(cuaderno):
    """23/11, Karen: tenía costilla (#5) y, aparte, pechuga (#48). Al decir "le pago esta comida, la otra es a nombre
    de Edgar" la IA describió las DOS y el bot rehízo el último pedido con las dos: quedaron repetidas."""
    cuaderno["historial"] = [_mensaje("cliente", "17:22:52", "Me da chile relleno, arroz y sopa")]
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    _anotar()
    cuaderno["historial"] += [_mensaje("cliente", "18:52:10", "También me puede dar pechuga, espagueti y sopa")]
    cuaderno["leido"] = _leido(platillos=[_pechuga()], adicional=True)
    assert _anotar()["accion"] == "anotado" and len(cuaderno["creados"]) == 2
    # La IA describe todo lo que lleva el chat (las dos comidas) y ya no dice que es aparte
    cuaderno["historial"] += [_mensaje("cliente", "18:56:18", "Le pago esta comida, la otra es a nombre de Edgar")]
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()], platillos=[_pechuga()])
    r = _anotar()
    assert r["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 2 and cuaderno["cancelados"] == []
    # Tampoco si describe solo la del OTRO pedido
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    assert _anotar()["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 2 and cuaderno["cancelados"] == []
    # Un cambio de verdad del último pedido (quita la pechuga, pide otra cosa) se sigue haciendo
    cuaderno["leido"] = _leido(platillos=[ai_service.PlatilloIA(platillo_id="p-pechuga", cantidad=2, notas="Lleva: sopa, espagueti y agua", modificadores=[])])
    r = _anotar()
    assert r["accion"] == "corregido" and cuaderno["cancelados"] == ["uuid-2"] and len(cuaderno["creados"]) == 3


def test_notas_sin_aviso_quita_solo_el_de_cambio():
    notas = "⚠ Revisar: no dijo sopa; cambió después de pedirlo a cocina: quita 1 Pollo / agrega 1 Costilla\n📋 Como siempre: lugar ACME"
    assert bot.notas_sin_aviso(notas, (bot.CAMBIO_TARDE,)) == "⚠ Revisar: no dijo sopa\n📋 Como siempre: lugar ACME"
    assert bot.notas_sin_aviso("⚠ Revisar: cambió después de pedirlo a cocina: quita 1 Pollo", (bot.CAMBIO_TARDE,)) is None


def test_cancelacion(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    cuaderno["leido"] = _leido(hay=False, cancelado=True)
    assert _anotar()["accion"] == "cancelado"
    assert cuaderno["cancelados"] == ["uuid-1"] and cuaderno["borrador"] is None


def test_pregunta_suelta_no_anota_nada(cuaderno):
    cuaderno["leido"] = _leido(hay=False)
    assert _anotar()["accion"] == "nada" and cuaderno["creados"] == []


def test_simular_no_escribe(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga()], sede_id=None, lugar=None)
    r = bot.anotar_desde_chat(CuentaWhatsApp("r1", "cocina_r1"), "52155", None, simular=True)
    assert r["accion"] == "anotaria" and cuaderno["creados"] == [] and cuaderno["lugar_interno"] == 0


def test_notas_sin_repetir_ni_ruido():
    notas = bot._notas_de_revision(
        ["no dijo sopa (se puso Consomé)", "no dijo sopa (se puso Consomé)"],
        ["no dijo sopa o consomé", "no dijo método de pago", "no dijo hora de entrega", "revisar nota de voz"],
    )
    assert notas == "⚠ Revisar: no dijo sopa (se puso Consomé) ×2; revisar nota de voz"
    assert bot._notas_de_revision([], ["no especificó método de pago"]) is None


def test_lugar_repetido_no_se_duplica_y_numero_no_es_nombre(cuaderno):
    assert bot._notas_de_revision(["no dijo el lugar"], ["no dijo el lugar de entrega"]) == "⚠ Revisar: no dijo el lugar"
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    cuaderno["leido"].pedido.nombre_cliente = None
    bot.anotar_desde_chat(CuentaWhatsApp("r1", "cocina_r1"), "lid:11111111111111", "11111111111111")
    # Sin nombre (un número no es nombre); se guarda con su código LID para recordar su lugar la próxima vez
    assert cuaderno["creados"][0]["nombre"] is None and cuaderno["creados"][0]["telefono"] == "lid:11111111111111"


def test_lectura_que_falla_se_reintenta(monkeypatch):
    import asyncio
    from app.api.v1 import webhooks
    llamadas = []

    def anotar(cuenta, tel, nombre):
        llamadas.append(tel)
        if len(llamadas) == 1:
            raise ConnectionError("WinError 10053")
        if len(llamadas) == 2:
            return {"accion": "error", "motivo": "la IA no respondió"}
        return {"accion": "anotado"}

    async def sin_espera(s):
        return None

    monkeypatch.setattr(webhooks, "cuenta_por_instancia", lambda i: CuentaWhatsApp("r1", i))
    monkeypatch.setattr(webhooks.bot, "anotar_desde_chat", anotar)
    monkeypatch.setattr(webhooks.asyncio, "sleep", sin_espera)
    asyncio.run(webhooks._leer_chat(("cocina_r1", "52155"), ["Gabriel"]))
    assert llamadas == ["52155", "52155", "52155"]


def test_releer_el_dia_pasa_todo_por_el_cuaderno(monkeypatch):
    import asyncio
    from app.api.v1 import webhooks
    recibido = {}
    monkeypatch.setattr(webhooks.settings, "BOT_MODO", "cuaderno")
    monkeypatch.setattr(webhooks, "cuenta_por_instancia", lambda i: CuentaWhatsApp("r1", i))
    monkeypatch.setattr(webhooks, "_desde_medianoche", lambda c: 1000.0)
    monkeypatch.setattr(webhooks, "mensajes_entre", lambda inst, desde, hasta: [{"key": {"id": "A"}}, {"key": {"id": "B"}}])

    async def historial(inst, msgs):
        recibido.update(inst=inst, n=len(msgs))

    monkeypatch.setattr(webhooks, "_historial_al_cuaderno", historial)
    assert asyncio.run(webhooks.releer_el_dia("cocina_r1")) == 2 and recibido == {"inst": "cocina_r1", "n": 2}


def test_esquema_de_lectura_compatible_con_gemini():
    from google.genai import _transformers
    assert _transformers.t_schema(None, ai_service.PedidoLeido) is not None


def test_catalogo_quita_los_extra_de_los_tiempos_de_la_corrida(monkeypatch):
    crudo = {"platillos": [{"id": "p-agua-extra", "nombre": "Agua extra", "categoria": "GUISADO"}], "paquetes": [{
        "id": "pq", "tiempos": [{"id": "t-guisado", "categoria": "GUISADO", "opciones": [
            {"id": "p-agua-extra", "nombre": "Agua extra"}, {"id": "p-chile", "nombre": "Chile relleno"},
            {"id": "p-sopa-extra", "nombre": "Sopa Extra"}]}]}]}
    monkeypatch.setattr(pedidos.supabase, "rpc", lambda *a: SimpleNamespace(execute=lambda: SimpleNamespace(data=crudo)))
    catalogo = pedidos.catalogo_del_dia("r1")
    assert [o["nombre"] for o in catalogo["paquetes"][0]["tiempos"][0]["opciones"]] == ["Chile relleno"]
    assert [p["nombre"] for p in catalogo["platillos"]] == ["Agua extra"]  # Se sigue vendiendo aparte


def test_falta_guisado_nunca_se_pone_un_extra(cuaderno, monkeypatch):
    tiempos = [dict(t) for t in CATALOGO["paquetes"][0]["tiempos"]]
    tiempos[2] = {**tiempos[2], "opciones": [{"id": "p-chile", "nombre": "Chile relleno"}, {"id": "p-gorditas", "nombre": "Gorditas"}]}
    monkeypatch.setattr(pedidos, "catalogo_del_dia", lambda rid: {**CATALOGO, "paquetes": [{**CATALOGO["paquetes"][0], "tiempos": tiempos}]})
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-sopa", "p-consome"), ("t-arroz", "p-arroz"), ("t-guisado", "p-sopa-extra")])])
    r = _anotar()
    # Lo que eligió la IA ("Sopa extra") no vale, y el guisado NUNCA se adivina: esa comida no se anota y queda el aviso
    assert cuaderno["creados"] == [] and r["accion"] == "nada" and "no se supo qué guisado" in r["motivo"]
    assert "no se supo qué guisado" in cuaderno["borrador"]["sin_anotar"]


def test_sin_guisado_lo_demas_del_pedido_si_se_anota(cuaderno, monkeypatch):
    tiempos = [dict(t) for t in CATALOGO["paquetes"][0]["tiempos"]]
    tiempos[2] = {**tiempos[2], "opciones": [{"id": "p-chile", "nombre": "Chile relleno"}, {"id": "p-gorditas", "nombre": "Gorditas"}]}
    monkeypatch.setattr(pedidos, "catalogo_del_dia", lambda rid: {**CATALOGO, "paquetes": [{**CATALOGO["paquetes"][0], "tiempos": tiempos}]})
    sin_guisado = _corrida([("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])
    sin_guisado.notas = "Filete de pescado"
    cuaderno["leido"] = _leido(paquetes=[sin_guisado], platillos=[_pechuga()])
    assert _anotar()["accion"] == "anotado"
    creado = cuaderno["creados"][0]
    assert creado["paquetes"] == [] and [i["platillo_id"] for i in creado["items"]] == ["p-pechuga"]
    assert "1 comida SIN ANOTAR: no se supo qué guisado (dijo: Filete de pescado)" in creado["notas"]


def test_tiempo_con_una_sola_opcion_se_manda_explicito(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])])
    _anotar()
    selecciones = {s["tiempo_id"]: s["platillo_id"] for s in cuaderno["creados"][0]["paquetes"][0]["selecciones"]}
    assert selecciones["t-agua"] == "p-naranja"
    assert cuaderno["creados"][0]["notas"] is None


def test_lugar_por_confirmar_no_se_duplica_con_lecturas_a_la_vez(monkeypatch):
    import threading
    tabla, barrera = [], threading.Barrier(3)

    class Consulta:
        def __init__(self):
            self.insertar = None
        def select(self, *a): return self
        def eq(self, *a): return self
        def limit(self, *a): return self
        def insert(self, fila):
            self.insertar = fila
            return self
        def execute(self):
            if self.insertar:
                tabla.append({**self.insertar, "id": f"s{len(tabla)}"})
                return SimpleNamespace(data=[tabla[-1]])
            vistos = list(tabla)
            time.sleep(0.05)  # Las tres lecturas ven "no existe" si nada las ordena
            return SimpleNamespace(data=vistos[:1])

    monkeypatch.setattr(pedidos.supabase, "table", lambda nombre: Consulta())
    hilos = [threading.Thread(target=lambda: (barrera.wait(), pedidos.lugar_por_confirmar("r1"))) for _ in range(3)]
    for h in hilos: h.start()
    for h in hilos: h.join()
    assert len(tabla) == 1


# --- Costumbre: lo que no dijo hoy sale de sus días anteriores, y se ve en las notas ---

def test_lo_que_se_tomo_de_su_costumbre_queda_en_las_notas(cuaderno):
    cuaderno["leido"] = _leido(
        paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-espagueti")])],
        hora="14:00", costumbre=["hora 14:00", "consomé y espagueti"],
    )
    r = _anotar()
    assert r["accion"] == "anotado"
    assert cuaderno["creados"][0]["notas"] == "📋 Como siempre: hora 14:00; consomé y espagueti"
    assert cuaderno["creados"][0]["hora_programada"].endswith("14:00:00-06:00")


def test_sin_hora_usa_la_hora_que_acostumbra(cuaderno, monkeypatch):
    monkeypatch.setattr(bot.perfil_cliente, "cargar", lambda *a: PerfilCliente(pedidos=4, hora_frecuente="14:30"))
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])],
                               hora=None)
    _anotar()
    creado = cuaderno["creados"][0]
    assert creado["hora_programada"].endswith("14:30:00-06:00")
    assert creado["notas"] == "📋 Como siempre: hora 14:30"


def test_sin_lugar_usa_su_lugar_de_siempre_y_lo_avisa(cuaderno, monkeypatch):
    from app.services.perfil_cliente import Preferencia
    perfil = PerfilCliente(pedidos=4, lugar=Preferencia(valor="ACME Plaza Azul", veces=4, de=4, id="s-acme"))
    monkeypatch.setattr(bot.perfil_cliente, "cargar", lambda *a: perfil)
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])],
                               sede_id=None, lugar=None)
    _anotar()
    creado = cuaderno["creados"][0]
    assert creado["sede_id"] == "s-acme"
    assert creado["notas"] == "📋 Como siempre: lugar ACME Plaza Azul"


def test_revisar_arriba_y_costumbre_abajo():
    assert bot._juntar_notas("⚠ Revisar: no dijo guisado", ["hora 14:00", "hora 14:00", " "]) == \
        "⚠ Revisar: no dijo guisado\n📋 Como siempre: hora 14:00"
    assert bot._juntar_notas(None, []) is None


def test_la_ia_recibe_la_instruccion_de_usar_la_costumbre():
    assert "de_costumbre" in ai_service.PedidoLeido.model_fields
    assert "El GUISADO NUNCA" in ai_service.INSTRUCCIONES_CUADERNO
    assert "suele_recibir_a_las" in ai_service.INSTRUCCIONES_CUADERNO


def test_sin_lugar_usa_el_que_le_puso_la_duena(cuaderno, monkeypatch):
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"lugar_de_siempre": {"id": "s-acme", "nombre": "ACME Plaza Azul"}})
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])],
                               sede_id=None, lugar=None)
    _anotar()
    assert cuaderno["creados"][0]["sede_id"] == "s-acme"
    assert "lugar ACME Plaza Azul" in cuaderno["creados"][0]["notas"]


def test_info_cliente_nunca_da_el_lugar_interno_como_de_siempre(monkeypatch):
    filas = {"datos": []}

    class Consulta:
        def __getattr__(self, nombre):
            return lambda *a, **k: self
        def execute(self):
            return SimpleNamespace(data=filas["datos"])

    monkeypatch.setattr(bot.supabase, "table", lambda nombre: Consulta())
    filas["datos"] = [{"nombre": "Ara", "notas": None, "sede_habitual_id": "s-int",
                       "sedes_entrega": {"nombre": pedidos.LUGAR_POR_CONFIRMAR, "activa": False}}]
    assert "lugar_de_siempre" not in bot._info_cliente("r1", "52155", None, PerfilCliente())
    filas["datos"] = [{"nombre": "Ara", "notas": None, "sede_habitual_id": "s-acme",
                       "sedes_entrega": {"nombre": "ACME Plaza Azul", "activa": True}}]
    assert bot._info_cliente("r1", "52155", None, PerfilCliente())["lugar_de_siempre"] == {"id": "s-acme", "nombre": "ACME Plaza Azul"}


# --- Ficha de costumbre guardada por cliente ---

def _ficha_ia(**cambios):
    datos = {"es_cliente": True, "lugar": None, "lugar_sede_id": None, "hora": None, "sopa": None, "arroz": None, "lo_de_siempre": None,
             "nombre": None, "evidencia": [], "dias_leidos": 0}
    return ai_service.CostumbreIA(**{**datos, **cambios})


class _TablaClientes:
    """Imita supabase.table('clientes') para _asegurar_costumbre: registra los upsert."""
    def __init__(self, guardadas):
        self.guardadas = guardadas
    def upsert(self, fila, on_conflict=None):
        self.guardadas.append((fila, on_conflict))
        return self
    def execute(self):
        return SimpleNamespace(data=[])


def test_la_ficha_se_genera_una_vez_al_dia_y_se_guarda(monkeypatch):
    guardadas = []
    monkeypatch.setattr(bot.supabase, "table", lambda nombre: _TablaClientes(guardadas))
    monkeypatch.setattr(ai_service, "resumir_costumbre",
                        lambda *a: _ficha_ia(hora="14:00", sopa="Consomé", lugar_sede_id="s-acme", evidencia=["consomé 5 de 6 días"]))
    previos = [{"fecha": "12/11 13:00", "rol": "cliente", "texto": "lo de siempre"}]
    sedes = [{"id": "s-acme", "nombre": "ACME"}]

    nuevo = bot._asegurar_costumbre("r1", "52155", {"_ficha": {}}, previos, "El Comedor", sedes, CDMX, "2026-11-16")
    assert nuevo["costumbre"]["hora"] == "14:00" and nuevo["costumbre"]["lugar_sede_id"] == "s-acme"
    fila, conflicto = guardadas[0]
    assert conflicto == "restaurante_id,telefono" and fila["costumbre"]["sopa"] == "Consomé" and fila["costumbre_al"]

    # Ya es de hoy: no se vuelve a pedir ni a guardar
    de_hoy = {"_ficha": {"ia": fila["costumbre"], "al": "2026-11-16T12:00:00-06:00"}}
    assert bot._asegurar_costumbre("r1", "52155", de_hoy, previos, "El Comedor", sedes, CDMX, "2026-11-16") is de_hoy
    assert len(guardadas) == 1
    # De esta semana: tampoco se rehace (la ficha dura 7 días)
    ayer = {"_ficha": {"ia": fila["costumbre"], "al": "2026-11-15T12:00:00-06:00"}}
    bot._asegurar_costumbre("r1", "52155", ayer, previos, "El Comedor", sedes, CDMX, "2026-11-16")
    assert len(guardadas) == 1
    # De hace más de una semana: se rehace
    vieja = {"_ficha": {"ia": fila["costumbre"], "al": "2026-11-08T12:00:00-06:00"}}
    bot._asegurar_costumbre("r1", "52155", vieja, previos, "El Comedor", sedes, CDMX, "2026-11-16")
    assert len(guardadas) == 2


def test_la_ficha_no_se_guarda_al_simular_y_limpia_datos_invalidos(monkeypatch):
    guardadas = []
    monkeypatch.setattr(bot.supabase, "table", lambda nombre: _TablaClientes(guardadas))
    monkeypatch.setattr(ai_service, "resumir_costumbre", lambda *a: _ficha_ia(hora="a la una", lugar_sede_id="inventado", sopa="Consomé"))
    r = bot._asegurar_costumbre("r1", "52155", {}, [{"fecha": "x", "rol": "cliente", "texto": "hola"}], "N", [], CDMX, "2026-11-16", simular=True)
    assert guardadas == []
    assert r["costumbre"]["hora"] is None and r["costumbre"]["lugar_sede_id"] is None and r["costumbre"]["sopa"] == "Consomé"


def test_lo_que_corrigio_la_duena_manda():
    ficha = bot.ficha_final({"hora": "13:00", "sopa": "Sopa", "arroz": "Arroz"}, {"hora": "14:30", "sopa": "", "arroz": None})
    assert ficha["hora"] == "14:30" and ficha["sopa"] == "Sopa" and ficha["arroz"] == "Arroz"
    assert ficha["corregido_por_la_duena"] == ["hora"]
    assert bot.ficha_final(None, None) is None
    assert bot.ficha_final({"evidencia": [], "dias_leidos": 0}, None) is None


def test_respaldo_con_la_ficha_hora_lugar_sopa_y_arroz(cuaderno, monkeypatch):
    ficha = {"hora": "14:15", "lugar_sede_id": "s-acme", "sopa": "Consomé", "arroz": "Espagueti"}
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": ficha, "_ficha": {"al": "2099-01-01T00:00:00+00:00"}})
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-gorditas")])], sede_id=None, lugar=None, hora=None)
    r = _anotar()
    creado = cuaderno["creados"][0]
    selecciones = {s["tiempo_id"]: s["platillo_id"] for s in creado["paquetes"][0]["selecciones"]}
    assert r["accion"] == "anotado"
    assert selecciones["t-sopa"] == "p-consome" and selecciones["t-arroz"] == "p-espagueti"
    assert creado["sede_id"] == "s-acme" and creado["hora_programada"].endswith("14:15:00-06:00")
    assert creado["notas"].startswith("📋 Como siempre:") and "⚠" not in creado["notas"]
    for dato in ("consomé", "espagueti", "lugar ACME Plaza Azul", "hora 14:15"):
        assert dato in creado["notas"]


def test_la_ficha_de_la_duena_gana_sobre_el_ultimo_lugar(cuaderno, monkeypatch):
    sedes = CATALOGO["sedes"] + [{"id": "s-kiosko", "nombre": "Kiosko"}]
    monkeypatch.setattr(pedidos, "catalogo_del_dia", lambda rid: {**CATALOGO, "sedes": sedes})
    ficha = bot.ficha_final({"lugar_sede_id": "s-acme"}, {"lugar_sede_id": "s-kiosko"})
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": ficha, "lugar_de_siempre": {"id": "s-acme", "nombre": "ACME"}})
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])],
                               sede_id=None, lugar=None)
    _anotar()
    assert cuaderno["creados"][0]["sede_id"] == "s-kiosko"


def test_siempre_frijoles_en_vez_de_arroz(cuaderno, monkeypatch):
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": {"arroz": "Frijoles"}})
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome")])])
    _anotar()
    paquete = cuaderno["creados"][0]["paquetes"][0]
    assert "t-arroz" not in {s["tiempo_id"] for s in paquete["selecciones"]}
    assert "frijoles en vez de arroz" in paquete["notas"].lower()
    assert "frijoles en vez de arroz" in cuaderno["creados"][0]["notas"]


def test_anotar_genera_la_ficha_con_los_dias_anteriores(cuaderno, monkeypatch):
    guardadas = []
    real_table = bot.supabase.table
    monkeypatch.setattr(bot.supabase, "table", lambda nombre: _TablaClientes(guardadas) if nombre == "clientes" else real_table(nombre))
    cuaderno["previos"] = {"platica": [{"fecha": "12/11 12:00", "rol": "cliente", "texto": "consomé y arroz a las 2"}],
                           "nombre_en_contactos": None, "nombre_whatsapp_anterior": None}
    cuaderno["ficha_ia"] = _ficha_ia(hora="14:00", evidencia=["a las 2 en 3 de 3 días"])
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])], hora=None)
    _anotar()
    assert cuaderno["fichas_pedidas"] == [1] and len(guardadas) == 1
    assert cuaderno["llamadas_ia"][0][3]["costumbre"]["hora"] == "14:00"           # La IA recibe la ficha
    assert not any(k.startswith("_") for k in cuaderno["llamadas_ia"][0][3])         # Sin datos internos
    assert cuaderno["creados"][0]["hora_programada"].endswith("14:00:00-06:00")


def test_info_cliente_sin_la_migracion_sigue_sin_ficha(monkeypatch):
    llamadas = []

    class Consulta:
        def __init__(self):
            self.columnas = ""
        def select(self, columnas):
            self.columnas = columnas
            return self
        def __getattr__(self, nombre):
            return lambda *a, **k: self
        def execute(self):
            llamadas.append(self.columnas)
            if "costumbre" in self.columnas:
                raise Exception("column clientes.costumbre does not exist")
            return SimpleNamespace(data=[{"nombre": "Ara", "notas": None, "sede_habitual_id": None, "sedes_entrega": None}])

    monkeypatch.setattr(bot, "_hay_columnas_ficha", True)
    monkeypatch.setattr(bot.supabase, "table", lambda nombre: Consulta())
    info = bot._info_cliente("r1", "52155", None, PerfilCliente())
    assert info["nombre"] == "Ara" and "costumbre" not in info
    bot._info_cliente("r1", "52155", None, PerfilCliente())
    assert sum("costumbre" in c for c in llamadas) == 1  # Ya no lo vuelve a intentar
    assert bot._asegurar_costumbre("r1", "52155", info, [{"texto": "x"}], "N", [], CDMX, "2026-11-16") is info


def test_esquema_de_costumbre_compatible_con_gemini():
    from google.genai import _transformers
    assert _transformers.t_schema(None, ai_service.CostumbreIA) is not None


def test_el_agua_incluida_no_es_costumbre():
    assert bot._juntar_notas(None, ["agua incluida con la carta"]) is None
    assert bot._juntar_notas(None, ["Agua de naranja", "consomé"]) == "📋 Como siempre: consomé"
    assert bot._juntar_notas(None, ["agua y consomé"]) == "📋 Como siempre: agua y consomé"  # Trae algo más: se queda
    assert "agua" in ai_service.INSTRUCCIONES_CUADERNO and "NO va lo que siempre viene" in ai_service.INSTRUCCIONES_CUADERNO


# --- Al encender: en cuanto el WhatsApp está conectado, se relee todo el día una sola vez ---

def test_al_encender_espera_la_conexion_y_relee_el_dia(monkeypatch):
    import asyncio
    from app.api.v1 import webhooks
    estados = iter(["close", "connecting", "open"])
    releidos = []

    async def releer(inst, forzar=True):
        releidos.append(inst)
        return 7

    monkeypatch.setattr(webhooks.settings, "BOT_MODO", "cuaderno")
    monkeypatch.setattr(webhooks, "_ultima_relectura", {})
    monkeypatch.setattr(webhooks, "instancias_activas", lambda: ["cocina_r1"])
    monkeypatch.setattr(webhooks, "estado_whatsapp", lambda inst: next(estados))
    monkeypatch.setattr(webhooks, "releer_el_dia", releer)
    # Antes de releer: se copia la agenda del celular y se une lo guardado con código LID de números ya conocidos
    antes = []
    monkeypatch.setattr(webhooks.agenda, "refrescar", lambda inst, forzar=False: antes.append(("agenda", forzar)) or 0)
    monkeypatch.setattr(webhooks, "cuenta_por_instancia", lambda inst: CuentaWhatsApp("r1", inst, True, {}))
    monkeypatch.setattr(webhooks, "_zona", lambda cuenta: CDMX)
    monkeypatch.setattr(webhooks.vincular, "unir_conocidos", lambda rid, hoy: antes.append(("unir", rid)) or 0)
    asyncio.run(webhooks.releer_al_encender(espera=0, intentos=5, asentar=0))
    assert releidos == ["cocina_r1"] and antes == [("agenda", True), ("unir", "r1")]

    # El aviso de "conectado" llega casi al mismo tiempo: no se relee dos veces
    async def sin_espera(s):
        return None

    monkeypatch.setattr(webhooks.asyncio, "sleep", sin_espera)
    asyncio.run(webhooks._releer_al_conectar("cocina_r1"))
    assert releidos == ["cocina_r1"]


def test_al_encender_sin_whatsapp_conectado_no_relee(monkeypatch):
    import asyncio
    from app.api.v1 import webhooks
    releidos = []

    async def releer(inst, forzar=True):
        releidos.append(inst)
        return 0

    monkeypatch.setattr(webhooks.settings, "BOT_MODO", "cuaderno")
    monkeypatch.setattr(webhooks, "_ultima_relectura", {})
    monkeypatch.setattr(webhooks, "instancias_activas", lambda: ["cocina_r1"])
    monkeypatch.setattr(webhooks, "estado_whatsapp", lambda inst: "connecting")  # Esperando QR
    monkeypatch.setattr(webhooks, "releer_el_dia", releer)
    asyncio.run(webhooks.releer_al_encender(espera=0, intentos=3, asentar=0))
    assert releidos == []


def test_si_falla_la_relectura_se_puede_volver_a_intentar(monkeypatch):
    import asyncio
    from app.api.v1 import webhooks
    llamadas = []

    async def falla(inst, forzar=True):
        llamadas.append(inst)
        raise RuntimeError("Evolution no respondió")

    async def sin_espera(s):
        return None

    monkeypatch.setattr(webhooks, "_ultima_relectura", {})
    monkeypatch.setattr(webhooks, "releer_el_dia", falla)
    monkeypatch.setattr(webhooks.asyncio, "sleep", sin_espera)
    asyncio.run(webhooks._releer_una_vez("cocina_r1", "prueba"))
    assert llamadas == ["cocina_r1"] * 3          # Reintenta 3 veces
    asyncio.run(webhooks._releer_una_vez("cocina_r1", "prueba"))
    assert len(llamadas) == 6                     # Y como falló, se puede volver a intentar


def test_sin_menu_del_dia_lo_dice_claro(cuaderno, monkeypatch):
    monkeypatch.setattr(pedidos, "catalogo_del_dia", lambda rid: {**CATALOGO, "paquetes": []})
    monkeypatch.setattr(bot, "_avisado_sin_menu", {})
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile")])])  # La IA no tiene corrida que elegir
    r = _anotar()
    assert r["accion"] == "nada" and "menú del día" in r["motivo"]
    assert cuaderno["creados"] == []


def test_sin_menu_la_carta_si_se_anota(cuaderno, monkeypatch):
    monkeypatch.setattr(pedidos, "catalogo_del_dia", lambda rid: {**CATALOGO, "paquetes": []})
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    assert _anotar()["accion"] == "anotado"


# --- Ahorro de la IA ---

def test_sin_mensajes_nuevos_no_se_llama_a_la_ia(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])])
    assert _anotar()["accion"] == "anotado"
    r = _anotar(como_nuevo=False)
    assert r == {"accion": "sin_cambios", "motivo": "sin mensajes nuevos"} and len(cuaderno["llamadas_ia"]) == 1


def test_cortesias_despues_del_pedido_no_se_leen(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])])
    _anotar()
    cuaderno["historial"] += [{"rol": "duena", "texto": "Si gusta salir por su pedido", "ts": "x"},
                              {"rol": "cliente", "texto": "Voy, gracias 🙏", "ts": "x"}]
    assert _anotar(como_nuevo=False)["motivo"] == "solo mensajes de cortesía"
    cuaderno["historial"] += [{"rol": "cliente", "texto": "Mejor cámbiamelo a gorditas", "ts": "x"}]
    _anotar(como_nuevo=False)
    assert len(cuaderno["llamadas_ia"]) == 2  # Un cambio de verdad sí se lee


def test_releer_vuelve_a_leer_todo(cuaderno):
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])])
    _anotar()
    bot.olvidar_lecturas()
    _anotar(como_nuevo=False)
    assert len(cuaderno["llamadas_ia"]) == 2


def test_quien_no_es_cliente_no_se_lee_salvo_que_hable_de_comida(cuaderno, monkeypatch):
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": {"es_cliente": False}})
    cuaderno["historial"] = [{"rol": "cliente", "texto": "Mañana le llevo el pollo a las 8", "ts": "x"}]
    r = _anotar()
    assert r["accion"] == "nada" and "no es cliente" in r["motivo"] and cuaderno["llamadas_ia"] == []
    cuaderno["historial"] = [{"rol": "cliente", "texto": "Hoy sí me mandas una comida de chile relleno?", "ts": "x"}]
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])])
    assert _anotar()["accion"] == "anotado"


def test_con_ficha_van_menos_mensajes_anteriores(cuaderno, monkeypatch):
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": {"sopa": "Consomé"}, "_ficha": {"al": "2099-01-01T00:00:00+00:00"}})
    cuaderno["previos"] = {"platica": [{"fecha": "01/11", "rol": "cliente", "texto": f"m{i}"} for i in range(150)],
                           "nombre_en_contactos": None, "nombre_whatsapp_anterior": None}
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])])
    _anotar()
    anteriores = cuaderno["llamadas_ia"][0][6]
    assert len(anteriores) == bot.ANTERIORES_CON_FICHA and anteriores[-1]["texto"] == "m149"


def test_ficha_se_rehace_cada_semana():
    assert bot._es_reciente("2026-11-10T12:00:00-06:00", CDMX, "2026-11-16", 7)
    assert not bot._es_reciente("2026-11-09T12:00:00-06:00", CDMX, "2026-11-16", 7)


def test_cortesias():
    for t in ("gracias!!", "Muchas gracias 🙏", "Va ahorita voy", "Si gusta salir por su pedido",
              "A 3 minutos de llegar con su pedido", "👍", "Gracias. Quedo pendiente"):
        assert bot.es_cortesia(t), t
    for t in ("Arroz está bien", "Sí", "me cambias a costilla", "[foto, archivo o sticker]", "Paga exacto?"):
        assert not bot.es_cortesia(t), t


def test_catalogo_corto_y_vuelta_a_los_ids_reales():
    corto, reales = ai_service.catalogo_compacto({**CATALOGO, "platillos": CATALOGO["platillos"] + [{"id": "p-chile", "nombre": "Chile relleno", "categoria": "GUISADO"}]})
    ids = {o["nombre"]: o["id"] for t in corto["paquetes"][0]["tiempos"] for o in t["opciones"]}
    assert ids["Consomé"].startswith("P") and corto["sedes"][0]["id"] == "S1" and corto["paquetes"][0]["id"] == "C1"
    chile = next(p["id"] for p in corto["platillos"] if p["nombre"] == "Chile relleno")
    assert chile == ids["Chile relleno"]  # El mismo platillo lleva el mismo id corto en la carta y en la corrida
    leido = _leido(paquetes=[ai_service.PaqueteIA(paquete_id="C1", cantidad=1, notas=None, omitidos=[],
                                                   selecciones=[ai_service.SeleccionIA(tiempo_id="T1", platillo_id=ids["Consomé"])])],
                   platillos=[ai_service.PlatilloIA(platillo_id=chile, cantidad=1, notas=None, modificadores=[])], sede_id="S1")
    ai_service.devolver_ids(leido, reales)
    assert leido.pedido.sede_id == "s-acme" and leido.pedido.platillos[0].platillo_id == "p-chile"
    assert leido.pedido.paquetes[0].paquete_id == "pq-corrida"
    assert (leido.pedido.paquetes[0].selecciones[0].tiempo_id, leido.pedido.paquetes[0].selecciones[0].platillo_id) == ("t-sopa", "p-consome")
    import json
    assert len(json.dumps(corto, ensure_ascii=False)) < len(json.dumps(CATALOGO, ensure_ascii=False))


# --- Clientes con LID: aprender su número cuando un mensaje trae los dos ---

def test_mensaje_con_lid_y_numero_se_aprende(api, monkeypatch):
    from app.api.v1 import webhooks
    cliente, estado = api
    aprendidos = []
    monkeypatch.setattr(webhooks, "aprender_lid", lambda lid, tel: aprendidos.append((lid, tel)) or True)
    evento = _evento(msg_id="L1")
    evento["data"]["key"].update(remoteJid="123456789@lid", remoteJidAlt="5215511111111@s.whatsapp.net")
    assert cliente.post(URL, json=evento).status_code == 200
    assert aprendidos == [("lid:123456789", "5215511111111")]
    assert estado["anotados"][0][0] == "5215511111111"  # Va a la plática del número, no a "lid:…"


def test_al_releer_un_chat_no_se_parte_en_dos(monkeypatch):
    import asyncio
    from app.api.v1 import webhooks
    mapa, fusionados = {}, {}
    monkeypatch.setattr(webhooks, "cuenta_por_instancia", lambda i: CuentaWhatsApp("r1", i))
    monkeypatch.setattr(webhooks, "_desde_medianoche", lambda c: 0)
    monkeypatch.setattr(webhooks, "aprender_lid", lambda lid, tel: mapa.setdefault(lid.removeprefix("lid:"), tel) and True)
    monkeypatch.setattr(webhooks, "mapa_lid_a_telefono", lambda *a: dict(mapa))
    monkeypatch.setattr(webhooks, "_lid_juntados", set())
    monkeypatch.setattr(webhooks.conversaciones, "absorber", lambda *a: None)
    monkeypatch.setattr(webhooks.vincular, "unir_cliente_y_pedidos", lambda *a: 0)
    monkeypatch.setattr(webhooks.conversaciones, "fusionar", lambda rid, clave, entradas: fusionados.setdefault(clave, []).extend(entradas))
    monkeypatch.setattr(webhooks.conversaciones, "registrar_mensaje_nuevo", lambda *a: True)
    monkeypatch.setattr(webhooks.lector, "agregar", lambda *a: None)
    ahora = time.time()
    mensajes = [  # El cliente escribe con número; la dueña contesta y su mensaje solo trae el LID
        {"key": {"remoteJid": "999@lid", "remoteJidAlt": "5215522222222@s.whatsapp.net", "fromMe": False, "id": "A"},
         "message": {"conversation": "Una comida de chile relleno"}, "messageType": "conversation", "messageTimestamp": int(ahora)},
        {"key": {"remoteJid": "999@lid", "fromMe": True, "id": "B"},
         "message": {"conversation": "Con gusto"}, "messageType": "conversation", "messageTimestamp": int(ahora) + 1},
    ]
    asyncio.run(webhooks._historial_al_cuaderno("cocina_r1", mensajes))
    assert list(fusionados) == ["5215522222222"] and len(fusionados["5215522222222"]) == 2


def test_aprender_lid_guarda_la_copia(monkeypatch, tmp_path):
    from app.services import whatsapp_evolution as ev
    monkeypatch.setattr(ev.settings, "MAPA_LID_ARCHIVO", str(tmp_path / "mapa.json"))
    monkeypatch.setattr(ev, "_mapa_lid", {})
    assert ev.aprender_lid("lid:777", "5215533333333@s.whatsapp.net") is True
    assert ev.aprender_lid("777", "5215533333333") is False  # Ya lo sabía
    assert ev._leer_mapa_guardado() == {"777": "5215533333333"}
    assert ev.aprender_lid("abc", "123") is False


# --- WhatsApp "mudo": conectado pero sin mensajes ---

def test_whatsapp_mudo():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.services.humano import whatsapp_mudo
    h = {"dias": [1, 2, 3, 4, 5], "inicio": "09:00", "fin": "16:00"}
    z = ZoneInfo(CDMX)
    martes_12 = datetime(2026, 11, 17, 12, 0, tzinfo=z)
    ayer = datetime(2026, 11, 16, 15, 18, tzinfo=z).timestamp()
    assert whatsapp_mudo(h, CDMX, ayer, martes_12)                                    # Nada desde ayer: mudo
    assert not whatsapp_mudo(h, CDMX, martes_12.timestamp() - 600, martes_12)          # Hace 10 min llegó algo
    assert not whatsapp_mudo(h, CDMX, ayer, datetime(2026, 11, 17, 9, 30, tzinfo=z))   # Recién abrieron
    assert not whatsapp_mudo(h, CDMX, ayer, datetime(2026, 11, 17, 18, 0, tzinfo=z))   # Ya cerraron
    assert not whatsapp_mudo(h, CDMX, ayer, datetime(2026, 11, 15, 12, 0, tzinfo=z))   # Domingo
    assert whatsapp_mudo(h, CDMX, None, martes_12)                                     # No se sabe: avisar


def test_arroz_en_lugar_de_consome_se_anota_sin_sopa(cuaderno):
    # "me podría dar arroz en lugar de consomé": la IA quita la SOPA y el pedido sale sin sopa, sin aviso de revisar
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-arroz", "p-arroz")], omitidos=["SOPA"])])
    r = _anotar()
    assert r["accion"] == "anotado"
    paquete = cuaderno["creados"][0]["paquetes"][0]
    assert "t-sopa" not in {s["tiempo_id"] for s in paquete["selecciones"]}
    assert "no dijo sopa" not in (cuaderno["creados"][0]["notas"] or "")


def test_sin_sopa_cuando_la_base_la_exige_se_anota_con_nota():
    catalogo = {"platillos": [], "paquetes": [{"id": "pq", "tiempos": [
        {"id": "t-sopa", "nombre": "Sopa", "categoria": "SOPA", "obligatorio": True,
         "opciones": [{"id": "p-consome", "nombre": "Consomé"}, {"id": "p-fideo", "nombre": "Sopa de fideo"}]},
        {"id": "t-guisado", "nombre": "Guisado", "categoria": "GUISADO", "obligatorio": True,
         "opciones": [{"id": "p-chile", "nombre": "Chile relleno"}, {"id": "p-mole", "nombre": "Mole"}]},
    ]}]}
    pedido = ai_service.PedidoIA(
        platillos=[], paquetes=[ai_service.PaqueteIA(paquete_id="pq", cantidad=1, notas=None, omitidos=["SOPA"],
                                                     selecciones=[ai_service.SeleccionIA(tiempo_id="t-guisado", platillo_id="p-chile")])],
        sede_id=None, lugar_entrega=None, hora_entrega=None, metodo_pago=None, nombre_cliente=None)
    _, paquetes, avisos, _ = bot._armar_para_cuaderno(pedido, catalogo, PerfilCliente())
    assert "t-sopa" in {s["tiempo_id"] for s in paquetes[0]["selecciones"]}
    assert "sin sopa" in paquetes[0]["notas"].lower() and avisos == []


def test_lugares_con_apodo():
    sedes = [{"id": "s-lmn", "nombre": "LMN - Foro Verde - Local 14 (QRS)"}, {"id": "s-acme", "nombre": "ACME Plaza Azul"}]
    assert pedidos.lugar_de_entrega(sedes, None, "QRS")["id"] == "s-lmn"
    assert pedidos.lugar_de_entrega(sedes, None, "LMN - Foro Verde - Local 14")["id"] == "s-lmn"
    assert pedidos.lugar_de_entrega(sedes, None, "acme plaza azul")["id"] == "s-acme"
    assert pedidos.lugar_de_entrega(sedes, None, "Kiosko") is None
    assert pedidos.claves_del_lugar("Notaría - Torre Laguna (Notaría, Laguna)") >= {"notaria", "laguna"}


# --- Avisos en el panel: cambio que llegó tarde y nota de voz sin pedido ---

def test_cambio_que_llega_tarde_deja_aviso_en_el_pedido(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    cuaderno["preparando"].add("uuid-1")
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    assert _anotar()["accion"] == "no_se_cambia"
    # Estos datos de prueba no traen los renglones del pedido: sin detalle, el aviso manda a revisar el chat
    assert cuaderno["guardados"]["uuid-1"]["notas"] == f"⚠ Revisar: {bot.CAMBIO_TARDE}: revisa su chat"
    assert "terminado" not in cuaderno["guardados"]["uuid-1"]["notas"]
    antes = len(cuaderno["actualizados"])
    assert _anotar()["accion"] == "no_se_cambia" and len(cuaderno["actualizados"]) == antes  # No se repite el aviso


def test_cancelacion_que_llega_tarde_no_cancela_y_avisa(cuaderno):
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    cuaderno["preparando"].add("uuid-1")
    cuaderno["leido"] = _leido(hay=False, cancelado=True)
    assert _anotar()["accion"] == "no_se_cambia" and cuaderno["cancelados"] == []
    assert bot.CANCELACION_TARDE in cuaderno["guardados"]["uuid-1"]["notas"]
    # Si después ya no cancela pero pide un cambio, el aviso de cambio sustituye al de cancelación
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    assert _anotar()["accion"] == "no_se_cambia"
    assert cuaderno["guardados"]["uuid-1"]["notas"] == f"⚠ Revisar: {bot.CAMBIO_TARDE}: revisa su chat"


def test_notas_con_aviso_respeta_lo_que_ya_habia():
    assert bot.notas_con_aviso(None, "x") == "⚠ Revisar: x"
    assert bot.notas_con_aviso("⚠ Revisar: no dijo sopa\n📋 Como siempre: hora 14:00", "x") == \
        "⚠ Revisar: no dijo sopa; x\n📋 Como siempre: hora 14:00"
    assert bot.notas_con_aviso("📋 Como siempre: hora 14:00", "x") == "⚠ Revisar: x\n📋 Como siempre: hora 14:00"
    assert bot.notas_con_aviso("⚠ Revisar: x", "x") == "⚠ Revisar: x"


def test_nota_de_voz_sin_pedido_se_avisa():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.services import sin_pedido
    hoy_ts =datetime.now(ZoneInfo(CDMX)).isoformat()
    hoy = datetime.now(ZoneInfo(CDMX)).date().isoformat()
    voz = [{"rol": "cliente", "texto": "Buenas tardes", "ts": hoy_ts}, {"rol": "cliente", "texto": "[nota de voz]", "ts": hoy_ts}]
    aviso = sin_pedido.revisar_chat(voz, None, CDMX, hoy)
    assert aviso["tipo"] == "voz" and aviso["ultimo_texto"] == "Buenas tardes"
    # Con pedido de hoy no se avisa aquí (el pedido ya trae su "⚠ Revisar")
    assert sin_pedido.revisar_chat(voz, {"pedido_id": "p1", "fecha": hoy}, CDMX, hoy) is None
    # Un pedido de ayer no cuenta como pedido de hoy
    assert sin_pedido.revisar_chat(voz, {"pedido_id": "p1", "fecha": "2020-01-01"}, CDMX, hoy)["tipo"] == "voz"
    foto = [{"rol": "cliente", "texto": "[foto, archivo o sticker]", "ts": hoy_ts}]
    assert sin_pedido.revisar_chat(foto, None, CDMX, hoy)["tipo"] == "foto"
    # Solo texto, o voz de la dueña, o voz de otro día: nada que avisar
    assert sin_pedido.revisar_chat([{"rol": "cliente", "texto": "hola", "ts": hoy_ts}], None, CDMX, hoy) is None
    assert sin_pedido.revisar_chat([{"rol": "duena", "texto": "[nota de voz]", "ts": hoy_ts}], None, CDMX, hoy) is None
    assert sin_pedido.revisar_chat([{"rol": "cliente", "texto": "[nota de voz]", "ts": "2020-01-01T18:00:00+00:00"}], None, CDMX, hoy) is None


def test_al_conocer_el_numero_los_pedidos_del_lid_pasan_al_numero(api, monkeypatch):
    """Si no, mañana que escriba con su número no se encuentra su lugar de siempre (está guardado con el código)."""
    from app.api.v1 import webhooks
    cliente, estado = api
    pasados = []
    estado["mapa"] = {"333333333333333": "5215511111111"}
    monkeypatch.setattr(webhooks.vincular, "unir_cliente_y_pedidos", lambda rid, lid, tel: pasados.append((lid, tel)) or 1)
    cliente.post(URL, json=_evento(msg_id="U1", texto="Una comida"))
    cliente.post(URL, json=_evento(msg_id="U2", texto="con consomé"))
    assert pasados == [("lid:333333333333333", "5215511111111")]  # Una sola vez


def test_lo_que_no_se_pudo_anotar_queda_marcado_para_avisar_en_hoy(cuaderno):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.services import sin_pedido
    hoy = datetime.now(ZoneInfo(CDMX)).date().isoformat()
    # Pidió algo que no está en el menú: la IA no lo cambia por otro, lo apunta en faltantes y no hay nada que anotar
    cuaderno["leido"] = _leido(faltantes=["pidió omelette de jamón y no está en el menú de hoy"])
    r = _anotar()
    assert r["accion"] == "nada" and "omelette" in r["motivo"] and cuaderno["creados"] == []
    assert cuaderno["borrador"] == {"sin_anotar": "pidió omelette de jamón y no está en el menú de hoy", "fecha": hoy}
    ts = datetime.now(ZoneInfo(CDMX)).isoformat()
    aviso = sin_pedido.revisar_chat([{"rol": "cliente", "texto": "Me prepara un omelette de jamón", "ts": ts}], cuaderno["borrador"], CDMX, hoy)
    assert aviso["tipo"] == "duda" and "omelette" in aviso["motivo"] and aviso["ultimo_texto"] == "Me prepara un omelette de jamón"
    # En cuanto se anota su pedido, el aviso se quita solo
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    assert _anotar()["accion"] == "anotado" and cuaderno["borrador"]["pedido_id"] == "uuid-1"
    assert sin_pedido.revisar_chat([{"rol": "cliente", "texto": "x", "ts": ts}], cuaderno["borrador"], CDMX, hoy) is None


@pytest.mark.parametrize("texto, lugar, dicho", [
    ("Gerardo Álvarez, ACME, a las 13.30", "ACME Plaza Azul", True),
    ("para Fernando Prado en corporativo kioscko", "Kiosko - Empresas Delta", True),          # Mal escrito
    ("Para Isabel del gimnasiocumbre", "Gimnasio Cumbre - Nave Jardines", True),                    # Todo junto
    ("Para el edificio Nav, a nombre de Alan", "Gimnasio Cumbre - Nave Jardines", True),
    ("De la QRS a nombre de VIGÚ", "LMN - Foro Verde - Local 14 (QRS)", True),                # Apodo entre paréntesis
    ("HUGO PRADOO OFICINAS DE NOTARIA", "Notaría - Torre Laguna", True),
    ("Le encargo filete, lentejas y arroz por favor", "ACME Plaza Azul", False),
    ("Una comida de pollo con mole, gracias", "Kiosko - Empresas Delta", False),
])
def test_lugar_dicho_hoy(texto, lugar, dicho):
    assert bot.lugar_dicho_hoy([{"rol": "cliente", "texto": texto}], lugar) is dicho


def test_el_lugar_que_asigno_la_duena_no_se_regresa_al_que_la_ia_saco_de_dias_anteriores(cuaderno, monkeypatch):
    """La IA lee en días anteriores que iba a ACME; la dueña ya le asignó Kiosko y hoy el cliente no dijo lugar."""
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"nombre_whatsapp": "Gerardo", "lugar_de_siempre": {"id": "s-kiosko", "nombre": "Kiosko"}})
    monkeypatch.setattr(pedidos, "catalogo_del_dia", lambda rid: {**CATALOGO, "sedes": [*CATALOGO["sedes"], {"id": "s-kiosko", "nombre": "Kiosko"}]})
    cuaderno["historial"] = [{"rol": "cliente", "texto": "Les encargo una pechuga asada", "ts": "x"}]
    cuaderno["leido"] = _leido(platillos=[_pechuga()], sede_id="s-acme", lugar="ACME")
    _anotar()
    assert cuaderno["creados"][0]["sede_id"] == "s-kiosko"
    assert "lugar Kiosko" in cuaderno["creados"][0]["notas"]
    # Pero si HOY dice otro lugar, vale lo de hoy
    cuaderno["historial"] = [{"rol": "cliente", "texto": "Les encargo 2 comidas para la ACME", "ts": "x"}]
    cuaderno["borrador"] = None
    cuaderno["leido"] = _leido(platillos=[_pechuga()], sede_id="s-acme", lugar="ACME")
    _anotar()
    assert cuaderno["creados"][1]["sede_id"] == "s-acme"


def test_el_nombre_que_puso_la_duena_no_lo_pisa_el_de_perfil(cuaderno, monkeypatch):
    conservados = []
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"nombre": "Alma Serrano", "costumbre": {"nombre": "Alma Serrano", "corregido_por_la_duena": ["nombre"]}})
    monkeypatch.setattr(pedidos, "poner_nombre_al_cliente", lambda rid, tel, nombre: conservados.append(nombre))
    # La IA toma "Gerardo" de su perfil de WhatsApp (hoy nadie lo dijo): vale el nombre de la dueña
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    assert cuaderno["creados"][0]["nombre"] == "Alma Serrano" and conservados == []
    # Hoy dice a nombre de quién va: ese nombre se queda en el pedido y la ficha conserva el de la dueña
    cuaderno["historial"] = [{"rol": "cliente", "texto": "Una pechuga asada en ACME a nombre de Gerardo", "ts": "x"}]
    cuaderno["borrador"] = None
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    assert cuaderno["creados"][1]["nombre"] == "Gerardo" and conservados == ["Alma Serrano"]


# --- Hora pico: el mensaje que ya trae comida se lee pronto ---

def test_parece_pedido():
    for texto in ("2 de costilla con arroz para Kiosko", "Me manda una comida corrida porfa", "Buen día, quiero tortitas con consomé",
                  "una pechuga en crema", "Me apuntas 3 comidas"):
        assert bot.parece_pedido(texto), texto
    for texto in ("Hola buenas tardes", "Gracias", "", None, "Para Kiosko", "Soy Karen"):
        assert not bot.parece_pedido(texto), texto


def test_la_espera_la_decide_el_ultimo_mensaje():
    import asyncio
    from app.services.agrupador import AgrupadorMensajes

    async def correr():
        leidos = []

        async def procesar(clave, eventos):
            leidos.append((clave, list(eventos)))

        lector = AgrupadorMensajes(5, procesar)          # La espera normal es larga…
        lector.agregar("ana", "hola")
        lector.agregar("ana", "2 de costilla", 0.02)     # …pero este mensaje ya trae el pedido: se lee pronto
        lector.agregar("luis", "hola")                   # Un saludo sigue esperando
        await asyncio.sleep(0.15)
        return leidos

    assert asyncio.run(correr()) == [("ana", ["hola", "2 de costilla"])]


def test_la_costumbre_no_cuenta_lo_que_puso_el_sistema():
    from app.services import perfil_cliente

    def pedido(notas):
        return {"notas": notas, "items_pedido": [
            {"pedido_paquete_id": "x", "platillos": {"nombre": "Consomé", "categoria": "SOPA"}},
            {"pedido_paquete_id": "x", "platillos": {"nombre": "Arroz", "categoria": "ARROZ"}},
        ]}

    rellenados = [pedido("⚠ Revisar: no dijo sopa (se puso Consomé)") for _ in range(4)]
    perfil = perfil_cliente.construir(rellenados, CDMX)
    assert perfil.sopa is None                    # El consomé lo puso el sistema: no es su costumbre
    assert perfil.arroz and perfil.arroz.valor == "Arroz"   # El arroz sí lo pidió las 4 veces
    assert perfil_cliente.construir([pedido(None) for _ in range(4)], CDMX).sopa.valor == "Consomé"


# --- El bot no rehace un pedido por cómo agrupa la IA, y cuando ya no se puede cambiar dice QUÉ cambió ---

@pytest.fixture
def con_lineas(cuaderno, monkeypatch):
    """Como `cuaderno`, pero cotiza y guarda como la base de verdad: con nombres, notas y los renglones del pedido."""
    nombres = {o["id"]: o["nombre"] for pq in CATALOGO["paquetes"] for t in pq["tiempos"] for o in t["opciones"]}
    nombres.update({p["id"]: p["nombre"] for p in CATALOGO["platillos"]})

    def cotizar(rid, items, paquetes):
        lineas = [{"tipo": "PLATILLO", "platillo_id": i["platillo_id"], "nombre": nombres[i["platillo_id"]], "subtotal": 0,
                   "cantidad": i["cantidad"], "notas": i.get("notas"), "modificadores": []} for i in items]
        lineas += [{"tipo": "PAQUETE", "paquete_id": p["paquete_id"], "nombre": "Comida corrida", "subtotal": 0,
                    "cantidad": p["cantidad"], "notas": p.get("notas"),
                    "selecciones": [{"tiempo_id": s["tiempo_id"], "platillo_id": s["platillo_id"], "nombre": nombres[s["platillo_id"]]}
                                    for s in p["selecciones"]]} for p in paquetes]
        cuaderno["ultima_cotizacion"] = {"total": 170, "lineas": lineas}
        return cuaderno["ultima_cotizacion"]

    crear_sin_lineas = pedidos.crear

    def crear(**k):
        creado = crear_sin_lineas(**k)
        cuaderno["guardados"][creado["pedido_id"]]["lineas"] = pedidos.lineas_de_cotizacion(cuaderno["ultima_cotizacion"], CATALOGO)
        return creado

    monkeypatch.setattr(pedidos, "cotizar", cotizar)
    monkeypatch.setattr(pedidos, "crear", crear)
    return cuaderno


def test_dos_iguales_o_una_y_una_es_el_mismo_pedido(cuaderno):
    dos = _corrida_chile()
    dos.cantidad = 2
    cuaderno["leido"] = _leido(paquetes=[dos])
    assert _anotar()["accion"] == "anotado"
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile(), _corrida_chile()])   # La IA ahora lo dice como "1 + 1"
    assert _anotar()["accion"] == "sin_cambios"
    assert len(cuaderno["creados"]) == 1 and cuaderno["cancelados"] == []       # Mismo pedido, mismo número


def test_frijoles_de_costumbre_no_rehacen_el_pedido_y_quitarlos_si_es_un_cambio(con_lineas, monkeypatch):
    cuaderno = con_lineas
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": {"arroz": "Frijoles"}})
    sin_arroz = [("t-guisado", "p-chile"), ("t-sopa", "p-consome")]
    cuaderno["leido"] = _leido(paquetes=[_corrida(sin_arroz)])
    assert _anotar()["accion"] == "anotado"
    assert cuaderno["guardados"]["uuid-1"]["lineas"][0]["texto"] == "Chile relleno con frijoles"
    cuaderno["leido"] = _leido(paquetes=[_corrida(sin_arroz)])
    assert _anotar()["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 1
    # Hoy dice "sin arroz" (ya no van los frijoles de costumbre): cambió lo que lleva, así que el pedido se corrige
    cuaderno["leido"] = _leido(paquetes=[_corrida(sin_arroz, omitidos=["ARROZ"])])
    assert _anotar()["accion"] == "corregido" and cuaderno["cancelados"] == ["uuid-1"]


def test_cambio_despues_de_pedir_a_cocina_dice_que_cambio(con_lineas):
    cuaderno = con_lineas
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    cuaderno["preparando"].add("uuid-1")   # La dueña ya tocó "Ya lo pedí"
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    r = _anotar()
    assert r["accion"] == "no_se_cambia" and "quita 1 Pechuga asada / agrega 1 Chile relleno con arroz" in r["motivo"]
    aviso = "cambió después de pedirlo a cocina: quita 1 Pechuga asada / agrega 1 Chile relleno con arroz"
    assert cuaderno["guardados"]["uuid-1"]["notas"] == f"⚠ Revisar: {aviso}"
    assert aviso.startswith(bot.CAMBIO_TARDE) and ";" not in aviso
    antes = len(cuaderno["actualizados"])
    assert _anotar()["accion"] == "no_se_cambia" and len(cuaderno["actualizados"]) == antes   # La misma lectura no lo repite
    # Vuelve a cambiar de opinión: el aviso se REEMPLAZA (no se van juntando avisos viejos)
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-gorditas"), ("t-sopa", "p-consome"), ("t-arroz", "p-espagueti")])])
    _anotar()
    notas = cuaderno["guardados"]["uuid-1"]["notas"]
    assert notas == "⚠ Revisar: cambió después de pedirlo a cocina: quita 1 Pechuga asada / agrega 1 Gorditas con espagueti"
    assert len(cuaderno["creados"]) == 1 and cuaderno["cancelados"] == []   # El pedido nunca se tocó


def test_el_aviso_de_cambio_va_dentro_de_revisar_y_respeta_lo_demas():
    notas = "⚠ Revisar: no dijo sopa (Consomé o Sopa de estrellita)\n📋 Como siempre: hora 14:00"
    con_aviso = bot.notas_con_aviso(notas, f"{bot.CAMBIO_TARDE}: quita 1 A / agrega 1 B", reemplaza=bot.AVISOS_DE_CAMBIO)
    assert con_aviso == ("⚠ Revisar: no dijo sopa (Consomé o Sopa de estrellita); cambió después de pedirlo a cocina: "
                         "quita 1 A / agrega 1 B\n📋 Como siempre: hora 14:00")
    otra_vez = bot.notas_con_aviso(con_aviso, f"{bot.CAMBIO_TARDE}: quita 1 A / agrega 2 C", reemplaza=bot.AVISOS_DE_CAMBIO)
    assert otra_vez == ("⚠ Revisar: no dijo sopa (Consomé o Sopa de estrellita); cambió después de pedirlo a cocina: "
                        "quita 1 A / agrega 2 C\n📋 Como siempre: hora 14:00")
    # El aviso con la redacción de antes ("cocina ya lo había terminado") también se reemplaza
    viejo = "⚠ Revisar: pidió un cambio cuando cocina ya lo había terminado: revisa su chat"
    assert bot.notas_con_aviso(viejo, f"{bot.CAMBIO_TARDE}: quita 1 A", reemplaza=bot.AVISOS_DE_CAMBIO) == \
        "⚠ Revisar: cambió después de pedirlo a cocina: quita 1 A"
    assert "terminado" not in bot.CAMBIO_TARDE + bot.CANCELACION_TARDE and "pedido a cocina" in bot.CANCELACION_TARDE


def test_si_se_pide_a_cocina_mientras_se_reemplaza_el_nuevo_se_cancela(con_lineas, monkeypatch):
    """Carrera: el bot ya creó el pedido corregido y, antes de cancelar el anterior, la dueña tocó "Ya lo pedí"."""
    cuaderno = con_lineas
    cuaderno["leido"] = _leido(platillos=[_pechuga()])
    _anotar()
    crear = pedidos.crear

    def crear_y_mientras_se_pide_a_cocina(**k):
        creado = crear(**k)
        cuaderno["preparando"].add("uuid-1")
        return creado

    monkeypatch.setattr(pedidos, "crear", crear_y_mientras_se_pide_a_cocina)
    cuaderno["leido"] = _leido(paquetes=[_corrida_chile()])
    r = _anotar()
    assert r["accion"] == "no_se_cambia" and r["folio"] == 1
    assert cuaderno["cancelados"] == ["uuid-2"]                    # Se cancela el NUEVO; el que ya se pidió se queda
    assert cuaderno["borrador"]["pedido_id"] == "uuid-1"           # La plática sigue con su pedido de siempre
    assert cuaderno["guardados"]["uuid-1"]["notas"] == \
        "⚠ Revisar: cambió después de pedirlo a cocina: quita 1 Pechuga asada / agrega 1 Chile relleno con arroz"


# --- Mensajes corregidos ("Editar" en WhatsApp): no se pierden ---

from datetime import datetime, timezone  # noqa: E402

from app.api.v1 import webhooks  # noqa: E402

# Así llegó el 20/11 el pedido de Pablo: el cliente mandó el mensaje, le corrigió el nombre a los 14 s y de ese mensaje
# solo llegó la corrección (un protocolMessage con editedMessage). El sistema lo ignoraba y el pedido no se anotó.
_EDICION = {
    "key": {"id": "EDICION-1", "fromMe": False, "remoteJid": "123@lid"},
    "messageType": "protocolMessage", "messageTimestamp": 1795109223,
    "message": {"protocolMessage": {
        "key": {"id": "ORIGINAL-1", "fromMe": False, "remoteJid": "123@lid"}, "type": 14,
        "timestampMs": {"low": -100695238, "high": 417, "unsigned": False},
        "editedMessage": {"conversation": "Buen día \nCochinita pibil\nArroz\nEspagueti \nPablo"}}},
}


def test_un_mensaje_corregido_se_lee_como_mensaje():
    texto, tipo = webhooks._texto_y_tipo(_EDICION)
    assert tipo == "text" and texto.endswith("Pablo")
    assert tipo not in webhooks.TIPOS_IGNORADOS
    assert webhooks._id_corregido(_EDICION) == "ORIGINAL-1"
    # También con texto largo (extendedTextMessage) y en la otra forma en que lo mandan algunas versiones
    largo = {"message": {"protocolMessage": {"key": {"id": "O2"}, "editedMessage": {"extendedTextMessage": {"text": "2 de costilla"}}}}}
    assert webhooks._texto_y_tipo(largo) == ("2 de costilla", "text")
    anidado = {"message": {"editedMessage": {"message": {"protocolMessage": {"key": {"id": "O3"}, "editedMessage": {"conversation": "sin arroz"}}}}}}
    assert webhooks._texto_y_tipo(anidado) == ("sin arroz", "text") and webhooks._id_corregido(anidado) == "O3"


def test_un_mensaje_borrado_o_normal_no_es_una_correccion():
    borrado = {"messageType": "protocolMessage", "message": {"protocolMessage": {"key": {"id": "X"}, "type": 0}}}
    assert webhooks._texto_y_tipo(borrado) == (None, "protocolMessage")
    assert webhooks._id_corregido(borrado) is None
    normal = {"messageType": "conversation", "message": {"conversation": "una comida"}}
    assert webhooks._texto_y_tipo(normal) == ("una comida", "text") and webhooks._id_corregido(normal) is None


def test_la_hora_de_la_correccion_viene_en_dos_mitades():
    segundos = webhooks._segundos_de({"low": -100695238, "high": 417, "unsigned": False})
    assert datetime.fromtimestamp(segundos, timezone.utc).strftime("%Y-%m-%d %H:%M") == "2026-11-20 17:27"
    assert webhooks._segundos_de(1795109223000) == 1795109223
    assert webhooks._segundos_de(None) is None and webhooks._segundos_de({}) is None


def test_la_correccion_reemplaza_al_original_si_llego_y_si_no_entra_como_mensaje():
    carlos = {"rol": "cliente", "texto": "Cochinita\nCarlos Prado", "ts": "2026-11-20T17:26:49+00:00", "id": "A"}
    de_pablo = {"rol": "cliente", "texto": "Cochinita\nPablo", "ts": "2026-11-20T17:27:03+00:00", "id": "EDICION-1", "reemplaza": "ORIGINAL-1"}
    # El original no llegó (lo normal): quedan los dos pedidos
    juntas = conversaciones._juntar([carlos], [de_pablo])
    assert [h["texto"] for h in juntas] == ["Cochinita\nCarlos Prado", "Cochinita\nPablo"]
    assert all("reemplaza" not in h for h in juntas)
    assert conversaciones._juntar(juntas, [de_pablo]) == juntas  # Se relee el día: no se repite
    # El original sí llegó: queda UN mensaje, con lo corregido, aunque lleguen juntos en el mismo historial
    original = {"rol": "cliente", "texto": "Cochinita\nPavlo", "ts": "2026-11-20T17:26:59+00:00", "id": "ORIGINAL-1"}
    for base, nuevas in (([carlos, original], [de_pablo]), ([carlos], [de_pablo, original])):
        juntas = conversaciones._juntar(base, nuevas)
        assert [(h["id"], h["texto"]) for h in juntas] == [("A", "Cochinita\nCarlos Prado"), ("ORIGINAL-1", "Cochinita\nPablo")]
        assert conversaciones._juntar(juntas, nuevas) == juntas


def test_el_sistema_pide_a_evolution_el_aviso_de_mensajes_corregidos():
    from app.services import whatsapp_evolution
    assert "MESSAGES_EDITED" in whatsapp_evolution._config_webhook()["events"]


# --- 24/11: respuestas a otro mensaje, notas de cada comida que se corrigen, agua sin aviso ---

def test_la_cita_de_un_mensaje_que_responde_a_otro_se_lee():
    from app.api.v1 import webhooks

    # Evolution la guarda arriba del registro (así llegó "Este con lentejas y arroz" el 24/11)
    arriba = {"key": {"id": "B"}, "message": {"conversation": "Este con lentejas y arroz"},
              "contextInfo": {"stanzaId": "A", "quotedMessage": {"conversation": "Y un pollo oriental"}}}
    assert webhooks._cita(arriba) == {"id": "A", "texto": "Y un pollo oriental"}
    # ...o dentro del tipo de mensaje
    dentro = {"key": {"id": "C"}, "message": {"extendedTextMessage": {"text": "Consome y spaguetti", "contextInfo": {
        "stanzaId": "Z", "quotedMessage": {"extendedTextMessage": {"text": "Unas enmoladas"}}}}}}
    assert webhooks._cita(dentro) == {"id": "Z", "texto": "Unas enmoladas"}
    # Una foto citada no trae texto; un mensaje normal no cita nada (aunque traiga datos de contexto vacíos)
    foto = {"message": {"conversation": "De esto"}, "contextInfo": {"stanzaId": "F", "quotedMessage": {"imageMessage": {}}}}
    assert webhooks._cita(foto) == {"id": "F", "texto": "[foto, archivo o sticker]"}
    assert webhooks._cita({"message": {"conversation": "Hola"}, "contextInfo": {"mentionedJid": [], "expiration": 0}}) is None
    assert webhooks._cita({"message": {"conversation": "Hola"}}) is None


def test_al_releer_el_dia_se_le_agrega_la_cita_a_un_mensaje_ya_guardado():
    base = [{"rol": "cliente", "texto": "Unas enmoladas", "ts": "2026-11-24T20:26:00+00:00", "id": "A"},
            {"rol": "cliente", "texto": "Consome y spaguetti", "ts": "2026-11-24T20:27:00+00:00", "id": "B"}]
    releido = [{**base[1], "cita": {"id": "A", "texto": "Unas enmoladas"}}]
    juntas = conversaciones._juntar(base, releido)
    assert len(juntas) == 2 and juntas[1]["cita"] == {"id": "A", "texto": "Unas enmoladas"} and "cita" not in juntas[0]


def test_la_ia_ve_a_que_mensaje_responde_cada_uno(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    visto = {}

    def generar(contenido, instrucciones, esquema, temperatura, modelos=None, **k):
        visto["texto"] = contenido[0].parts[1].text
        return ai_service.PedidoLeido(hay_pedido=False, cancelado=False, pedido_adicional=False, pedido=None,
                                      faltantes=[], de_costumbre=[], pedido_a_las=None)

    monkeypatch.setattr(ai_service, "_generar", generar)
    ahora = datetime(2026, 11, 24, 14, 30, tzinfo=ZoneInfo(CDMX))
    ai_service.extraer_pedido("Fonda", ahora, {"platillos": [], "paquetes": [], "sedes": []}, {}, [
        {"rol": "cliente", "texto": "Unas enmoladas", "ts": "2026-11-24T20:26:00+00:00", "id": "A"},
        {"rol": "cliente", "texto": "Y un pollo oriental", "ts": "2026-11-24T20:27:00+00:00", "id": "B"},
        {"rol": "cliente", "texto": "Este con lentejas y arroz", "ts": "2026-11-24T20:27:20+00:00", "id": "C", "cita": {"id": "B"}},
        # El citado no está en la plática de hoy: se usa el texto que venía en la cita
        {"rol": "cliente", "texto": "Consome y spaguetti", "ts": "2026-11-24T20:27:40+00:00", "id": "D",
         "cita": {"id": "no-esta", "texto": "Unas enmoladas"}},
    ], None, [])
    assert "14:27 Cliente (respondiendo a «Y un pollo oriental»): Este con lentejas y arroz" in visto["texto"]
    assert "14:27 Cliente (respondiendo a «Unas enmoladas»): Consome y spaguetti" in visto["texto"]
    assert "14:26 Cliente: Unas enmoladas" in visto["texto"]   # Los demás, igual que antes


@pytest.fixture
def con_filas(con_lineas, monkeypatch):
    """Como `con_lineas`, pero cada renglón guardado tiene su fila en la base y se ve qué notas se corrigen."""
    cuaderno = con_lineas
    cuaderno["notas_corregidas"] = []
    crear_sin_filas = pedidos.crear

    def crear(**k):
        creado = crear_sin_filas(**k)
        for n, linea in enumerate(cuaderno["guardados"][creado["pedido_id"]]["lineas"]):
            linea["fila"] = f"{creado['pedido_id']}-fila-{n}"
        return creado

    def corregir(cambios):
        cuaderno["notas_corregidas"] += cambios
        for pedido in cuaderno["guardados"].values():
            for linea in pedido.get("lineas") or []:
                for c in cambios:
                    if c["fila"] == linea.get("fila"):
                        linea["notas"] = c["notas"]

    monkeypatch.setattr(pedidos, "crear", crear)
    monkeypatch.setattr(pedidos, "corregir_notas", corregir)
    return cuaderno


def test_lo_que_lleva_un_platillo_se_corrige_sin_rehacer_el_pedido(con_filas):
    # 24/11, Paola Prado: el pedido ya estaba anotado cuando dijo "consomé y espagueti… ay, lentejas". La comida es la
    # misma (pechuga), así que antes no se tocaba nada y la pechuga se fue sola
    cuaderno = con_filas
    cuaderno["leido"] = _leido(platillos=[_pechuga("Lleva: consomé, espagueti y agua")])
    assert _anotar()["accion"] == "anotado"
    cuaderno["preparando"].add("uuid-1")   # Aunque ya se haya pedido a cocina: la nota no cambia lo que se cocina
    cuaderno["leido"] = _leido(platillos=[_pechuga("Lleva: lentejas, espagueti y agua")])
    r = _anotar()
    assert r["accion"] == "actualizado" and len(cuaderno["creados"]) == 1 and cuaderno["cancelados"] == []
    assert cuaderno["notas_corregidas"] == [{"tipo": "PLATILLO", "fila": "uuid-1-fila-0", "notas": "Lleva: lentejas, espagueti y agua"}]
    assert _anotar()["accion"] == "sin_cambios" and len(cuaderno["notas_corregidas"]) == 1   # La misma lectura no repite


def test_una_lectura_mas_pobre_no_borra_lo_que_ya_se_sabia(con_filas):
    cuaderno = con_filas
    cuaderno["leido"] = _leido(platillos=[_pechuga("Para Jorge. Lleva: consomé, arroz y agua")])
    _anotar()
    cuaderno["leido"] = _leido(platillos=[_pechuga("Sin cebolla")])   # Ya no dice para quién ni qué lleva
    _anotar()
    assert cuaderno["notas_corregidas"] == [] and len(cuaderno["creados"]) == 1


def test_dos_comidas_iguales_de_dos_personas_se_separan(con_filas):
    # 24/11, FBR: "2 menú… papas con longaniza, lentejas y arroz… Para Jorge y FBR… Separado" quedó como "2 ×" a un nombre
    cuaderno = con_filas
    dos = _corrida_chile()
    dos.cantidad = 2
    cuaderno["leido"] = _leido(paquetes=[dos])
    assert _anotar()["accion"] == "anotado"
    jorge, fbr = _corrida_chile(), _corrida_chile()
    jorge.notas, fbr.notas = "Para Jorge.", "Para FBR."
    cuaderno["leido"] = _leido(paquetes=[jorge, fbr])
    r = _anotar()
    # Todavía no se pide a cocina: se rehace con un renglón por persona
    assert r["accion"] == "corregido" and cuaderno["cancelados"] == ["uuid-1"]
    assert [p["notas"] for p in cuaderno["creados"][1]["paquetes"]] == ["Para Jorge.", "Para FBR."]
    assert _anotar()["accion"] == "sin_cambios" and len(cuaderno["creados"]) == 2


def test_dos_juntas_que_ya_se_pidieron_dejan_el_aviso_de_que_van_separadas(con_filas):
    cuaderno = con_filas
    dos = _corrida_chile()
    dos.cantidad = 2
    cuaderno["leido"] = _leido(paquetes=[dos])
    _anotar()
    cuaderno["preparando"].add("uuid-1")
    jorge, fbr = _corrida_chile(), _corrida_chile()
    jorge.notas, fbr.notas = "Para Jorge.", "Para FBR."
    cuaderno["leido"] = _leido(paquetes=[jorge, fbr])
    r = _anotar()
    assert r["accion"] == "actualizado" and len(cuaderno["creados"]) == 1 and cuaderno["cancelados"] == []
    assert cuaderno["guardados"]["uuid-1"]["notas"] == "⚠ Revisar: va separado: 1 Para Jorge. · 1 Para FBR."
    assert _anotar()["accion"] == "sin_cambios"   # El aviso no se va juntando


def test_notas_por_corregir_empareja_los_renglones_que_no_cambiaron():
    clave_a, clave_b = ("PLATILLO", "p1", (), ""), ("PLATILLO", "p2", (), "")
    guardadas = [
        {"tipo": "PLATILLO", "fila": "f1", "clave": clave_a, "cantidad": 1, "notas": "Para Ana. Lleva: consomé y arroz"},
        {"tipo": "PLATILLO", "fila": "f2", "clave": clave_a, "cantidad": 1, "notas": None},
        {"tipo": "PLATILLO", "fila": "f3", "clave": clave_b, "cantidad": 1, "notas": "Lleva: sopa y arroz"},
    ]
    nuevas = [
        {"tipo": "PLATILLO", "fila": None, "clave": clave_a, "cantidad": 1, "notas": "Para Beto. Lleva: lentejas y espagueti"},
        {"tipo": "PLATILLO", "fila": None, "clave": clave_a, "cantidad": 1, "notas": "para ana, lleva consome y arroz"},
        {"tipo": "PLATILLO", "fila": None, "clave": clave_b, "cantidad": 1, "notas": "Lleva: sopa y arroz"},
    ]
    cambios, separado = pedidos.notas_por_corregir(guardadas, nuevas)
    # Solo el renglón que no tenía nota recibe la de Beto; el de Ana (misma nota, otra redacción) y el otro platillo no
    assert cambios == [{"tipo": "PLATILLO", "fila": "f2", "notas": "Para Beto. Lleva: lentejas y espagueti"}] and separado is None
    assert pedidos.notas_por_corregir(None, nuevas) == ([], None)


def test_el_agua_va_de_cajon_y_no_se_avisa():
    catalogo = {"platillos": [], "paquetes": [{"id": "pq", "tiempos": [
        {"id": "t-guisado", "nombre": "Guisado", "categoria": "GUISADO", "obligatorio": True,
         "opciones": [{"id": "p-chile", "nombre": "Chile relleno"}, {"id": "p-mole", "nombre": "Mole"}]},
        {"id": "t-agua", "nombre": "Agua", "categoria": "BEBIDA_DIA", "obligatorio": True,
         "opciones": [{"id": "p-guayaba", "nombre": "Agua de guayaba"}, {"id": "p-limon", "nombre": "Agua limon"}]},
    ]}]}
    pedido = ai_service.PedidoIA(
        platillos=[], paquetes=[ai_service.PaqueteIA(paquete_id="pq", cantidad=1, notas=None, omitidos=[],
                                                     selecciones=[ai_service.SeleccionIA(tiempo_id="t-guisado", platillo_id="p-chile")])],
        sede_id=None, lugar_entrega=None, hora_entrega=None, metodo_pago=None, nombre_cliente=None)
    _, paquetes, avisos, _ = bot._armar_para_cuaderno(pedido, catalogo, PerfilCliente())
    # Con dos aguas la base exige elegir una: se pone la del día, sin aviso
    assert {s["platillo_id"] for s in paquetes[0]["selecciones"]} == {"p-chile", "p-guayaba"} and avisos == []
    # Lo que la IA diga de que "no eligió agua" tampoco se apunta; lo que SÍ pidió y no hay, sí
    notas = bot._notas_de_revision([], ["no eligió el agua del día", "no dijo sabor de agua", "no dijo qué agua para las enmoladas o comida",
                                        "no dijo sopa ni agua", "pidió agua de horchata y no está en el menú de hoy"])
    assert notas == "⚠ Revisar: no dijo sopa ni agua; pidió agua de horchata y no está en el menú de hoy"
    assert bot.dudas_de_comida(["no eligió el agua del día"]) == []


def test_platillo_de_la_carta_sin_decir_que_lleva_deja_aviso(cuaderno):
    # 24/11, Jimena: "Tacos dorados de pollo" con la nota "Con cubiertos." y nada de su consomé ni su arroz
    cuaderno["leido"] = _leido(platillos=[_pechuga("Con cubiertos.")])
    _anotar()
    assert cuaderno["creados"][0]["notas"] == "⚠ Revisar: no quedó anotado qué sopa y qué arroz o espagueti lleva Pechuga asada"
    for nota in ("Lleva: consomé, arroz y agua", "Solo el platillo: sin sopa, sin arroz y sin agua", "Sin sopa. Lleva: arroz y agua",
                 "Lleva: estrellita y agua"):
        assert bot.carta_sin_acompanar(_leido(platillos=[_pechuga(nota)]).pedido, CATALOGO) == [], nota
    # Los extras de la carta no llevan sopa ni arroz: no avisan
    extra = ai_service.PlatilloIA(platillo_id="p-sopa-extra", cantidad=1, notas=None, modificadores=[])
    assert bot.carta_sin_acompanar(_leido(platillos=[extra]).pedido, CATALOGO) == []


def test_frijoles_y_espagueti_sin_nombrar_sopa_no_lleva_la_sopa_de_costumbre(cuaderno, monkeypatch):
    # 25/11, Brenda: "pechuga en crema… frijoles y spaguetti, sin agua". Casi siempre pide consomé, pero hoy no lo
    # nombró: los frijoles van en vez de la sopa. Salió con consomé de costumbre y el panel perdía el espagueti
    monkeypatch.setattr(bot, "_info_cliente", lambda *a: {"costumbre": {"sopa": "Consomé", "arroz": "Arroz"}})
    cuaderno["historial"] = [{"rol": "cliente", "texto": "pechuga de crema en poblano, frijoles y spaguetti sin agua", "ts": "x"}]
    corrida = _corrida([("t-guisado", "p-chile"), ("t-arroz", "p-espagueti")])
    corrida.notas = "2 botecitos de crema. Con frijoles."
    cuaderno["leido"] = _leido(paquetes=[corrida])
    _anotar()
    paquete = cuaderno["creados"][0]["paquetes"][0]
    assert {s["tiempo_id"] for s in paquete["selecciones"]} == {"t-guisado", "t-arroz", "t-agua"}   # Sin sopa
    assert paquete["notas"] == "2 botecitos de crema. Lleva también: frijoles (en vez de sopa)"
    assert "consom" not in (cuaderno["creados"][0]["notas"] or "").lower() and "no dijo sopa" not in (cuaderno["creados"][0]["notas"] or "")


def test_frijoles_con_sopa_dicha_o_como_extra_no_quitan_la_sopa(cuaderno):
    # Si hoy sí dijo su sopa, o los frijoles son un extra, la sopa se queda
    cuaderno["historial"] = [{"rol": "cliente", "texto": "chile relleno con consomé, arroz y frijoles", "ts": "x"}]
    corrida = _corrida([("t-guisado", "p-chile"), ("t-sopa", "p-consome"), ("t-arroz", "p-arroz")])
    corrida.notas = "Con frijoles."
    cuaderno["leido"] = _leido(paquetes=[corrida])
    _anotar()
    paquete = cuaderno["creados"][0]["paquetes"][0]
    assert "t-sopa" in {s["tiempo_id"] for s in paquete["selecciones"]} and paquete["notas"] == "Con frijoles."
