# 3_FRONTEND: Next.js

Todas las pantallas del personal están dentro de `<Protegido>` (`lib/sesion.tsx`): sin sesión mandan a `/login`, y RLS limita los datos al negocio del usuario.

## Navegación y diseño
*   `components/Marco.tsx` envuelve todas las pantallas del personal: encabezado con el nombre del negocio y la fecha, y **una sola barra de pestañas** (arriba en computadora/tablet, abajo en el celular).
*   Cada rol ve solo sus pestañas (`SECCIONES`: Hoy, Menú del día, Cocina, Empaque, Lugares, WhatsApp): `ADMIN` todas; `COCINERO` solo Cocina; `REPARTIDOR` solo Empaque. Si alguien abre una pantalla que no es de su rol, se le manda a la suya.
*   Estilo único: fondo claro (`stone`), acento naranja, letra grande y palabras sencillas (nada de términos técnicos).
*   Botón 🌙/☀️ en el encabezado: modo claro u oscuro, se recuerda en cada aparato. El modo oscuro cambia los colores de la paleta dentro de `.oscuro` (`app/globals.css`), sin duplicar clases.
*   Los pedidos por entregar se juntan por **hora + lugar de entrega** (`lib/agrupar.ts`) en Hoy y en Empaque, para armarlos y llevarlos en una sola vuelta.
*   Desde el celular con el WiFi del local: `lib/api.ts` usa la misma IP de la computadora en el puerto 8000 y el backend acepta orígenes de red privada (`CORS_RED_LOCAL`). En la laptop el panel corre en modo producción (`instalar.bat` / `iniciar.bat`), porque el modo desarrollo bloquea otros aparatos.
*   Piezas comunes en `components/ui.tsx`: `Encabezado`, `Dato`, `Tarjeta`, `Vacio`, `Interruptor`, `useAviso` y `estiloBoton`.

## Rutas
*   `/login`: correo y contraseña (Supabase Auth).
*   `/dashboard` (**Hoy**): pedidos de hoy, en cocina, listos, vendido y por cobrar; qué se acabó o quedan pocos; aviso si el WhatsApp o el bot están apagados; pedidos por entregar agrupados por hora.
*   `/dashboard/menu-dia` (**Menú del día**): **cargar el menú desde una foto** (`components/CargarMenuFoto.tsx`: se lee con IA, se revisa y se guarda), lo que se cocina cada día, porciones, "Se acabó", "Copiar el menú anterior" y el interruptor de los platillos a la carta.
*   `/cocina` (**Cocina**): pedidos por estación (seleccionable), ordenados por hora de entrega; "Listo" por pedido o "Todos listos" por platillo.
*   `/empaque` (**Empaque**): pedidos de hoy con comidas corridas desglosadas, "Marcar pagado" y "Entregar".
*   `/dashboard/nuevo-pedido` (**Nuevo pedido**, botón en Hoy): la dueña captura a mano pedidos que tomó ella (comidas corridas con sus tiempos, platillos sueltos, lugar o lugar nuevo, hora, pago, canal WhatsApp/En persona). El total lo calcula la base de datos y el pedido llega a Cocina y Empaque. Desde *Te esperan* se abre con el teléfono y el lugar ya puestos.
*   *Hoy → Te esperan*: para lugares nuevos, **✅ Sí llegamos** (el lugar entra a la lista y el bot le manda al cliente su pedido para confirmar) y **❌ No llegamos** (disculpa y el bot vuelve a atenderlo); además **📝 Capturar pedido** y **Abrir chat**.
*   `/dashboard/lugares` (**Lugares**): lugares de entrega; agregar, corregir el nombre y apagar repetidos. El bot solo acepta lugares de esta lista; si piden otro, pasa la conversación a la dueña (aparece en *Hoy → Te esperan*, con "Abrir chat", "Agregar lugar" y "Que el bot siga"). Siempre es entrega a donde está el cliente (no hay "recoger en mostrador").
*   `/dashboard/whatsapp` (**WhatsApp**): conectar con código QR, desconectar, encender/apagar el bot, horario y reglas anti-bloqueo.
*   `/dashboard/menu`: ruta vieja del panel; redirige a `/dashboard`.
*   `/pedido/[id]`: seguimiento público del cliente vía `obtener_seguimiento` (consulta cada 15 s; no necesita sesión).
