"""Cambios del 17/11 (hora pico): agenda de la dueña, mismo lugar por chat, hora del mensaje, extras fuera de cocina,
lectura rápida con revisión cuidadosa y razonamiento de Gemini."""
import json

import pytest

from app.services import agenda, ai_service, bot, humano, pedidos
from app.services.whatsapp_evolution import CuentaWhatsApp

SEDES = [
    {"id": "s-acme", "nombre": "ACME Plaza Azul"},
    {"id": "s-lmn", "nombre": "LMN - Foro Verde - Local 14 (QRS)"},
    {"id": "s-eco", "nombre": "Notaría - Torre Laguna"},
    {"id": "s-puertas", "nombre": "Edificio Puertas Blancas - Edificio Azul Norte"},
    {"id": "s-kiosko", "nombre": "Kiosko - Empresas Delta"},
]


# --- Agenda: cómo guardó la dueña a cada cliente ---

@pytest.fixture
def agenda_limpia(monkeypatch, tmp_path):
    monkeypatch.setattr(agenda.settings, "AGENDA_ARCHIVO", str(tmp_path / "agenda.json"))
    monkeypatch.setattr(agenda, "_datos", None)
    monkeypatch.setattr(agenda, "_refrescado", {})
    contactos = []
    import app.services.whatsapp_evolution as ev
    monkeypatch.setattr(ev, "contactos", lambda instancia, max_segundos=600: list(contactos))
    return contactos


def test_la_agenda_guarda_el_nombre_de_la_duena_y_no_el_de_perfil(agenda_limpia, tmp_path):
    agenda_limpia += [{"telefono": "5215511111111", "nombre": "Kevin ACME"},
                      {"telefono": "5215522222222", "nombre": "Koko"}]
    agenda.aprender_perfil("5215522222222", "Koko")  # Ya escribió hoy con su perfil: Evolution cambió su nombre
    agenda.refrescar("inst", forzar=True)
    assert agenda.nombre_guardado("inst", ["5215511111111"]) == "Kevin ACME"
    assert agenda.nombre_guardado("inst", ["525511111111"]) == "Kevin ACME"  # Sin el 1 de celular es el mismo
    assert agenda.nombre_guardado("inst", ["5215522222222"]) is None
    # Si después Evolution le pone su nombre de perfil a Kevin, la copia se queda con el de la dueña
    agenda.aprender_perfil("5215511111111", "Kev 😎")
    agenda_limpia[0] = {"telefono": "5215511111111", "nombre": "Kev 😎"}
    agenda.refrescar("inst", forzar=True)
    assert agenda.nombre_guardado("inst", ["5215511111111"]) == "Kevin ACME"
    assert json.loads((tmp_path / "agenda.json").read_text(encoding="utf-8"))["nombres"]["5215511111111"] == "Kevin ACME"


def test_un_nombre_de_perfil_guardado_por_error_se_quita(agenda_limpia):
    agenda_limpia.append({"telefono": "5215533333333", "nombre": "Tere 🥰"})
    agenda.refrescar("inst", forzar=True)  # Todavía no se sabía que era su perfil
    agenda.aprender_perfil("5215533333333", "Tere 🥰")
    assert agenda.nombre_guardado("inst", ["5215533333333"]) is None


@pytest.mark.parametrize("contacto, sede, nombre", [
    ("Kevin ACME", "s-acme", "Kevin"),
    ("Lic Talia Acme", "s-acme", "Lic Talia"),
    ("ACME Viridiana Lili", "s-acme", "Viridiana Lili"),
    ("Edith QRS", "s-lmn", "Edith"),
    ("Blanca Campos Notaría", "s-eco", "Blanca Campos"),
    ("Luis Laguna", "s-eco", "Luis"),
    ("Ana Puertas Blancas", "s-puertas", "Ana"),
    ("Jimena 🍒", None, "Jimena"),
    ("~", None, None),
    ("D.", None, None),
])
def test_lugar_y_nombre_dentro_del_contacto(contacto, sede, nombre):
    encontrada = agenda.sede_en_nombre(contacto, SEDES)
    assert (encontrada or {}).get("id") == sede
    assert agenda.nombre_sin_lugar(contacto, SEDES) == nombre


# --- Extras: no van a cocina ni a plancha ---

@pytest.mark.parametrize("nombre, extra", [
    ("Orden de sopa, consomé, arroz o espagueti", True),
    ("Sopa extra", True),
    ("Pieza de aguacate", True),
    ("Orden de papas a la francesa", True),
    ("Pechuga asada", False),
    ("Hígado encebollado con ensalada y papas a la francesa", False),
    ("Tacos dorados de pollo", False),
])
def test_extras_por_nombre(nombre, extra):
    assert pedidos.es_extra(nombre) is extra
    assert pedidos.va_a_cocina("CARTA", nombre) is (not extra)


# --- Hora en que el cliente mandó el pedido ---

def _h(rol, texto, hhmm):
    return {"rol": rol, "texto": texto, "ts": f"2026-11-17T{hhmm}:00-06:00"}


