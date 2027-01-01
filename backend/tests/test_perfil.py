"""Perfil del cliente: preferencias claras, historial de hoy y cómo se completa el pedido."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services import ai_service, bot, conversaciones, pedidos, perfil_cliente
from app.services.conversaciones import Conversacion
from app.services.perfil_cliente import PerfilCliente, Preferencia

CDMX = "America/Mexico_City"

# Menú de hoy con dos sopas, dos arroces y dos guisados (hay que elegir)
CATALOGO = {
    "platillos": [{"id": "p-refresco", "nombre": "Refresco 600 ml", "precio": 25, "categoria": "CARTA"}],
    "paquetes": [{
        "id": "pq-corrida", "nombre": "Comida corrida", "precio": 85,
        "tiempos": [
            {"id": "t-sopa", "nombre": "Sopa", "categoria": "SOPA", "obligatorio": True,
             "opciones": [{"id": "p-fideo", "nombre": "Sopa de fideo"}, {"id": "p-consome", "nombre": "Consomé"}]},
            {"id": "t-arroz", "nombre": "Arroz", "categoria": "ARROZ", "obligatorio": False,
             "opciones": [{"id": "p-arroz", "nombre": "Arroz rojo"}, {"id": "p-espagueti", "nombre": "Espagueti"}]},
            {"id": "t-guisado", "nombre": "Guisado", "categoria": "GUISADO", "obligatorio": True,
             "opciones": [{"id": "p-mole", "nombre": "Mole con pollo"}, {"id": "p-bistec", "nombre": "Bistec a la mexicana"}]},
        ],
    }],
    "sedes": [{"id": "s-biblioteca", "nombre": "Biblioteca Central"}, {"id": "s-oficinas", "nombre": "Oficinas centro"}],
}


def pedido_viejo(sopa="Consomé", arroz="Espagueti", guisado="Mole con pollo", sede=("s-biblioteca", "Biblioteca Central"),
                 hora="2026-11-10T14:00:00-06:00", extras=("Refresco 600 ml",), corridas=1):
    items = [
        {"pedido_paquete_id": "pp1", "platillos": {"nombre": sopa, "categoria": "SOPA"}},
        {"pedido_paquete_id": "pp1", "platillos": {"nombre": arroz, "categoria": "ARROZ"}},
        {"pedido_paquete_id": "pp1", "platillos": {"nombre": guisado, "categoria": "GUISADO"}},
    ] + [{"pedido_paquete_id": None, "platillos": {"nombre": e, "categoria": "CARTA"}} for e in extras]
    return {"sede_id": sede[0], "sedes_entrega": {"nombre": sede[1]}, "hora_entrega_programada": hora,
            "pedido_paquetes": [{"cantidad": corridas}], "items_pedido": items}


def perfil_frecuente() -> PerfilCliente:
    # 5 pedidos: consomé 4 de 5, espagueti 5 de 5, siempre al Biblioteca, siempre mole (el mole NO debe importar)
    return perfil_cliente.construir(
        [pedido_viejo(), pedido_viejo(), pedido_viejo(sopa="Sopa de fideo"), pedido_viejo(), pedido_viejo()], CDMX
    )


def corrida(selecciones=(), omitidos=(), cantidad=1):
    return ai_service.PaqueteIA(
        paquete_id="pq-corrida", cantidad=cantidad, notas=None,
        selecciones=[ai_service.SeleccionIA(tiempo_id=t, platillo_id=p) for t, p in selecciones],
        omitidos=list(omitidos),
    )


def propuesta(paquetes, sede_id=None, lugar=None):
    pedido = ai_service.PedidoIA(platillos=[], paquetes=paquetes, sede_id=sede_id, lugar_entrega=lugar,
                                 hora_entrega=None, metodo_pago=None, nombre_cliente=None)
    return ai_service.RespuestaIA(accion="PROPONER_PEDIDO", mensaje="Va 👍", transcripcion_audio=None, pedido=pedido)


@pytest.fixture
def cotizar(monkeypatch):
    llamadas = []

    def falso(restaurante_id, items, paquetes):
        llamadas.append(paquetes)
        return {"total": 85, "lineas": [{"tipo": "PAQUETE", "nombre": "Comida corrida", "cantidad": 1, "subtotal": 85, "selecciones": []}]}

    monkeypatch.setattr(pedidos, "cotizar", falso)
    # El pedido se anota de una vez (sin pedir confirmación)
    monkeypatch.setattr(pedidos, "crear", lambda **k: {"pedido_id": "uuid-1", "folio": 1, "total": 85})
    # Ningún caso de estos debe dar de alta lugares nuevos
    monkeypatch.setattr(pedidos.supabase, "table", lambda *a: pytest.fail("no debe tocar la base"))
    return llamadas


def _proponer(ia, perfil):
    conv = Conversacion("r1", "5215511111111")
    texto = bot._ejecutar(ia, conv, "r1", CDMX, CATALOGO, "5215511111111", "Ana", perfil)
    return texto, conv


# --- Cálculo del perfil ---

def test_preferencia_clara_necesita_4_de_5():
    P = perfil_cliente.preferencia
    assert P([("Consomé", None)] * 4 + [("Sopa de fideo", None)]).texto() == "Consomé (4 de 5)"
    assert P([("Consomé", None)] * 3 + [("Sopa de fideo", None)] * 2) is None          # 3 de 5: no es clara
    assert P([("Consomé", None)] * 2) is None                                           # Muy pocos pedidos
    assert P([("consome", None), ("Consomé ", None), ("CONSOMÉ", None)]).veces == 3     # Mismo platillo escrito distinto
    # Solo cuentan los 5 más recientes
    assert P([("Sopa de fideo", None)] * 5 + [("Consomé", None)] * 10).valor == "Sopa de fideo"


def test_perfil_frecuente_sin_guisado():
    perfil = perfil_frecuente()
    assert perfil.pedidos == 5
    assert perfil.sopa.valor == "Consomé" and (perfil.sopa.veces, perfil.sopa.de) == (4, 5)
    assert perfil.arroz.valor == "Espagueti"
    assert perfil.lugar.id == "s-biblioteca"
    assert perfil.hora_frecuente == "14:00"
    assert perfil.extras_frecuentes == ["Refresco 600 ml"]
    para_ia = perfil.para_ia()
    assert "mole" not in str(para_ia).lower() and "guisado" not in str(para_ia).lower()


def test_cliente_nuevo_no_tiene_preferencias():
    perfil = perfil_cliente.construir([], CDMX)
    assert perfil.es_nuevo and perfil.sopa is None and perfil.lugar is None
    assert perfil.para_ia()["pedidos_anteriores"] == 0


# --- Los tres casos pedidos ---

def test_cliente_frecuente_que_omite_consome(cotizar):
    """Solo dice el guisado: sopa, arroz y lugar salen de su perfil y se le muestran en el resumen."""
    texto, conv = _proponer(propuesta([corrida([("t-guisado", "p-bistec")])]), perfil_frecuente())

    selecciones = {s["tiempo_id"]: s["platillo_id"] for s in cotizar[0][0]["selecciones"]}
    assert selecciones == {"t-guisado": "p-bistec", "t-sopa": "p-consome", "t-arroz": "p-espagueti"}
    assert conv.borrador["sede_id"] == "s-biblioteca"
    assert "✨ Como siempre: entrega en Biblioteca Central, Consomé, Espagueti" in texto
    assert "ya quedó anotado tu pedido *#1*" in texto
    assert "Como siempre" in conv.borrador["resumen"]


def test_cliente_nuevo_que_omite_consome(cotizar):
    """Sin pedidos anteriores no se adivina nada: se pregunta sopa, arroz y lugar."""
    texto, conv = _proponer(propuesta([corrida([("t-guisado", "p-mole")])]), PerfilCliente())

    assert cotizar == []
    assert conv.borrador is None
    assert "¿Qué sopa quieres? Hoy hay: Sopa de fideo, Consomé." in texto
    assert "¿Qué arroz quieres?" in texto
    assert "¿A dónde te lo llevamos?" in texto


def test_cliente_que_pide_lo_de_siempre(cotizar):
    """'Lo de siempre': se completa sopa, arroz y lugar, pero el guisado SIEMPRE se pregunta."""
    texto, conv = _proponer(propuesta([corrida(cantidad=1)]), perfil_frecuente())

    assert cotizar == []
    assert conv.borrador is None
    assert "¿Qué guisado quieres? Hoy hay: Mole con pollo, Bistec a la mexicana." in texto
    assert "sopa" not in texto.lower() and "arroz" not in texto.lower()
    assert "¿A dónde" not in texto


def test_preferencia_no_clara_pregunta(cotizar):
    perfil = PerfilCliente(pedidos=5, sopa=None, arroz=Preferencia("Espagueti", 5, 5), lugar=Preferencia("Biblioteca Central", 5, 5, "s-biblioteca"))
    texto, _ = _proponer(propuesta([corrida([("t-guisado", "p-mole")])]), perfil)
    assert cotizar == [] and "¿Qué sopa quieres?" in texto and "arroz" not in texto.lower()


def test_sin_arroz_no_se_pregunta_ni_se_completa(cotizar):
    texto, _ = _proponer(propuesta([corrida([("t-guisado", "p-mole"), ("t-sopa", "p-fideo")], omitidos=["ARROZ"])], sede_id="s-oficinas"), PerfilCliente())
    selecciones = {s["tiempo_id"] for s in cotizar[0][0]["selecciones"]}
    assert "t-arroz" not in selecciones and "ya quedó anotado" in texto and "Como siempre" not in texto


def test_lo_que_dice_el_cliente_gana_al_perfil(cotizar):
    texto, conv = _proponer(
        propuesta([corrida([("t-guisado", "p-mole"), ("t-sopa", "p-fideo")])], sede_id="s-oficinas"), perfil_frecuente()
    )
    selecciones = {s["tiempo_id"]: s["platillo_id"] for s in cotizar[0][0]["selecciones"]}
    assert selecciones["t-sopa"] == "p-fideo"          # Pidió fideo aunque suele pedir consomé
    assert conv.borrador["sede_id"] == "s-oficinas"
    assert "✨ Como siempre: Espagueti." in texto      # Solo lo que sí se completó


def test_lugar_del_perfil_desactivado_no_se_usa(cotizar):
    catalogo_sin_biblioteca = {**CATALOGO, "sedes": [{"id": "s-oficinas", "nombre": "Oficinas centro"}]}
    conv = Conversacion("r1", "52155")
    texto = bot._ejecutar(propuesta([corrida([("t-guisado", "p-mole")])]), conv, "r1", CDMX, catalogo_sin_biblioteca, "52155", None, perfil_frecuente())
    assert "¿A dónde te lo llevamos?" in texto and cotizar == []


# --- Solo la conversación de hoy ---

def test_a_la_ia_solo_le_llegan_los_mensajes_de_hoy():
    ahora = datetime(2026, 11, 13, 13, 0, tzinfo=ZoneInfo(CDMX))
    historial = [
        {"rol": "cliente", "texto": "ayer", "ts": "2026-11-12T20:00:00+00:00"},     # 12/nov 14:00 CDMX
        {"rol": "cliente", "texto": "sin fecha"},                                   # Mensajes viejos sin marca
        {"rol": "cliente", "texto": "hoy temprano", "ts": "2026-11-13T15:00:00+00:00"},  # 13/nov 9:00 CDMX
        {"rol": "asistente", "texto": "hoy", "ts": "2026-11-13T18:30:00+00:00"},
    ]
    assert [h["texto"] for h in conversaciones.de_hoy(historial, CDMX, ahora)] == ["hoy temprano", "hoy"]
    assert conversaciones.es_de_hoy("2026-11-13T15:00:00+00:00", CDMX, ahora)
    assert not conversaciones.es_de_hoy("2026-11-12T20:00:00+00:00", CDMX, ahora)
    assert not conversaciones.es_de_hoy(None, CDMX, ahora)


def test_los_mensajes_nuevos_llevan_hora():
    conv = Conversacion("r1", "52155")
    conv.agregar("cliente", "hola")
    assert datetime.fromisoformat(conv.historial[0]["ts"]).tzinfo == timezone.utc
