-- =====================================================================
-- 11. FICHA DE COSTUMBRE POR CLIENTE
-- Lo que el cliente acostumbra (lugar, hora, sopa/consomé, arroz/espagueti/frijoles, "lo de siempre"), deducido por
-- la IA de sus pláticas de días anteriores una vez al día. La dueña la ve y la corrige en el panel (Hoy → 📋):
-- su corrección (costumbre_duena) manda sobre lo deducido (costumbre).
-- Forma de ambas: {"lugar", "lugar_sede_id", "hora", "sopa", "arroz", "lo_de_siempre", "nombre", "evidencia": [...],
--                  "dias_leidos"}; en costumbre_duena solo van los campos que corrigió.
-- Idempotente: se puede correr más de una vez. Los permisos ya los da "Aislamiento por negocio" (07_seguridad.sql).
-- =====================================================================

ALTER TABLE clientes ADD COLUMN IF NOT EXISTS costumbre JSONB;
ALTER TABLE clientes ADD COLUMN IF NOT EXISTS costumbre_al TIMESTAMP WITH TIME ZONE;
ALTER TABLE clientes ADD COLUMN IF NOT EXISTS costumbre_duena JSONB;

-- Que el panel y el backend vean las columnas nuevas sin esperar
NOTIFY pgrst, 'reload schema';