def test_momento_del_pedido():
    platica = [_h("cliente", "Buenos días", "09:58"), _h("cliente", "¿Qué hay hoy?", "10:05"),
               _h("duena", "Gorditas y mole", "10:06"), _h("cliente", "Una de gorditas con arroz", "12:31")]
    zona = "America/Mexico_City"
    assert bot.momento_del_pedido(platica, "12:31", zona) == platica[3]["ts"]   # El que dijo la IA
    assert bot.momento_del_pedido(platica, None, zona) == platica[1]["ts"]      # Sin IA: el primero que no es saludo
    assert bot.momento_del_pedido(platica, "7:00", zona) == platica[1]["ts"]    # Hora que no existe: igual
    segundo = bot.momento_del_pedido(platica + [_h("cliente", "Y otra para Ana", "12:50")], None, zona,
                                     despues_de=pedidos._epoch(platica[3]["ts"]))
    assert segundo.endswith("12:50:00-06:00")
    assert bot.momento_del_pedido([_h("duena", "hola", "10:00")], None, zona) is None


def test_la_ia_ve_la_hora_de_cada_mensaje(monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    vistos = {}

    def generar(contenido, instrucciones, esquema, temperatura, modelos=None, **k):
        vistos["texto"] = contenido[0].parts[1].text
        vistos["modelos"] = modelos
        return ai_service.PedidoLeido(hay_pedido=False, cancelado=False, pedido_adicional=False, pedido=None,
                                      faltantes=[], de_costumbre=[], pedido_a_las=None)

    monkeypatch.setattr(ai_service, "_generar", generar)
    ahora = datetime(2026, 11, 17, 13, 0, tzinfo=ZoneInfo("America/Mexico_City"))
    ai_service.extraer_pedido("Fonda", ahora, {"platillos": [], "paquetes": [], "sedes": []}, {}, [
        {"rol": "cliente", "texto": "Una con arroz", "ts": "2026-11-17T18:31:00+00:00"}], None, [], modelos=["rapido"])
    assert "12:31 Cliente: Una con arroz" in vistos["texto"] and vistos["modelos"] == ["rapido"]


# --- Razonamiento de Gemini ---

def test_razonamiento_bajo_y_respaldo_si_el_modelo_no_lo_acepta(monkeypatch):
    monkeypatch.setattr(ai_service.settings, "GEMINI_RAZONAMIENTO", "minimal")
    monkeypatch.setattr(ai_service, "_nivel_por_modelo", {})
    monkeypatch.setattr(ai_service, "_sin_razonamiento_ajustable", set())
    niveles = []

    class Modelos:
        def generate_content(self, model, contents, config):
            nivel = config.thinking_config.thinking_level.name if config.thinking_config else None
            niveles.append(nivel)
            if nivel == "MINIMAL":
                raise RuntimeError("Thinking level MINIMAL is not supported for this model.")

            class R:
                parsed = ai_service.CostumbreIA(es_cliente=True, lugar=None, lugar_sede_id=None, hora=None, sopa=None,
                                                arroz=None, lo_de_siempre=None, nombre=None, evidencia=[], dias_leidos=0)
                usage_metadata = None
            return R()

    class Cliente:
        models = Modelos()

    monkeypatch.setattr(ai_service, "_cliente", lambda: Cliente())
    ai_service._generar([], "x", esquema=ai_service.CostumbreIA, modelos=["m1"])
    ai_service._generar([], "x", esquema=ai_service.CostumbreIA, modelos=["m1"])
    assert niveles == ["MINIMAL", "LOW", "LOW"]  # Se recuerda que ese modelo usa "low"


# --- Lectura rápida y revisión cuidadosa ---

def test_dudas_de_comida():
    assert bot.dudas_de_comida(["no dijo el lugar", "no dijo sopa o consomé", "revisar nota de voz/foto"]) == []
    assert bot.dudas_de_comida(["Dijo que serían 3 menús pero solo detalló 2"]) == ["Dijo que serían 3 menús pero solo detalló 2"]


def test_el_rapido_anota_lo_sencillo_y_lo_delicado_lo_relee_el_cuidadoso(cuaderno_rapido):
    from tests.test_cuaderno import _anotar, _corrida, _leido
    cuaderno = cuaderno_rapido
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-arroz")])],
                               sede_id="s-acme")
    assert _anotar()["accion"] == "anotado"
    assert cuaderno["modelos_ia"] == [["modelo-rapido"]]  # Pedido sencillo: una sola lectura, la rápida
    # Cambia la comida: antes de cancelar y rehacer el pedido lo confirma el cuidadoso
    cuaderno["modelos_ia"].clear()
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-espagueti")])],
                               sede_id="s-acme")
    assert _anotar()["accion"] == "corregido"
    assert cuaderno["modelos_ia"] == [["modelo-rapido"], None]
    # Con dudas de la comida también
    cuaderno["modelos_ia"].clear()
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-espagueti")])],
                               sede_id="s-acme", faltantes=["no se entiende si son 2 o 3 comidas"])
    _anotar()
    assert cuaderno["modelos_ia"] == [["modelo-rapido"], None]


