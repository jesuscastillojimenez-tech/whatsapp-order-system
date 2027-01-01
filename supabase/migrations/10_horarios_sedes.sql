-- =====================================================================
-- 10. HORARIO DE ENTREGA POR LUGAR
-- Cada lugar tiene su hora de entrega (bloque) y su orden de salida. Cocina, empaque y "Hoy" agrupan
-- los pedidos por bloque: lugar + hora (la que pidió el cliente o, si no dijo, la del lugar).
-- =====================================================================

ALTER TABLE sedes_entrega ADD COLUMN IF NOT EXISTS hora_entrega TIME;
ALTER TABLE sedes_entrega ADD COLUMN IF NOT EXISTS orden INT;

-- Horarios de la fonda (se pueden cambiar en el panel → Lugares)
UPDATE sedes_entrega SET hora_entrega = '13:15', orden = 1 WHERE hora_entrega IS NULL AND nombre ILIKE 'ACME%';
UPDATE sedes_entrega SET hora_entrega = '14:00', orden = 2 WHERE hora_entrega IS NULL AND nombre ILIKE 'Kiosko%';
UPDATE sedes_entrega SET hora_entrega = '14:00', orden = 3 WHERE hora_entrega IS NULL AND nombre ILIKE 'Gimnasio Cumbre%';
UPDATE sedes_entrega SET hora_entrega = '14:15', orden = 4 WHERE hora_entrega IS NULL AND nombre ILIKE '%Puertas Blancas%';
UPDATE sedes_entrega SET hora_entrega = '14:30', orden = 5 WHERE hora_entrega IS NULL AND nombre ILIKE 'Notar%';
UPDATE sedes_entrega SET hora_entrega = '15:00', orden = 6 WHERE hora_entrega IS NULL AND nombre ILIKE 'LMN%';
