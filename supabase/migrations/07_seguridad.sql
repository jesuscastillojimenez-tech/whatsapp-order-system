-- 07. SEGURIDAD: RLS completo, nada para usuarios anónimos y funciones sensibles solo para el backend.
-- Después de correr esta migración, las pantallas de cocina, empaque y panel requieren iniciar sesión.

-- 1. Función de apoyo (con search_path fijo para que no se pueda secuestrar)
CREATE OR REPLACE FUNCTION auth_restaurante_id()
RETURNS UUID
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT restaurante_id
  FROM perfiles_usuarios
  WHERE user_id = auth.uid()
  LIMIT 1;
$$;

-- 2. RLS en todas las tablas
ALTER TABLE restaurantes ENABLE ROW LEVEL SECURITY;
ALTER TABLE perfiles_usuarios ENABLE ROW LEVEL SECURITY;
ALTER TABLE estaciones ENABLE ROW LEVEL SECURITY;
ALTER TABLE sedes_entrega ENABLE ROW LEVEL SECURITY;
ALTER TABLE platillos ENABLE ROW LEVEL SECURITY;
ALTER TABLE grupos_modificadores ENABLE ROW LEVEL SECURITY;
ALTER TABLE modificadores ENABLE ROW LEVEL SECURITY;
ALTER TABLE pedidos ENABLE ROW LEVEL SECURITY;
ALTER TABLE items_pedido ENABLE ROW LEVEL SECURITY;
ALTER TABLE menu_dia ENABLE ROW LEVEL SECURITY;
ALTER TABLE paquetes ENABLE ROW LEVEL SECURITY;
ALTER TABLE paquete_tiempos ENABLE ROW LEVEL SECURITY;
ALTER TABLE clientes ENABLE ROW LEVEL SECURITY;
ALTER TABLE pedido_paquetes ENABLE ROW LEVEL SECURITY;
-- Solo backend (sin políticas = nadie más puede leerlas)
ALTER TABLE whatsapp_cuentas ENABLE ROW LEVEL SECURITY;
ALTER TABLE whatsapp_mensajes_procesados ENABLE ROW LEVEL SECURITY;
ALTER TABLE conversaciones ENABLE ROW LEVEL SECURITY;

-- 3. Políticas (se recrean con WITH CHECK para que tampoco se pueda insertar en otro negocio)
DROP POLICY IF EXISTS "Aislamiento de Platillos" ON platillos;
DROP POLICY IF EXISTS "Aislamiento de Estaciones" ON estaciones;
DROP POLICY IF EXISTS "Aislamiento de Sedes" ON sedes_entrega;
DROP POLICY IF EXISTS "Aislamiento de Pedidos" ON pedidos;
DROP POLICY IF EXISTS "Aislamiento de Items de Pedido" ON items_pedido;

DROP POLICY IF EXISTS "Ver mi negocio" ON restaurantes;
CREATE POLICY "Ver mi negocio" ON restaurantes FOR SELECT TO authenticated
USING (id = auth_restaurante_id());

DROP POLICY IF EXISTS "Ver mi perfil" ON perfiles_usuarios;
CREATE POLICY "Ver mi perfil" ON perfiles_usuarios FOR SELECT TO authenticated
USING (user_id = auth.uid());

DO $$
DECLARE
  v_tabla TEXT;
BEGIN
  FOREACH v_tabla IN ARRAY ARRAY[
    'estaciones', 'sedes_entrega', 'platillos', 'grupos_modificadores',
    'pedidos', 'menu_dia', 'paquetes', 'clientes'
  ]
  LOOP
    EXECUTE format('DROP POLICY IF EXISTS "Aislamiento por negocio" ON %I', v_tabla);
    EXECUTE format(
      'CREATE POLICY "Aislamiento por negocio" ON %I FOR ALL TO authenticated
       USING (restaurante_id = auth_restaurante_id())
       WITH CHECK (restaurante_id = auth_restaurante_id())',
      v_tabla
    );
  END LOOP;