def test_otro_pedido_del_mismo_chat_va_al_mismo_lugar(cuaderno_rapido):
    from tests.test_cuaderno import _anotar, _corrida, _leido
    cuaderno = cuaderno_rapido
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-arroz")])],
                               sede_id="s-acme")
    _anotar()
    cuaderno["lugar_del_chat"] = "s-acme"
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-espagueti")])],
                               adicional=True, sede_id=None, lugar=None)
    r = _anotar()
    assert r["accion"] == "anotado" and len(cuaderno["creados"]) == 2 and not cuaderno["cancelados"]
    assert cuaderno["creados"][1]["sede_id"] == "s-acme"
    assert "como su otro pedido de hoy" in (cuaderno["creados"][1]["notas"] or "")
    assert cuaderno["igualados"][-1] == "s-acme"


def test_sin_lugar_ni_nombre_se_toman_de_la_agenda(cuaderno_rapido):
    from tests.test_cuaderno import _anotar, _corrida, _leido
    cuaderno = cuaderno_rapido
    cuaderno["previos"]["nombre_en_contactos"] = "Kevin ACME"
    leido = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-arroz")])],
                   sede_id=None, lugar=None)
    leido.pedido.nombre_cliente = None
    cuaderno["leido"] = leido
    _anotar()
    creado = cuaderno["creados"][0]
    assert creado["nombre"] == "Kevin"
    assert creado["sede_id"] == "s-acme" and "por su contacto" in creado["notas"]


def test_el_pedido_queda_con_la_hora_del_mensaje(cuaderno_rapido):
    from tests.test_cuaderno import _anotar, _corrida, _leido
    cuaderno = cuaderno_rapido
    cuaderno["historial"] = [_h("cliente", "Hola", "11:58"), _h("cliente", "Una de chile con arroz a ACME", "12:02")]
    cuaderno["leido"] = _leido(paquetes=[_corrida([("t-guisado", "p-chile"), ("t-sopa", "p-estrellita"), ("t-arroz", "p-arroz")])],
                               sede_id="s-acme")
    _anotar()
    assert cuaderno["recibidos"]["uuid-1"].startswith("2026-11-17T12:02")


@pytest.fixture
def cuaderno_rapido(cuaderno, monkeypatch):
    monkeypatch.setattr(bot.settings, "GEMINI_MODELO_RAPIDO", "modelo-rapido")
    return cuaderno


from tests.test_cuaderno import cuaderno  # noqa: E402,F401 - el mismo escenario de las pruebas del cuaderno


# --- Claude (API de Anthropic) con Gemini de respaldo ---

class _Uso:
    input_tokens, cache_read_input_tokens, cache_creation_input_tokens, output_tokens = 900, 3500, 0, 250


class _Respuesta:
    def __init__(self, modelo, parsed, stop="end_turn"):
        self.model, self.parsed_output, self.stop_reason, self.usage = modelo, parsed, stop, _Uso()


def _ficha_vacia():
    return ai_service.CostumbreIA(es_cliente=True, lugar=None, lugar_sede_id=None, hora=None, sopa=None, arroz=None,
                                  lo_de_siempre=None, nombre=None, evidencia=[], dias_leidos=0)


@pytest.fixture
def claude_falso(monkeypatch):
    monkeypatch.setattr(ai_service.settings, "ANTHROPIC_API_KEY", "llave-de-prueba")
    monkeypatch.setattr(ai_service, "_fallo_hasta", {})
    llamadas = {"normal": [], "beta": [], "respuesta": "ok"}

    class Mensajes:
        def __init__(self, tipo):
            self.tipo = tipo

        def parse(self, **k):
            llamadas[self.tipo].append(k)
            if llamadas["respuesta"] == "rechazo":
                return _Respuesta(k["model"], None, stop="refusal")
            return _Respuesta(k["model"], _ficha_vacia())

    class Beta:
        messages = Mensajes("beta")

    class Cliente:
        messages = Mensajes("normal")
        beta = Beta()

    monkeypatch.setattr(ai_service, "_claude", lambda: Cliente())
    return llamadas


def test_con_llave_solo_claude_y_sin_llave_gemini_de_emergencia(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "GEMINI_MODELO_RAPIDO", "gemini-3.5-flash-lite")
    monkeypatch.setattr(settings, "USAR_GEMINI", False)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    assert settings.lista_modelos_rapidos == ["gemini-3.5-flash-lite"]  # Sin llave de Claude: emergencia
    assert settings.lista_modelos and not any(m.startswith("claude") for m in settings.lista_modelos)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "llave")
    assert settings.lista_modelos_rapidos == ["claude-haiku-5-5"]
    assert settings.lista_modelos == ["claude-sonnet-5-5", "claude-haiku-5-5"]  # Ya no se usa Gemini
    monkeypatch.setattr(settings, "USAR_GEMINI", True)
    assert settings.lista_modelos_rapidos == ["claude-haiku-5-5", "gemini-3.5-flash-lite"]
    assert settings.lista_modelos[:2] == ["claude-sonnet-5-5", "claude-haiku-5-5"] and len(settings.lista_modelos) > 2


