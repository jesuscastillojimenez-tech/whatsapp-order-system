from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # "desarrollo" permite el webhook sin secreto (solo para pruebas locales). En producción usa "produccion".
    ENTORNO: str = "desarrollo"

    # Supabase: la llave DEBE ser la service_role (el backend salta RLS y valida por su cuenta)
    SUPABASE_URL: str
    SUPABASE_KEY: str

    # Evolution API: WhatsApp como "dispositivo vinculado" del número del negocio (se conecta con QR)
    EVOLUTION_API_URL: str = "http://localhost:8080"
    EVOLUTION_API_KEY: str = ""           # AUTHENTICATION_API_KEY del servidor de Evolution
    EVOLUTION_WEBHOOK_SECRET: str = ""    # Texto largo inventado; va dentro de la URL del webhook
    BACKEND_PUBLIC_URL: str = "http://localhost:8000"  # Dónde Evolution encuentra a este backend

    # Claude (API de Anthropic). Con llave (y saldo en la consola) es la IA del sistema; sin llave, se usa Gemini.
    ANTHROPIC_API_KEY: str = ""
    CLAUDE_MODELO: str = "claude-sonnet-5-5"           # Lectura cuidadosa (lo delicado), ficha de costumbre y menú
    CLAUDE_MODELO_RAPIDO: str = "claude-haiku-5-5"     # Lectura rápida de cada chat
    CLAUDE_ESFUERZO: str = "low"                       # Cuánto razona Claude: low, medium, high (más = más lento y caro)

    # Gemini: la IA mientras no haya llave de Claude. Con llave de Claude no se usa, salvo USAR_GEMINI=true (de respaldo).
    USAR_GEMINI: bool = False
    GEMINI_API_KEY: str = ""
    GEMINI_MODELOS: str = "gemini-3.8-flash,gemini-3.5-flash-lite"
    # Razonamiento interno de Gemini (se cobra como salida y hace lenta cada lectura): minimal, low, medium o high
    GEMINI_RAZONAMIENTO: str = "low"
    # Modelo rápido y barato que lee primero cada chat (~1.5 s). Lo delicado (cancelar, cambiar la comida de un pedido,
    # un segundo pedido, dudas) lo vuelve a leer el primero de GEMINI_MODELOS. Vacío = siempre GEMINI_MODELOS.
    # VACÍO desde el 18/11 (decisión de Jesús): TODO lo lee el modelo cuidadoso. Ese día el rápido anotó mal 14 de 56
    # pedidos ("sopa" como consomé, guarniciones y "sin agua" perdidos) y nada revisaba esas lecturas; el cuidadoso leyó
    # bien 17 de 19 de esos chats. Cuesta ~3 s más por pedido. Para volver: GEMINI_MODELO_RAPIDO=gemini-3.5-flash-lite
    # en backend/.env.
    GEMINI_MODELO_RAPIDO: str = ""
    # Ahorro (25/11): las instrucciones y el menú del día son iguales en todas las lecturas y son 9 de cada 10 tokens
    # que se pagan. Se guardan en Gemini ("caché") y cada lectura los cobra a la décima parte; guardarlos cuesta
    # centavos por hora. Si algo falla con lo guardado, la lectura se hace completa como antes. False = no guardar.
    GEMINI_CACHE: bool = True
    GEMINI_CACHE_MINUTOS: int = 60

    # Contraseña del panel para ver las ventas (total del día e historial). Vacía = no se pueden ver.
    PANEL_CLAVE_VENTAS: str = ""

    # Impresora de tickets de la laptop (como se llama en Windows → Impresoras). Comandas le manda los tickets directo,
    # sin el cuadro de imprimir del navegador. Instalada el 27/11: Seafon PV-IMP-T58-SC (58 mm, USB) con el controlador
    # "Generic / Text Only" de Windows en el puerto USB001.
    IMPRESORA_COMANDAS: str = "Comandas 58mm"
    # Renglones en blanco al final de cada ticket para poder cortarlo con la orilla de dientes (no tiene cuchilla)
    IMPRESORA_AVANCE_FINAL: int = 4

    # URLs públicas
    FRONTEND_PUBLIC_URL: str = "http://localhost:3000"
    CORS_ORIGINS: str = "http://localhost:3000"
    # Permite abrir el panel desde otro aparato de la misma red (el celular con el WiFi del local)
    CORS_RED_LOCAL: bool = True

    # Segundos que el bot espera por si el cliente manda varios mensajes seguidos
    BOT_ESPERA_SEGUNDOS: float = 6.0

    # Comportamiento humano / anti-bloqueo
    BOT_MAX_POR_HORA: int = 40              # Respuestas máximas por hora (todo el número)
    BOT_MAX_POR_DIA: int = 250              # Respuestas máximas por día (todo el número)
    BOT_MAX_POR_CLIENTE_HORA: int = 15      # Respuestas máximas por hora a un mismo cliente
    BOT_PAUSA_HUMANO_MINUTOS: float = 5.0   # Si la dueña contesta a mano, el bot se calla con ese cliente
    BOT_PAUSA_LUGAR_NUEVO_MINUTOS: float = 60.0  # Lugar que no está en la lista: el bot deja el chat a la dueña
    BOT_MAX_ANTIGUEDAD_MINUTOS: float = 10.0  # Mensajes más viejos (p. ej. tras reconectar) no se contestan
    # Si es true, en lugar de los 10 minutos se contestan los mensajes de HOY desde la hora de apertura
    # (los que llegaron con la compu apagada o antes de vincular el WhatsApp), salvo que la dueña ya haya contestado.
    BOT_LEER_DESDE_APERTURA: bool = True
    # "cuaderno": el bot NUNCA contesta; lee cada chat (cliente y dueña) y anota el pedido solo.
    # "conversar": el bot contesta a los clientes por WhatsApp (modo anterior).
    BOT_MODO: str = "cuaderno"
    # Contenedor de Evolution (docker compose): de su sesión se lee qué número corresponde a cada código LID
    EVOLUTION_CONTENEDOR: str = "cocinaenorden-evolution-api-1"
    # Copia propia del mapa LID → número (Evolution lo borra si WhatsApp cierra la sesión). Tiene teléfonos: no se sube.
    MAPA_LID_ARCHIVO: str = str(Path(__file__).resolve().parents[2] / "datos" / "mapa_lid.json")
    # Segundos que se espera tras el último mensaje de un chat antes de leerlo (junta mensajes seguidos)
    CUADERNO_ESPERA_SEGUNDOS: float = 10.0
    # Si el último mensaje del cliente ya trae comida ("2 de costilla con arroz para Kiosko") se espera menos: así el
    # pedido aparece en unos 8 s. Medido el 13, 16 y 17/11: 7 de cada 10 mensajes llegan solos; de los que traen otro
    # detrás, la tercera parte llega en menos de 5 s. Más corto = más pedidos que se anotan a medias y luego se corrigen.
    CUADERNO_ESPERA_PEDIDO_SEGUNDOS: float = 5.0
    # Lecturas de chats a la vez (Gemini y la base). Las del día completo (al conectar/encender) usan menos lugares
    # para que un pedido que acaba de entrar no espere detrás de toda la relectura.
    CUADERNO_LECTURAS_A_LA_VEZ: int = 5
    CUADERNO_RELECTURAS_A_LA_VEZ: int = 2
    # Copia propia de cómo guardó la dueña a cada contacto ("Kevin ACME"): Evolution lo cambia por el nombre de perfil
    # de WhatsApp en cuanto el cliente escribe. Tiene teléfonos: no se sube.
    AGENDA_ARCHIVO: str = str(Path(__file__).resolve().parents[2] / "datos" / "agenda.json")
    # Qué chats ya se leyeron hoy (al reiniciar o reconectar no se vuelve a gastar IA en los que no cambiaron)
    LECTURAS_ARCHIVO: str = str(Path(__file__).resolve().parents[2] / "datos" / "lecturas.json")
    # A qué pedidos de hoy ya se les mandó "baja por tu pedido" desde Empaque (para no avisar dos veces)
    AVISOS_BAJAR_ARCHIVO: str = str(Path(__file__).resolve().parents[2] / "datos" / "avisos_bajar.json")
    # Hora pico (30/11, pedido de Jesús): si la dueña no ha contestado, uno o dos minutos después de anotar un pedido
    # el sistema le manda al cliente un "Con gusto, ya quedó anotado su pedido" (ver services/acuse.py). Es lo único
    # que el sistema escribe por su cuenta. False = no manda nada.
    ACUSE_ACTIVO: bool = True
    ACUSE_DESDE: str = "12:00"
    ACUSE_HASTA: str = "16:00"
    ACUSE_ESPERA_MIN_SEGUNDOS: float = 60.0
    ACUSE_ESPERA_MAX_SEGUNDOS: float = 120.0
    ACUSE_MAX_POR_HORA: int = 60   # Tope por si algo sale mal (un día fuerte son ~40 pedidos en la hora más cargada)
    # Qué hizo hoy la dueña con cada pedido de algo que no está en el menú (aceptado / rechazado)
    FUERA_DEL_MENU_ARCHIVO: str = str(Path(__file__).resolve().parents[2] / "datos" / "fuera_del_menu.json")
    # Platillos que se aceptaron con un toque en la hora pico y se anotaron con un precio de mientras: al cierre el
    # panel pregunta su nombre y su precio (30/11). No se borra al cambiar de día: siguen ahí hasta que se les pone
    PRECIOS_PENDIENTES_ARCHIVO: str = str(Path(__file__).resolve().parents[2] / "datos" / "precios_pendientes.json")

    @property
    def es_cuaderno(self) -> bool:
        return self.BOT_MODO.strip().lower() != "conversar"

    @property
    def es_produccion(self) -> bool:
        return self.ENTORNO.strip().lower() in ("produccion", "producción", "production")

    @property
    def lista_cors(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def patron_cors(self) -> str | None:
        if not self.CORS_RED_LOCAL:
            return None
        return r"^http://(localhost|127\.0\.0\.1|192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(:\d+)?$"

    @property
    def hay_claude(self) -> bool:
        return bool(self.ANTHROPIC_API_KEY.strip().strip('"').strip("'"))

    @property
    def _gemini(self) -> bool:
        """Gemini entra si se pidió de respaldo (USAR_GEMINI) o, de emergencia, si no hay llave de Claude."""
        return self.USAR_GEMINI or not self.hay_claude

    @property
    def lista_modelos(self) -> list[str]:
        """Modelos para la lectura cuidadosa, en orden: Sonnet y, si falla, Haiku (y Gemini solo si toca)."""
        claude = [m.strip() for m in (self.CLAUDE_MODELO, self.CLAUDE_MODELO_RAPIDO) if m.strip()] if self.hay_claude else []
        gemini = [m.strip() for m in self.GEMINI_MODELOS.split(",") if m.strip()] if self._gemini else []
        return list(dict.fromkeys(claude + gemini))

    @property
    def lista_modelos_rapidos(self) -> list[str]:
        """Modelos para la lectura rápida, en orden (vacía = no hay lectura rápida: todo con la cuidadosa)."""
        claude = [self.CLAUDE_MODELO_RAPIDO.strip()] if self.hay_claude and self.CLAUDE_MODELO_RAPIDO.strip() else []
        gemini = [self.GEMINI_MODELO_RAPIDO.strip()] if self._gemini and self.GEMINI_MODELO_RAPIDO.strip() else []
        return claude + gemini

settings = Settings()
