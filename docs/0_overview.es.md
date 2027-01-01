# 0_MASTER: CocinaEnOrden (Micro-SaaS vertical para fondas y cocinas económicas)

## 1. Visión del Producto
Plataforma multi-negocio enfocada **solo en fondas y cocinas económicas**: menú del día que cambia de lunes a viernes, comida corrida por tiempos, porciones limitadas y pedidos por WhatsApp a puntos de entrega (oficinas, despachos, mostrador). Sin apps que descargar: el cliente pide por WhatsApp y sigue su pedido en un link.

## 2. Stack Tecnológico
*   **Base de Datos & Tiempo Real:** PostgreSQL (Supabase) + RLS por negocio + Realtime.
*   **Backend:** FastAPI (Python) en Docker (Railway).
*   **Frontend:** Next.js (App Router) + Tailwind en Vercel. Login con Supabase Auth.
*   **IA:** Gemini con salida estructurada; interpreta, no calcula precios.
*   **WhatsApp:** Evolution API (Baileys), conectado por QR al número del negocio como dispositivo vinculado. Se regresó a Evolution aceptando el riesgo de bloqueo, con reglas de comportamiento humano: solo chats privados, horario L-V 9:30–19:00, una respuesta a la vez con retrasos aleatorios, pausa si la dueña contesta y límites de volumen. La versión con la Cloud API oficial de Meta vive en el proyecto de la recepcionista.

## 3. Fases
*   **Fase 1-3.5 (Completadas):** Multi-tenant, KDS, empaque, tracker, cuaderno digital.
*   **Fase 4 (Completada):** Bot de WhatsApp con IA y confirmación del pedido antes de enviarlo a cocina.
*   **Fase 5 (Completada):** Seguridad (RLS completo, login, webhook firmado, sin fallbacks entre negocios), dominio de fonda (menú del día, comida corrida, porciones, clientes recurrentes, folios, cobro) y despliegue.
*   **Fase 6 (Completada):** Bot por Evolution API con comportamiento humano (anti-bloqueo) y conexión por QR desde el panel.
*   **Siguiente:** Editor de comidas corridas y del horario del bot en el panel, reportes de venta.

Cómo correrlo: ver `README.md`.