def test_claude_lee_con_cache_sin_temperatura_y_con_respaldo_en_sonnet(claude_falso):
    from google.genai import types
    partes = [types.Content(role="user", parts=[types.Part.from_text(text="CATÁLOGO"), types.Part.from_text(text="PLÁTICA")])]
    ai_service._generar(partes, "INSTRUCCIONES", esquema=ai_service.CostumbreIA, modelos=["claude-haiku-5-5"])
    k = claude_falso["normal"][0]
    assert k["model"] == "claude-haiku-5-5" and "temperature" not in k
    assert k["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert k["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}  # El catálogo
    assert "cache_control" not in k["messages"][0]["content"][1]                      # La plática no
    assert k["output_config"] == {"effort": "low"} and k["output_format"] is ai_service.CostumbreIA
    ai_service._generar(partes, "INSTRUCCIONES", esquema=ai_service.CostumbreIA, modelos=["claude-sonnet-5-5"])
    b = claude_falso["beta"][0]
    assert b["fallbacks"] == "default" and b["betas"] == ["server-side-fallback-2026-07-01"]


def test_si_claude_rechaza_o_hay_nota_de_voz_lee_gemini(claude_falso, monkeypatch):
    from google.genai import types
    leidos = []
    monkeypatch.setattr(ai_service, "_generar_gemini", lambda modelo, *a: leidos.append(modelo) or _ficha_vacia())
    claude_falso["respuesta"] = "rechazo"
    texto = [types.Content(role="user", parts=[types.Part.from_text(text="hola")])]
    ai_service._generar(texto, "x", esquema=ai_service.CostumbreIA, modelos=["claude-haiku-5-5", "gemini-3.5-flash-lite"])
    assert leidos == ["gemini-3.5-flash-lite"]
    claude_falso["respuesta"] = "ok"
    ai_service._fallo_hasta.clear()
    audio = [types.Content(role="user", parts=[types.Part.from_bytes(data=b"x", mime_type="audio/ogg")])]
    ai_service._generar(audio, "x", esquema=ai_service.CostumbreIA, modelos=["claude-haiku-5-5", "gemini-3.5-flash-lite"])
    assert leidos == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite"] and len(claude_falso["normal"]) == 1


def test_costo_claude():
    # Haiku: 900 sin caché + 3,500 de caché + 250 de salida
    assert round(ai_service.costo_claude("claude-haiku-5-5", 900, 3500, 0, 250), 6) == round((900 * 0.10 + 3500 * 0.01 + 250 * 0.50) / 1e6, 6)
    assert ai_service.costo_claude("gemini-3.8-flash", 1000, 0, 0, 100) == 0


# --- Ahorro: instrucciones y menú guardados en Gemini ---

def test_costo_gemini():
    # 8,150 de entrada, de los que 8,060 salen de lo guardado (a la décima parte), y 300 de salida
    assert round(ai_service.costo_gemini("gemini-3.8-flash", 8150, 8060, 300), 6) == round((90 * 0.75 + 8060 * 0.075 + 300 * 3.75) / 1e6, 6)
    assert ai_service.costo_gemini("otro-modelo", 1000, 0, 100) == 0


@pytest.fixture
def gemini_falso(monkeypatch):
    """Gemini de mentiras: apunta lo que se guarda y cada lectura (con qué configuración y qué contenido)."""
    visto = {"guardados": [], "lecturas": [], "falla_guardar": False, "falla_con_guardado": False}

    class Caches:
        def create(self, model, config):
            if visto["falla_guardar"]:
                raise RuntimeError("Cached content is too small")
            visto["guardados"].append((model, config.system_instruction, config.contents[0].parts[0].text, config.ttl))

            class G:
                name = f"cachedContents/c{len(visto['guardados'])}"
                usage_metadata = None
            return G()

    class Modelos:
        def generate_content(self, model, contents, config):
            if config.cached_content and visto["falla_con_guardado"]:
                raise RuntimeError("CachedContent not found (or permission denied)")
            visto["lecturas"].append({"guardado": config.cached_content, "instrucciones": config.system_instruction,
                                      "textos": [p.text for c in contents for p in c.parts]})

            class R:
                parsed = _ficha_vacia()
                usage_metadata = None
            return R()

    class Cliente:
        caches = Caches()
        models = Modelos()

    monkeypatch.setattr(ai_service, "_cliente", lambda: Cliente())
    monkeypatch.setattr(ai_service, "_guardados", {})
    monkeypatch.setattr(ai_service, "_guardar_pausa", {})
    monkeypatch.setattr(ai_service, "_guardados_creados", {})
    monkeypatch.setattr(ai_service.settings, "GEMINI_CACHE", True)
    ai_service._fallo_hasta.clear()
    return visto


