-- VISTA INTELIGENTE PARA LA COCINA (KDS)
-- Junta los pedidos pendientes y los agrupa por platillo y estación.
-- La instrucción "security_invoker = true" es vital: asegura que los candados RLS de seguridad sigan funcionando.

CREATE OR REPLACE VIEW vista_kds_estaciones WITH (security_invoker = true) AS
SELECT 
    p.restaurante_id,
    pl.estacion_id,
    pl.nombre AS platillo,
    SUM(ip.cantidad) AS cantidad_total,
    jsonb_agg(
        jsonb_build_object(
            'item_id', ip.id,
            'pedido_id', p.id,
            'cliente', p.cliente_nombre,
            'cantidad_individual', ip.cantidad,
            'notas', ip.modificadores_json,
            'hora_pedido', p.created_at
        )
    ) AS tickets_agrupados
FROM items_pedido ip
JOIN pedidos p ON ip.pedido_id = p.id
JOIN platillos pl ON pl.id = ip.platillo_id
WHERE ip.estado_preparacion = 'PENDIENTE'
GROUP BY p.restaurante_id, pl.estacion_id, pl.nombre;