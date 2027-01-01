# 2_BACKEND: FastAPI

## Endpoints
*   `POST /api/v1/webhooks/evolution/{secreto}`: eventos de Evolution API. El secreto de la URL debe ser `EVOLUTION_WEBHOOK_SECRET`. Responde 200 de inmediato y procesa en segundo plano.
*   `GET  /api/v1/admin/whatsapp/estado`: conexión, número, horario y si el bot está encendido (requiere sesión).
*   `POST /api/v1/admin/whatsapp/conectar`: crea/reutiliza la instancia de Evolution y devuelve el QR (solo ADMIN).
*   `POST /api/v1/admin/whatsapp/desconectar`: cierra la sesión del WhatsApp (solo ADMIN).
*   `PUT  /api/v1/admin/whatsapp/bot`: interruptor `bot_activo` (solo ADMIN).
*   `GET  /api/v1/admin/whatsapp/en-espera`: clientes con los que el bot está callado (pidieron un lugar nuevo o la dueña les contestó).
*   `POST /api/v1/admin/whatsapp/en-espera/{telefono}/reanudar`: el bot vuelve a atender a ese cliente (solo ADMIN).
*   `POST /api/v1/admin/whatsapp/en-espera/{telefono}/si-llegamos`: agrega el lugar pendiente a la lista (o lo reactiva), quita la pausa y encola un aviso para que la IA retome y mande el resumen del pedido a confirmar (solo ADMIN).
*   `POST /api/v1/admin/whatsapp/en-espera/{telefono}/no-llegamos`: quita la pausa y encola un texto fijo de disculpa; el lugar no se agrega (solo ADMIN).
*   `POST /api/v1/admin/manual-order` acepta `canal` (`MOSTRADOR` | `WHATSAPP`) para pedidos que toma la dueña a mano.
*   `POST /api/v1/admin/menu/leer-foto`: Gemini lee la foto del menú y devuelve platillos (con tipo, precio y si van solo en la corrida) y la comida corrida. No guarda nada (solo ADMIN).
*   `POST /api/v1/admin/menu/aplicar`: guarda la lista revisada: crea o actualiza platillos por nombre, los agrega al menú de la fecha y crea/actualiza la comida corrida y sus tiempos (nunca borra tiempos). Se puede repetir sin duplicar (solo ADMIN).
*   `POST /api/v1/admin/pedidos/cotizar` y `POST /api/v1/admin/manual-order`: POS de mostrador (requiere sesión).

## Del webhook a la respuesta
1. **Filtros** (`app/api/v1/webhooks.py`): instancia registrada → solo chats privados (nunca grupos, estados, canales ni difusiones) → si el mensaje lo escribió la dueña (`fromMe` que no mandó el bot), se **pausa** al cliente `BOT_PAUSA_HUMANO_MINUTOS` y no se contesta → bot encendido → se ignoran reacciones/stickers → cliente no pausado → **horario** (`whatsapp_instancias.horario`, L-V 9:30–19:00; fuera de horario el mensaje queda sin leer) → mensaje reciente → no duplicado.
2. El **agrupador** espera `BOT_ESPERA_SEGUNDOS` por si el cliente manda varios mensajes seguidos y los junta.
3. La **cola de salida** (`app/services/cola_salida.py`) atiende a **un cliente a la vez**, en orden de llegada: vuelve a revisar bot/horario/pausa, aplica el fusible de volumen, "lee" (pausa aleatoria + palomitas azules), llama a `bot.atender`, muestra *escribiendo…* según el largo, revisa otra vez horario y pausa, y envía en 1-3 burbujas. Descansa 4-12 s antes del siguiente cliente. Los tiempos y reglas están en `app/services/humano.py`.

## Flujo del bot (`app/services/bot.py`, devuelve el texto; no envía)
1. Recibe los mensajes ya agrupados del cliente.
2. Se cargan el catálogo del día, el historial (tabla `conversaciones`) y los datos del cliente recurrente.
3. Gemini devuelve una acción estructurada: `RESPONDER`, `PROPONER_PEDIDO`, `CONFIRMAR_PEDIDO` o `CANCELAR_PEDIDO`. Las notas de voz se mandan como audio y Gemini las transcribe.
4. `PROPONER_PEDIDO`: el backend valida los IDs contra el catálogo; el **lugar de entrega** lo detecta la IA del mensaje (`sede_id` si es un lugar conocido, `lugar_entrega` si es nuevo) y `pedidos.lugar_de_entrega` lo une con uno de la lista aunque se escriba distinto. **El bot nunca da de alta lugares**: si el cliente pide uno que no está en la lista (o está apagado), no toma el pedido, contesta "Déjame confirmar si llegamos a … y ahorita te aviso" y se calla con ese cliente `BOT_PAUSA_LUGAR_NUEVO_MINUTOS` (60) para que conteste la dueña; aparece en el panel en *Hoy → Te esperan*. Si no dice lugar, pregunta "¿A dónde te lo llevamos?". Luego **cotiza en la base de datos** y manda el resumen con total pidiendo "sí". Guarda el borrador.
5. `CONFIRMAR_PEDIDO`: crea el pedido con el **borrador guardado** (no con lo que diga la IA en ese momento) y responde con folio + link de seguimiento.

## Perfil del cliente (`app/services/perfil_cliente.py`)
*   Se calcula con los pedidos **que pasaron por el sistema** (por teléfono, sin cancelados). No se usa el historial viejo de WhatsApp.
*   Guarda: número de pedidos, lugar más frecuente, hora más frecuente, sopa/consomé, arroz/espagueti, cuántas corridas suele pedir y extras frecuentes. **Nunca el guisado** (cambia cada día).
*   **Preferencia clara**: entre los últimos 5 pedidos con ese dato, al menos 3 y el mismo valor en el 80 % (3 de 3, 4 de 4, 4 de 5, 5 de 5).
*   A Gemini se le pasa el perfil resumido y **solo los mensajes de hoy** (cada mensaje guarda su hora; un pedido propuesto ayer se descarta).
*   Si el cliente no dice lugar, sopa o arroz y hay preferencia clara, el backend la completa (no la IA) y la muestra en el resumen: "✨ Como siempre: …". Si no es clara o es cliente nuevo, pregunta. El guisado se pregunta siempre que falte, incluso con "lo de siempre". Lo que diga el cliente gana al perfil; "sin arroz" (`omitidos`) no se pregunta ni se completa.

## Mientras el bot está callado con un cliente
*   Los mensajes del cliente y los que escribe la dueña **se guardan en la plática** (`conversaciones.anotar`, rol `cliente` / `duena`) aunque el bot no conteste. Al volver, la IA ve lo que se habló y respeta lo que acordó la dueña.
*   La pausa por respuesta de la dueña (5 min) **nunca recorta** una pausa más larga (la de 60 min por lugar nuevo).
*   La cola acepta trabajos sin mensaje nuevo: `aviso` (la IA retoma la plática) o `texto_fijo` (se manda tal cual y se anota en la plática).

## Reglas
*   Sin fallbacks entre negocios: el negocio sale de la instancia de Evolution del webhook o del JWT.
*   Horas en la zona horaria del negocio.
*   El bot **nunca** inicia conversaciones ni manda difusiones: no existe código para eso.
*   Un solo proceso de uvicorn (el agrupador y la cola viven en memoria).
*   Pruebas: `backend/tests` (`pytest`).