def _lectura(cliente: str, menu: str = "MENÚ DE HOY"):
    from google.genai import types
    return [types.Content(role="user", parts=[types.Part.from_text(text=menu), types.Part.from_text(text=cliente)])]


def test_instrucciones_y_menu_se_guardan_una_vez_y_cada_lectura_manda_solo_lo_del_cliente(gemini_falso):
    for cliente in ("chat de Ana", "chat de Luis"):
        ai_service._generar(_lectura(cliente), "REGLAS", esquema=ai_service.CostumbreIA, modelos=["gemini-3.8-flash"], reutilizable=True)
    assert gemini_falso["guardados"] == [("gemini-3.8-flash", "REGLAS", "MENÚ DE HOY", "3600s")]  # Una sola vez
    assert gemini_falso["lecturas"] == [
        {"guardado": "cachedContents/c1", "instrucciones": None, "textos": ["chat de Ana"]},
        {"guardado": "cachedContents/c1", "instrucciones": None, "textos": ["chat de Luis"]}]
    # Si cambia el menú (o las reglas), se guarda otro
    ai_service._generar(_lectura("chat de Ana", "MENÚ NUEVO"), "REGLAS", esquema=ai_service.CostumbreIA, modelos=["gemini-3.8-flash"], reutilizable=True)
    assert len(gemini_falso["guardados"]) == 2 and gemini_falso["lecturas"][-1]["guardado"] == "cachedContents/c2"


def test_sin_reutilizable_o_con_el_ahorro_apagado_se_lee_completo(gemini_falso, monkeypatch):
    ai_service._generar(_lectura("chat de Ana"), "REGLAS", esquema=ai_service.CostumbreIA, modelos=["gemini-3.8-flash"])
    monkeypatch.setattr(ai_service.settings, "GEMINI_CACHE", False)
    ai_service._generar(_lectura("chat de Ana"), "REGLAS", esquema=ai_service.CostumbreIA, modelos=["gemini-3.8-flash"], reutilizable=True)
    assert gemini_falso["guardados"] == []
    assert gemini_falso["lecturas"] == [{"guardado": None, "instrucciones": "REGLAS", "textos": ["MENÚ DE HOY", "chat de Ana"]}] * 2


def test_si_no_se_puede_guardar_se_lee_completo_y_no_se_insiste(gemini_falso):
    gemini_falso["falla_guardar"] = True
    for _ in range(2):
        ai_service._generar(_lectura("chat de Ana"), "REGLAS", esquema=ai_service.CostumbreIA, modelos=["gemini-3.8-flash"], reutilizable=True)
    assert [l["guardado"] for l in gemini_falso["lecturas"]] == [None, None]
    assert ai_service._guardar_pausa["gemini-3.8-flash"] > 0  # No vuelve a intentar guardar en cada lectura
    assert "gemini-3.8-flash" not in ai_service._fallo_hasta  # y el modelo no queda marcado como fallado


def test_si_falla_la_lectura_con_lo_guardado_se_lee_completo(gemini_falso):
    gemini_falso["falla_con_guardado"] = True
    ai_service._generar(_lectura("chat de Ana"), "REGLAS", esquema=ai_service.CostumbreIA, modelos=["gemini-3.8-flash"], reutilizable=True)
    assert gemini_falso["lecturas"] == [{"guardado": None, "instrucciones": "REGLAS", "textos": ["MENÚ DE HOY", "chat de Ana"]}]
    assert ai_service._guardados == {}  # Lo guardado se olvida: la siguiente lo vuelve a guardar pasada la pausa


def test_si_el_menu_cambia_en_cada_lectura_se_deja_de_guardar(gemini_falso, monkeypatch):
    monkeypatch.setattr(ai_service, "MAX_GUARDADOS_POR_HORA", 3)
    for i in range(5):
        ai_service._generar(_lectura("chat", f"MENÚ {i}"), "REGLAS", esquema=ai_service.CostumbreIA, modelos=["gemini-3.8-flash"], reutilizable=True)
    assert len(gemini_falso["guardados"]) == 3 and [l["guardado"] for l in gemini_falso["lecturas"]][3:] == [None, None]


def test_la_consulta_de_cada_rato_no_cambia_un_nombre_ya_guardado(agenda_limpia):
    """Evolution cambia "Kevin ACME" por el nombre de perfil en cuanto el cliente escribe: si eso se lee antes de saber
    que es su perfil, no debe pisar lo que guardó la dueña (se perdería su lugar)."""
    agenda_limpia.append({"telefono": "5215511111111", "nombre": "Kevin ACME"})
    agenda.refrescar("inst", forzar=True)
    agenda_limpia[0] = {"telefono": "5215511111111", "nombre": "Koko"}       # Escribió: Evolution ya puso su perfil
    agenda_limpia.append({"telefono": "5215544444444", "nombre": "Laura LMN"})  # Y hay un contacto nuevo
    agenda._refrescado.clear()
    agenda.refrescar("inst")
    assert agenda.nombre_guardado("inst", ["5215511111111"]) == "Kevin ACME"
    assert agenda.nombre_guardado("inst", ["5215544444444"]) == "Laura LMN"   # Lo nuevo sí se agrega
    # Al volver a vincular (forzar) sí se toma un nombre que la dueña cambió en su celular
    agenda_limpia[0] = {"telefono": "5215511111111", "nombre": "Kevin Kiosko"}
    agenda.refrescar("inst", forzar=True)
    assert agenda.nombre_guardado("inst", ["5215511111111"]) == "Kevin Kiosko"


