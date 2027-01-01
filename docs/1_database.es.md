# 1_DATABASE: Esquema (PostgreSQL / Supabase)

La fuente de verdad son los archivos de `supabase/migrations/` (01 → 07). Este documento resume el modelo.

## Tablas
| Tabla | Para qué |
| --- | --- |
| `restaurantes` | Cada fonda (incluye `zona_horaria`). |
| `perfiles_usuarios` | Usuario de Supabase Auth → negocio y rol (`ADMIN`, `COCINERO`, `REPARTIDOR`). |
| `estaciones`, `sedes_entrega` | Estaciones de cocina y puntos de entrega. |
| `platillos` | Catálogo. `categoria` (SOPA, ARROZ, GUISADO, BEBIDA_DIA, CARTA...), `del_dia` (rota cada día) y `vendible_solo`. |
| `menu_dia` | Qué se cocina cada fecha, `porciones_totales`, `porciones_vendidas`, `agotado`. |
| `paquetes`, `paquete_tiempos` | Comida corrida: precio fijo y un tiempo por categoría. |
| `clientes` | Cliente recurrente por teléfono: sede habitual, notas, total de pedidos. |
| `pedidos` | `folio` diario, `fecha_operacion`, `canal`, `estado`, `estado_pago`, `total`. |
| `pedido_paquetes`, `items_pedido` | Líneas del pedido. Cada componente de una corrida es un item para que la cocina lo vea por platillo. |
| `whatsapp_instancias` | Instancia de Evolution API por negocio, `bot_activo` (interruptor) y `horario` del bot (JSON, L-V 9:30–19:00 por defecto). Solo backend. |
| `whatsapp_cuentas` | (Ya no se usa) Cuenta de la Cloud API de Meta. Se conserva para no borrar datos. |
| `whatsapp_mensajes_procesados`, `conversaciones` | Idempotencia de webhooks y memoria del bot (`pausado_hasta`: el bot se calla si la dueña contestó). Solo backend. |

## Funciones
*   `catalogo_del_dia(negocio)`: lo que la IA puede ofrecer hoy.
*   `cotizar_pedido(...)`: valida y calcula el total sin guardar.
*   `crear_pedido_transaccional(...)`: cotiza, descuenta porciones con candado, registra cliente, asigna folio e inserta. Solo `service_role`.
*   `obtener_seguimiento(pedido_id)`: datos públicos para el link del cliente (sin teléfonos).
*   Trigger `actualizar_estado_pedido`: RECIBIDO → PREPARANDO → LISTO según la cocina.

## Seguridad
RLS en todas las tablas con `restaurante_id = auth_restaurante_id()` (lectura y escritura). El rol `anon` no tiene acceso a ninguna tabla.
