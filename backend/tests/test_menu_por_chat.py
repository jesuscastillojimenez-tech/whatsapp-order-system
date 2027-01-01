"""El menú del día desde la foto que la dueña se manda a su propio chat ("Tú"), 26/11."""
import asyncio

from app.services import menu_por_chat
from app.services.menu_por_chat import MenuDelDia, cambia_cada_dia, es_imagen, limpiar, mismo_numero, se_puede_cargar


def test_mismo_numero_con_y_sin_el_1():
    assert mismo_numero("5215512345678", "525512345678")
    assert mismo_numero("5512345678", "5215512345678")
    assert not mismo_numero("5215512345678", "5215587654321")
    assert not mismo_numero("lid:123456789012", "5215512345678")
    assert not mismo_numero(None, "5215512345678")
    assert not mismo_numero("5215512345678", None)


def test_es_imagen():
    assert es_imagen({"message": {"imageMessage": {"mimetype": "image/jpeg"}}})
    assert es_imagen({"message": {"documentMessage": {"mimetype": "image/png"}}})
    assert not es_imagen({"message": {"documentMessage": {"mimetype": "application/pdf"}}})
    assert not es_imagen({"message": {"conversation": "hola"}})
    assert not es_imagen({})


def test_limpiar_quita_repetidos_y_el_consome_como_sopa():
    leido = limpiar(MenuDelDia(es_menu=True, guisados=[" pollo en pipián ", "Pollo en pipián", "", "Costilla en salsa verde."],
                               sopa="Consomé de pollo", agua=" agua de jamaica"))
    assert leido.guisados == ["Pollo en pipián", "Costilla en salsa verde"]
    assert leido.sopa is None
    assert leido.agua == "Agua de jamaica"


def test_mismo_nombre_aunque_venga_escrito_distinto():
    from app.services.menu_por_chat import mismo_nombre
    assert mismo_nombre("Sopa d municion", "Sopa de munición")  # Así venía en el Canva del 26/11
    assert mismo_nombre("Lentejas", "Sopa de lentejas")
    assert mismo_nombre("Agua de guayaba", "Guayaba")
    assert mismo_nombre("Albondigas en salsa chipotle", "Albóndigas en salsa chipotle")
    assert not mismo_nombre("Sopa de fideo", "Sopa de lentejas")
    assert not mismo_nombre("Agua de limón", "Agua de jamaica")
    assert not mismo_nombre("Sopa", "Agua")


def test_se_puede_cargar():
    assert se_puede_cargar(MenuDelDia(es_menu=True, guisados=["Tortitas"], sopa=None, agua=None)) is None
    assert se_puede_cargar(MenuDelDia(es_menu=False, guisados=[], sopa=None, agua=None)) == "no parece el menú del día"
    assert se_puede_cargar(MenuDelDia(es_menu=True, guisados=[], sopa="Sopa de fideo", agua=None)) == "no se encontraron guisados"
    # Una lista larga es la carta, no los guisados del día
    assert "carta" in se_puede_cargar(MenuDelDia(es_menu=True, guisados=[f"Platillo {i}" for i in range(8)], sopa=None, agua=None))


def test_lo_que_cambia_cada_dia():
    assert cambia_cada_dia({"categoria": "GUISADO", "nombre": "Tortitas"})
    assert cambia_cada_dia({"categoria": "BEBIDA_DIA", "nombre": "Agua de limón"})
    assert cambia_cada_dia({"categoria": "SOPA", "nombre": "Sopa de lentejas"})
    assert not cambia_cada_dia({"categoria": "SOPA", "nombre": "Consomé"})
    assert not cambia_cada_dia({"categoria": "ARROZ", "nombre": "Espagueti"})
    assert not cambia_cada_dia({"categoria": "GUARNICION", "nombre": "Sopa extra"})


def _mensaje(texto=None, imagen=False, de_mi=True, numero="5215500000001"):
    contenido = {"imageMessage": {"mimetype": "image/jpeg"}} if imagen else {"conversation": texto or "hola"}
    return {"key": {"remoteJid": f"{numero}@s.whatsapp.net", "fromMe": de_mi, "id": "M1"}, "message": contenido,
            "messageTimestamp": 4102444800}


def test_su_propio_chat_no_va_al_cuaderno_y_la_foto_carga_el_menu(monkeypatch):
    from app.api.v1 import webhooks
    from app.services.whatsapp_evolution import CuentaWhatsApp

    menu_por_chat._propio["cocina_r1"] = (float("inf"), "5215500000001")
    cuenta = CuentaWhatsApp(restaurante_id="r1", instancia="cocina_r1")
    monkeypatch.setattr(webhooks.settings, "BOT_MODO", "cuaderno")
    monkeypatch.setattr(webhooks, "cuenta_por_instancia", lambda i: cuenta)
    monkeypatch.setattr(webhooks, "_desde_medianoche", lambda c: 0)
    monkeypatch.setattr(webhooks.conversaciones, "registrar_mensaje_nuevo", lambda i, r: True)
    al_cuaderno, cargados, relecturas = [], [], []

    async def cuaderno(*args, **kwargs):
        al_cuaderno.append(args)

    async def releer(instancia):
        relecturas.append(instancia)

    monkeypatch.setattr(webhooks, "_al_cuaderno", cuaderno)
    monkeypatch.setattr(webhooks, "_releer_tras_el_menu", releer)
    monkeypatch.setattr(webhooks.menu_por_chat, "cargar_desde_la_foto",
                        lambda c, i: cargados.append(i) or {"habia_menu": False})

    async def correr():
        await webhooks._revisar_mensaje("cocina_r1", _mensaje("nota para mí"))  # Texto a sí misma: nada
        await webhooks._revisar_mensaje("cocina_r1", _mensaje(imagen=True))       # Foto a sí misma: el menú
        await webhooks._revisar_mensaje("cocina_r1", _mensaje("quiero 2 comidas", de_mi=False, numero="5215599999999"))
        await asyncio.sleep(0)

    asyncio.run(correr())
    assert cargados == ["M1"]
    assert relecturas == ["cocina_r1"]  # No había menú: se releen los chats de hoy
    assert len(al_cuaderno) == 1  # Solo el del cliente va al cuaderno