def test_al_conectar_se_copia_la_agenda_varias_veces(monkeypatch):
    import asyncio
    from app.api.v1 import webhooks
    copias = []
    monkeypatch.setattr(webhooks.agenda, "refrescar", lambda instancia, forzar=False: copias.append((instancia, forzar)) or 0)
    asyncio.run(webhooks.copiar_agenda_al_conectar("inst", momentos=(0, 0.01, 0.02)))
    assert copias == [("inst", True)] * 3


def test_no_decir_sopa_o_arroz_no_es_duda_para_releer():
    # Ya es normal anotar sin sopa o sin arroz cuando no lo dijo: no hace falta la segunda lectura (más lenta)
    assert bot.dudas_de_comida(["no dijo si quiere sopa o consomé", "no dijo si quiere arroz o espagueti",
                                "No mencionó la guarnición", "no eligió sopa"]) == []
    assert bot.dudas_de_comida(["pidió costilla asada y no está en el menú de hoy"]) != []


# --- "Pechuga" a secas con pechuga en el menú del día: es la del día ---

_CATALOGO_PECHUGA = {
    "platillos": [{"id": "c-asada", "nombre": "Pechuga asada", "categoria": "CARTA"},
                  {"id": "c-empanizada", "nombre": "Pechuga empanizada", "categoria": "CARTA"},
                  {"id": "c-bistec", "nombre": "Bistec encebollado", "categoria": "CARTA"}],
    "paquetes": [{"id": "pq", "tiempos": [{"id": "t-g", "categoria": "GUISADO", "opciones": [
        {"id": "g-crema", "nombre": "Pechuga en crema de poblano"}, {"id": "g-costilla", "nombre": "Costilla de cerdo en salsa verde"}]}]}],
}


def _carta(*ids):
    return ai_service.PedidoIA(platillos=[ai_service.PlatilloIA(platillo_id=i, cantidad=1, notas=None, modificadores=[]) for i in ids],
                               paquetes=[], sede_id=None, lugar_entrega=None, hora_entrega=None, metodo_pago=None, nombre_cliente=None)


def test_pechuga_a_secas_anotada_como_carta_se_avisa():
    hoy = [{"rol": "cliente", "texto": "Dos comidas 1 Nancy pechuga consomé y spagueti 2 Ines pechuga sopa y espagueti"}]
    avisos = bot.carta_a_medias(_carta("c-asada", "c-asada"), _CATALOGO_PECHUGA, hoy)
    assert avisos == ['dijo solo "pechuga": se anotó Pechuga asada (carta) y hoy también hay Pechuga en crema de poblano']


def test_si_dijo_asada_o_empanizada_no_hay_duda():
    assert bot.carta_a_medias(_carta("c-asada"), _CATALOGO_PECHUGA, [{"rol": "cliente", "texto": "Beto: consomé, Pechuga asada, arroz"}]) == []
    assert bot.carta_a_medias(_carta("c-asada"), _CATALOGO_PECHUGA, [{"rol": "cliente", "texto": "2 pechugas asadas porfa"}]) == []
    assert bot.carta_a_medias(_carta("c-empanizada"), _CATALOGO_PECHUGA, [{"rol": "cliente", "texto": "pechuga empanizada spaguetis consome"}]) == []
    # La dueña lo aclaró en la plática: también cuenta
    aclarado = [{"rol": "cliente", "texto": "una pechuga"}, {"rol": "duena", "texto": "¿asada o en crema?"}, {"rol": "cliente", "texto": "asada"}]
    assert bot.carta_a_medias(_carta("c-asada"), _CATALOGO_PECHUGA, aclarado) == []


def test_carta_que_no_se_parece_a_ningun_guisado_del_dia_no_se_toca():
    assert bot.carta_a_medias(_carta("c-bistec"), _CATALOGO_PECHUGA, [{"rol": "cliente", "texto": "un bistec"}]) == []


def test_cubiertos_no_van_a_cocina_aunque_esten_en_la_carta():
    assert not pedidos.va_a_cocina("CARTA", "Cubiertos")
    assert not pedidos.va_a_cocina("CARTA", "Desechables")
    assert pedidos.va_a_cocina("CARTA", "Pechuga asada") and pedidos.va_a_cocina("GUISADO", "Costilla de cerdo en pipián")


