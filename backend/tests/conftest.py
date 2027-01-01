import os
import sys
from pathlib import Path

# Valores falsos: las pruebas nunca tocan Supabase, Evolution ni Gemini
os.environ.setdefault("SUPABASE_URL", "https://prueba.supabase.co")
os.environ.setdefault("SUPABASE_KEY", "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.firma")
os.environ.setdefault("EVOLUTION_WEBHOOK_SECRET", "secreto-de-prueba")
os.environ.setdefault("EVOLUTION_API_URL", "http://evolution.invalid")
os.environ.setdefault("GEMINI_API_KEY", "clave-falsa")
os.environ.setdefault("ENTORNO", "produccion")
os.environ.setdefault("BOT_ESPERA_SEGUNDOS", "0.05")
import tempfile  # noqa: E402
os.environ.setdefault("MAPA_LID_ARCHIVO", str(Path(tempfile.gettempdir()) / "cocina_pruebas" / "mapa_lid.json"))
os.environ.setdefault("AGENDA_ARCHIVO", str(Path(tempfile.gettempdir()) / "cocina_pruebas" / "agenda.json"))
os.environ.setdefault("LECTURAS_ARCHIVO", str(Path(tempfile.gettempdir()) / "cocina_pruebas" / "lecturas.json"))
os.environ.setdefault("GEMINI_MODELO_RAPIDO", "")  # Las pruebas de siempre leen con un solo modelo
os.environ["ANTHROPIC_API_KEY"] = ""  # Nunca la llave real del .env: las pruebas no llaman a Claude

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _sin_recuerdos_entre_pruebas():
    """La cuenta de WhatsApp y los datos del restaurante se recuerdan unos segundos: cada prueba empieza en limpio."""
    from app.services import pedidos, whatsapp_evolution

    whatsapp_evolution.olvidar_cuentas()
    pedidos._restaurantes.clear()
    # Sin preguntarle a Evolution cuál es el número de la dueña: en las pruebas ningún chat es "su propio chat"
    from app.services import menu_por_chat
    menu_por_chat._propio.clear()
    menu_por_chat._propio["*"] = (float("inf"), None)
    original = menu_por_chat.numero_propio
    menu_por_chat.numero_propio = lambda instancia: menu_por_chat._propio.get(instancia, menu_por_chat._propio["*"])[1]
    yield
    menu_por_chat.numero_propio = original