END $$;

DROP POLICY IF EXISTS "Aislamiento por negocio" ON modificadores;
CREATE POLICY "Aislamiento por negocio" ON modificadores FOR ALL TO authenticated
USING (grupo_id IN (SELECT id FROM grupos_modificadores WHERE restaurante_id = auth_restaurante_id()))
WITH CHECK (grupo_id IN (SELECT id FROM grupos_modificadores WHERE restaurante_id = auth_restaurante_id()));

DROP POLICY IF EXISTS "Aislamiento por negocio" ON paquete_tiempos;
CREATE POLICY "Aislamiento por negocio" ON paquete_tiempos FOR ALL TO authenticated
USING (paquete_id IN (SELECT id FROM paquetes WHERE restaurante_id = auth_restaurante_id()))
WITH CHECK (paquete_id IN (SELECT id FROM paquetes WHERE restaurante_id = auth_restaurante_id()));

DROP POLICY IF EXISTS "Aislamiento por negocio" ON items_pedido;
CREATE POLICY "Aislamiento por negocio" ON items_pedido FOR ALL TO authenticated
USING (pedido_id IN (SELECT id FROM pedidos WHERE restaurante_id = auth_restaurante_id()))
WITH CHECK (pedido_id IN (SELECT id FROM pedidos WHERE restaurante_id = auth_restaurante_id()));

DROP POLICY IF EXISTS "Aislamiento por negocio" ON pedido_paquetes;
CREATE POLICY "Aislamiento por negocio" ON pedido_paquetes FOR ALL TO authenticated
USING (pedido_id IN (SELECT id FROM pedidos WHERE restaurante_id = auth_restaurante_id()))
WITH CHECK (pedido_id IN (SELECT id FROM pedidos WHERE restaurante_id = auth_restaurante_id()));

-- 4. Permisos de tablas: el rol anónimo ya no toca nada
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM anon;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO authenticated;
REVOKE ALL ON whatsapp_cuentas, whatsapp_mensajes_procesados, conversaciones FROM authenticated;
GRANT ALL ON ALL TABLES IN SCHEMA public TO service_role;

ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC, anon;

-- 5. Funciones: precios y creación de pedidos solo desde el backend
REVOKE EXECUTE ON FUNCTION crear_pedido_transaccional(UUID, UUID, VARCHAR, VARCHAR, VARCHAR, TIMESTAMP WITH TIME ZONE, JSONB, JSONB, VARCHAR, TEXT) FROM PUBLIC, anon, authenticated;
REVOKE EXECUTE ON FUNCTION cotizar_pedido(UUID, JSONB, JSONB, DATE) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION crear_pedido_transaccional(UUID, UUID, VARCHAR, VARCHAR, VARCHAR, TIMESTAMP WITH TIME ZONE, JSONB, JSONB, VARCHAR, TEXT) TO service_role;
GRANT EXECUTE ON FUNCTION cotizar_pedido(UUID, JSONB, JSONB, DATE) TO service_role;

REVOKE EXECUTE ON FUNCTION catalogo_del_dia(UUID, DATE) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION catalogo_del_dia(UUID, DATE) TO authenticated, service_role;

-- El cliente consulta su pedido por el UUID del link (no adivinable) sin iniciar sesión
GRANT EXECUTE ON FUNCTION obtener_seguimiento(UUID) TO anon, authenticated, service_role;

-- 6. Tiempo real para las pantallas (ignora el error si la tabla ya estaba publicada)
DO $$
DECLARE
  v_tabla TEXT;
BEGIN
  FOREACH v_tabla IN ARRAY ARRAY['pedidos', 'items_pedido', 'platillos', 'menu_dia']
  LOOP
    BEGIN
      EXECUTE format('ALTER PUBLICATION supabase_realtime ADD TABLE %I', v_tabla);
    EXCEPTION WHEN duplicate_object OR undefined_object THEN
      NULL;
    END;
  END LOOP;
END $$;
