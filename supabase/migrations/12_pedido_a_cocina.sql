-- =====================================================================
-- 12. HORA EN QUE SE PIDIÓ A COCINA
-- Las cocineras no usan el sistema: la dueña marca en Comandas "Ya lo pedí" y cada platillo que se cocina pasa de
-- PENDIENTE (falta pedir) a PEDIDO, y a LISTO cuando lo tacha en Empaque (items_pedido.estado_preparacion, que es
-- texto libre: PEDIDO no necesita migración).
-- Esta columna guarda CUÁNDO se pidió, para que "Ya pedido" junte lo que se mandó en el mismo toque
-- ("Pedido a las 12:48 · Plancha · ACME y Av. Ejemplo") y se pueda regresar si fue un error.
-- Sin esta migración el panel funciona igual; solo junta "Ya pedido" por lugar y hora de salida.
-- Idempotente: se puede correr más de una vez. Los permisos ya los da "Aislamiento por negocio" (07_seguridad.sql).
-- =====================================================================

ALTER TABLE items_pedido ADD COLUMN IF NOT EXISTS pedido_cocina_at TIMESTAMP WITH TIME ZONE;
