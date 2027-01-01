"""El aviso rápido de que WhatsApp dejó de entregar mensajes (25/11: 27 minutos mudo en servicio sin que nadie lo notara)."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services import salud_whatsapp as salud

CDMX = "America/Mexico_City"
HORARIO = {"dias": [1, 2, 3, 4, 5], "inicio": "09:00", "fin": "17:00"}


def _a(hhmm: str, dia: int = 25) -> datetime:
    """Ese momento del miércoles 25/11/2026 (o del día que se diga), hora de México."""
    h, m = hhmm.split(":")[:2]
    s = int(hhmm.split(":")[2]) if hhmm.count(":") == 2 else 0
    return datetime(2026, 11, dia, int(h), int(m), s, tzinfo=ZoneInfo(CDMX))


def _t(hhmm: str) -> float:
    return _a(hhmm).timestamp()


@pytest.fixture(autouse=True)
def limpio():
    salud._registro.clear()
    yield
    salud._registro.clear()


def _revisar(hhmm: str, estado: str = "open", ultimo_guardado=None, dia: int = 25) -> dict:
    return salud.revisar(HORARIO, CDMX, estado, salud.registro_de("i"), ultimo_guardado, _a(hhmm, dia))


def test_el_caso_del_25_de_noviembre_avisa_en_minutos():
    salud.llego_mensaje("i", _t("15:45:38"))          # El último mensaje que entró
    salud.anotar_conexion("i", "close", _t("15:45:39"))
    salud.anotar_conexion("i", "open", _t("15:45:42"))  # Se reconectó sola… y quedó muda
    al_momento = _revisar("15:46")
    assert al_momento["nivel"] == "aviso" and "se reconectó solo a las 15:45" in al_momento["titulo"]
    # Se cae y se reconecta otra vez sin que llegue nada: la cuenta NO empieza de nuevo
    salud.anotar_conexion("i", "close", _t("15:53:18"))
    salud.anotar_conexion("i", "open", _t("15:53:20"))
    alerta = _revisar("15:54")
    assert alerta["nivel"] == "alerta" and "15:45" in alerta["detalle"] and "Desconecta y vuelve a conectar" in alerta["que_hacer"]
    # En cuanto llega un mensaje, la conexión está sana
    salud.llego_mensaje("i", _t("15:55"))
    assert _revisar("15:56")["nivel"] == "bien"


def test_en_hora_fuerte_la_alerta_tras_reconectarse_sale_a_los_3_minutos():
    salud.llego_mensaje("i", _t("13:00"))
    salud.anotar_conexion("i", "connecting", _t("13:01"))
    salud.anotar_conexion("i", "open", _t("13:01:05"))
    assert _revisar("13:03")["nivel"] == "aviso"
    assert _revisar("13:04:10")["nivel"] == "alerta"


def test_si_la_duena_vincula_a_mano_no_es_una_falla():
    salud.llego_mensaje("i", _t("12:00"))
    salud.conexion_pedida("i")   # Tocó Desconectar / Conectar en el panel
    salud._registro["i"]["pedida"] = _t("12:01")
    salud.anotar_conexion("i", "close", _t("12:01:05"))
    salud.anotar_conexion("i", "connecting", _t("12:01:30"))
    salud.anotar_conexion("i", "open", _t("12:02"))
    assert _revisar("12:05")["nivel"] == "bien"


def test_desconectado_en_horario_es_alerta_pero_un_corte_de_segundos_no():
    salud.anotar_conexion("i", "close", _t("12:30:00"))
    assert _revisar("12:30:20", estado="close")["nivel"] == "bien"      # Suele regresar sola en un par de segundos
    caido = _revisar("12:31", estado="close")
    assert caido["nivel"] == "alerta" and "DESCONECTADO" in caido["titulo"] and "12:30" in caido["detalle"]
    # Sin saber cuándo se cayó (el backend acaba de reiniciar) se avisa de una vez
    salud._registro.clear()
    assert _revisar("12:31", estado="close")["nivel"] == "alerta"


def test_silencio_en_hora_fuerte_sin_haber_visto_ningun_corte():
    salud.llego_mensaje("i", _t("12:40"))
    assert _revisar("12:49")["nivel"] == "bien"
    callado = _revisar("12:51")
    assert callado["nivel"] == "alerta" and "12:40" in callado["detalle"] and "mensaje de prueba" in callado["que_hacer"]
    # Con el backend recién reiniciado sirve el último mensaje que Evolution tiene guardado
    salud._registro.clear()
    assert _revisar("12:51", ultimo_guardado=_t("12:50"))["nivel"] == "bien"
    assert _revisar("12:51", ultimo_guardado=_t("12:40"))["nivel"] == "alerta"


def test_temprano_y_fuera_de_horario_el_silencio_es_normal():
    salud.llego_mensaje("i", _t("09:05"))
    assert _revisar("10:20")["nivel"] == "bien"            # Antes de las 10:30 es normal una hora sin mensajes
    # A las 11:30 no se reclama lo que no llegó antes: el silencio se cuenta desde que empieza la hora fuerte
    salud.llego_mensaje("i", _t("11:05"))
    assert _revisar("11:31")["nivel"] == "bien"
    assert _revisar("11:41")["nivel"] == "alerta"
    # Fuera del horario (después de las 17:00, o en sábado) nunca avisa
    salud.anotar_conexion("i", "close", _t("16:00"))
    assert _revisar("17:30", estado="close")["nivel"] == "bien"
    assert _revisar("13:00", estado="close", dia=28)["nivel"] == "bien"
