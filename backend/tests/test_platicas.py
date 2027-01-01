"""Lo que se escribió hoy en cada chat (para el buscador de Hoy)."""
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services import platicas

ZONA = "America/Mexico_City"
AHORA = datetime(2026, 11, 18, 12, 0, tzinfo=ZoneInfo(ZONA))


def test_solo_lo_de_hoy_del_cliente_y_de_la_duena():
    historial = [
        {"rol": "cliente", "texto": "Lo de ayer", "ts": "2026-11-17T18:00:00+00:00"},
        {"rol": "cliente", "texto": "Buen día, 2 de milanesa para Kiosko", "ts": "2026-11-18T15:00:00+00:00"},
        {"rol": "asistente", "texto": "(respuesta del bot)", "ts": "2026-11-18T15:00:30+00:00"},
        {"rol": "duena", "texto": "Claro que sí", "ts": "2026-11-18T15:01:00+00:00"},
        {"rol": "cliente", "texto": "   ", "ts": "2026-11-18T15:02:00+00:00"},
    ]
    assert platicas.resumir(historial, ZONA, AHORA) == [
        {"rol": "cliente", "texto": "Buen día, 2 de milanesa para Kiosko", "ts": "2026-11-18T15:00:00+00:00"},
        {"rol": "duena", "texto": "Claro que sí", "ts": "2026-11-18T15:01:00+00:00"},
    ]


def test_recorta_mensajes_largos_y_se_queda_con_los_ultimos():
    historial = [{"rol": "cliente", "texto": f"{n} " + "x" * 500, "ts": "2026-11-18T15:00:00+00:00"} for n in range(50)]
    resumen = platicas.resumir(historial, ZONA, AHORA)
    assert len(resumen) == platicas.MAX_MENSAJES
    assert resumen[-1]["texto"].startswith("49 ")
    assert all(len(m["texto"]) == platicas.MAX_LETRAS for m in resumen)


def test_de_hoy_arma_un_mapa_por_chat(monkeypatch):
    hoy = datetime.now(ZoneInfo(ZONA)).replace(hour=12, minute=0).astimezone(ZoneInfo("UTC")).isoformat()
    filas = [
        {"telefono": "lid:111", "historial": [{"rol": "cliente", "texto": "Una corrida de chicharrón", "ts": hoy}]},
        {"telefono": "5215500000000", "historial": [{"rol": "cliente", "texto": "viejo", "ts": "2026-01-01T15:00:00+00:00"}]},
    ]

    class Consulta:
        def select(self, *a): return self
        def eq(self, *a): return self
        def gte(self, *a): return self
        def execute(self): return type("R", (), {"data": filas})()

    monkeypatch.setattr(platicas, "supabase", type("S", (), {"table": lambda self, nombre: Consulta()})())
    assert platicas.de_hoy("r1", ZONA) == {"lid:111": [{"rol": "cliente", "texto": "Una corrida de chicharrón", "ts": hoy}]}