# --- La costumbre solo llena lo que HOY no se nombró (nunca cambia lo que pidió) ---

def test_nombrado_hoy_reconoce_sopa_y_guarnicion():
    def dicho(texto):
        return bot.nombrado_hoy([{"rol": "cliente", "texto": texto}])

    assert dicho("2 comidas, pechugas en poblano y sopa de verdura") == {"SOPA"}
    assert dicho("una costilla por favor, frijoles y consomé") == {"SOPA", "ARROZ"}
    assert dicho("Pechuga empanizada spaguetis consome") == {"SOPA", "ARROZ"}
    assert dicho("Me manda una pechuga en crema para Kiosko") == set()
    assert dicho("con espagueti porfa") == {"ARROZ"} and dicho("con arrocito") == {"ARROZ"}


def _corrida_de_ara(selecciones=("t-guisado",)):
    opciones = {"t-guisado": "p-chile", "t-sopa": "p-consome", "t-arroz": "p-arroz"}
    return ai_service.PedidoIA(
        platillos=[], sede_id=None, lugar_entrega=None, hora_entrega=None, metodo_pago=None, nombre_cliente=None,
        paquetes=[ai_service.PaqueteIA(paquete_id="pq-corrida", cantidad=2, notas=None, omitidos=[],
                                       selecciones=[ai_service.SeleccionIA(tiempo_id=t, platillo_id=opciones[t]) for t in selecciones])])


def test_pidio_una_sopa_que_no_hay_y_no_se_cambia_por_la_de_costumbre():
    from tests.test_cuaderno import CATALOGO
    from app.services.perfil_cliente import PerfilCliente

    ficha = {"sopa": "Consomé", "arroz": "Frijoles"}
    hoy = [{"rol": "cliente", "texto": "2 comidas, pechugas en poblano y sopa de verdura"}]
    _, paquetes, avisos, costumbre = bot._armar_para_cuaderno(_corrida_de_ara(), CATALOGO, PerfilCliente(), ficha, bot.nombrado_hoy(hoy))
    elegidos = {s["tiempo_id"] for s in paquetes[0]["selecciones"]}
    assert "t-sopa" not in elegidos                        # Pidió una sopa: no se le pone el consomé de siempre
    assert avisos == ["no dijo sopa que haya hoy (Consomé o Sopa de estrellita)"]
    assert costumbre == ["frijoles en vez de arroz"]       # De guarnición no dijo nada: ahí sí vale su costumbre


def test_si_hoy_dijo_guarnicion_no_se_le_ponen_los_frijoles_de_siempre():
    from tests.test_cuaderno import CATALOGO
    from app.services.perfil_cliente import PerfilCliente

    ficha = {"sopa": "Consomé", "arroz": "Frijoles"}
    # Dijo "con pasta" y la IA no supo cuál opción es: no se cambia por frijoles; el consomé (no nombró sopa) sí se pone
    hoy = [{"rol": "cliente", "texto": "2 chiles rellenos con pasta"}]
    _, paquetes, avisos, costumbre = bot._armar_para_cuaderno(_corrida_de_ara(), CATALOGO, PerfilCliente(), ficha, bot.nombrado_hoy(hoy))
    assert "frijoles" not in (paquetes[0]["notas"] or "").lower()
    assert {s["tiempo_id"]: s["platillo_id"] for s in paquetes[0]["selecciones"]}.get("t-sopa") == "p-consome"
    assert avisos == ["no dijo arroz que haya hoy (Arroz o Espagueti)"] and costumbre == ["consomé"]


def test_lo_que_pidio_y_no_hay_se_conserva_en_las_notas():
    notas = bot._notas_de_revision(["no dijo sopa que haya hoy (Consomé o Sopa de caracol)"],
                                   ["pidió sopa de verdura y no está en el menú de hoy", "no dijo sopa o consomé"])
    assert notas == "⚠ Revisar: no dijo sopa que haya hoy (Consomé o Sopa de caracol); pidió sopa de verdura y no está en el menú de hoy"


# --- "Alambre de pollo o de res": que quede escrito cuál pidió ---

_CATALOGO_OPCION = {
    "platillos": [{"id": "c-alambre", "nombre": "Alambre de pollo o de res", "categoria": "CARTA"},
                  {"id": "c-ensalada", "nombre": "Ensalada de pollo o de carne, mezcla de lechuga, pepino y jitomate", "categoria": "CARTA"},
                  {"id": "c-orden", "nombre": "Orden de sopa, consomé, arroz o espagueti", "categoria": "CARTA"},
                  {"id": "c-asada", "nombre": "Pechuga asada", "categoria": "CARTA"}],
    "paquetes": [],
}


def _con_nota(platillo_id, notas=None, cantidad=1):
    pedido = _carta(platillo_id)
    pedido.platillos[0].notas, pedido.platillos[0].cantidad = notas, cantidad
    return pedido


