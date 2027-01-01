-- 1. FUNCIÓN DE APOYO
-- Devuelve el restaurante_id del usuario autenticado mediante SQL puro
CREATE OR REPLACE FUNCTION auth_restaurante_id() 
RETURNS UUID AS $$
  SELECT restaurante_id 
  FROM perfiles_usuarios 
  WHERE user_id = auth.uid() 
  LIMIT 1;
$$ LANGUAGE sql STABLE SECURITY DEFINER;

-- 2. ACTIVAR LA SEGURIDAD (RLS) EN CADA TABLA
ALTER TABLE restaurantes ENABLE ROW LEVEL SECURITY;
ALTER TABLE perfiles_usuarios ENABLE ROW LEVEL SECURITY;
ALTER TABLE estaciones ENABLE ROW LEVEL SECURITY;
ALTER TABLE sedes_entrega ENABLE ROW LEVEL SECURITY;
ALTER TABLE platillos ENABLE ROW LEVEL SECURITY;
ALTER TABLE grupos_modificadores ENABLE ROW LEVEL SECURITY;
ALTER TABLE modificadores ENABLE ROW LEVEL SECURITY;
ALTER TABLE pedidos ENABLE ROW LEVEL SECURITY;
ALTER TABLE items_pedido ENABLE ROW LEVEL SECURITY;

-- 3. REGLAS DE AISLAMIENTO (POLÍTICAS)

-- Catálogo y Configuración
CREATE POLICY "Aislamiento de Platillos"
ON platillos FOR ALL
USING (restaurante_id = auth_restaurante_id());

CREATE POLICY "Aislamiento de Estaciones"
ON estaciones FOR ALL
USING (restaurante_id = auth_restaurante_id());

CREATE POLICY "Aislamiento de Sedes"
ON sedes_entrega FOR ALL
USING (restaurante_id = auth_restaurante_id());

-- Transacciones (Pedidos)
CREATE POLICY "Aislamiento de Pedidos"
ON pedidos FOR ALL
USING (restaurante_id = auth_restaurante_id());

-- Items de Pedido
CREATE POLICY "Aislamiento de Items de Pedido"
ON items_pedido FOR ALL
USING (
  pedido_id IN (
    SELECT id FROM pedidos WHERE restaurante_id = auth_restaurante_id()
  )
);