def test_alambre_de_pollo_queda_escrito_aunque_la_ia_no_lo_apunte():
    # Caso real del 18/11: quedó "Alambre de pollo o de res" con la nota "Lleva: arroz y agua"
    hoy = [{"rol": "cliente", "texto": "Buenas Tarde me pueden enviar arroz y alambre de pollo por favor"}]
    pedido = _con_nota("c-alambre", "Lleva: arroz y agua")
    assert bot.elegir_opcion_de_la_carta(pedido, _CATALOGO_OPCION, hoy) == []
    assert pedido.platillos[0].notas == "De pollo. Lleva: arroz y agua"
    # Sin nota de la IA, y "de carne" es el de res
    pedido = _con_nota("c-alambre")
    assert bot.elegir_opcion_de_la_carta(pedido, _CATALOGO_OPCION, [{"rol": "cliente", "texto": "2 alambres de carne para Kiosko"}]) == []
    assert pedido.platillos[0].notas == "De res"


def test_lo_que_apunto_la_ia_manda_y_no_se_repite():
    hoy = [{"rol": "cliente", "texto": "un alambre"}, {"rol": "duena", "texto": "¿de pollo o de res?"}, {"rol": "cliente", "texto": "de res porfa"}]
    pedido = _con_nota("c-alambre", "De res. Lleva: consomé, arroz y agua")
    assert bot.elegir_opcion_de_la_carta(pedido, _CATALOGO_OPCION, hoy) == []
    assert pedido.platillos[0].notas == "De res. Lleva: consomé, arroz y agua"
    # La IA lo escribió a su manera: se deja al inicio como lo lee el panel
    pedido = _con_nota("c-ensalada", "con pollo, sin aderezo")
    assert bot.elegir_opcion_de_la_carta(pedido, _CATALOGO_OPCION, hoy) == []
    assert pedido.platillos[0].notas == "De pollo. con pollo, sin aderezo"


def test_si_no_dijo_cual_se_avisa_y_no_se_adivina():
    pedido = _con_nota("c-alambre", "Lleva: arroz y agua")
    assert bot.elegir_opcion_de_la_carta(pedido, _CATALOGO_OPCION, [{"rol": "cliente", "texto": "un alambre con arroz"}]) == ["falta saber si es de pollo o de res (Alambre)"]
    assert pedido.platillos[0].notas == "Lleva: arroz y agua"
    # Dos alambres, uno de cada uno, en una sola línea: tampoco se adivina
    pedido = _con_nota("c-alambre", None, cantidad=2)
    hoy = [{"rol": "cliente", "texto": "2 alambres, uno de pollo y uno de res"}]
    assert bot.elegir_opcion_de_la_carta(pedido, _CATALOGO_OPCION, hoy) == ["falta saber si es de pollo o de res (Alambre)"]


def test_lo_que_no_trae_opciones_no_se_toca():
    hoy = [{"rol": "cliente", "texto": "una orden de arroz y una pechuga asada"}]
    for platillo_id in ("c-orden", "c-asada"):
        pedido = _con_nota(platillo_id, "Lleva: arroz")
        assert bot.elegir_opcion_de_la_carta(pedido, _CATALOGO_OPCION, hoy) == []
        assert pedido.platillos[0].notas == "Lleva: arroz"


def test_el_consome_por_litro_lo_arma_empaque():
    assert pedidos.es_extra("Consomé de litro") and pedidos.es_extra("Consomé de medio litro")
    assert not pedidos.es_extra("Consomé")


def test_la_indicacion_de_la_duena_cuenta_como_sena():
    # Zyanya (18/11): "una pechuga… solita". Su ficha dice que siempre es la asada: no hay duda con la del día
    hoy = [{"rol": "cliente", "texto": "le puedo encargar una pechuga por favor"}, {"rol": "cliente", "texto": "Solita"}]
    assert bot.carta_a_medias(_carta("c-asada"), _CATALOGO_PECHUGA, hoy) != []
    assert bot.carta_a_medias(_carta("c-asada"), _CATALOGO_PECHUGA, hoy, "Siempre pide pechuga asada sola, sin nada") == []


# --- Horario de operación que elige la dueña ---

def test_horario_que_se_puede_guardar():
    assert humano.horario_valido([5, 1, 3, 1], "9:00", "16:30") == {"dias": [1, 3, 5], "inicio": "09:00", "fin": "16:30"}
    assert humano.horario_valido([1, 2, 3, 4, 5, 6], "08:30", "17:00")["dias"] == [1, 2, 3, 4, 5, 6]


@pytest.mark.parametrize("dias, inicio, fin", [
    ([], "09:00", "16:00"),            # Ningún día
    ([1, 8], "09:00", "16:00"),        # Un día que no existe
    ([1], "16:00", "09:00"),           # Cierra antes de abrir
    ([1], "09:00", "09:00"),
    ([1], "nueve", "16:00"),           # Hora mal escrita
    ([1], "25:00", "26:00"),
])
def test_horario_que_no_se_guarda(dias, inicio, fin):
    assert humano.horario_valido(dias, inicio, fin) is None
