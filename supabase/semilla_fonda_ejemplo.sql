-- SEMILLA DE EJEMPLO PARA UNA COCINA ECONÓMICA
-- Crea: estación, sedes, comida corrida con sus tiempos, platillos del día, carta y el menú de HOY.
-- 1. Copia el UUID de tu negocio (tabla restaurantes) y pégalo abajo en v_restaurante_id.
-- 2. Ajusta nombres y precios. 3. Córrelo una sola vez en el SQL Editor de Supabase.

DO $$
DECLARE
  v_restaurante_id UUID := 'PEGA-AQUI-EL-UUID-DEL-NEGOCIO';
  v_estacion UUID;
  v_paquete UUID;
  v_hoy DATE;
BEGIN
  v_hoy := fecha_local(v_restaurante_id);

  INSERT INTO estaciones (restaurante_id, nombre) VALUES (v_restaurante_id, 'Cocina') RETURNING id INTO v_estacion;

  INSERT INTO sedes_entrega (restaurante_id, nombre) VALUES
    (v_restaurante_id, 'Mostrador'),
    (v_restaurante_id, 'Biblioteca'),
    (v_restaurante_id, 'Oficinas centro');

  -- Comida corrida: sopa + arroz + guisado + agua
  INSERT INTO paquetes (restaurante_id, nombre, descripcion, precio)
  VALUES (v_restaurante_id, 'Comida corrida', 'Sopa, arroz, guisado, agua del día y tortillas', 85)
  RETURNING id INTO v_paquete;

  INSERT INTO paquete_tiempos (paquete_id, nombre, categoria, orden, obligatorio) VALUES
    (v_paquete, 'Sopa', 'SOPA', 1, TRUE),
    (v_paquete, 'Arroz', 'ARROZ', 2, FALSE),
    (v_paquete, 'Guisado', 'GUISADO', 3, TRUE),
    (v_paquete, 'Agua', 'BEBIDA_DIA', 4, TRUE);

  -- Platillos que rotan (del_dia = TRUE). vendible_solo = FALSE: solo dentro de la corrida.
  INSERT INTO platillos (restaurante_id, estacion_id, nombre, precio, categoria, del_dia, vendible_solo) VALUES
    (v_restaurante_id, v_estacion, 'Sopa de fideo', 0, 'SOPA', TRUE, FALSE),
    (v_restaurante_id, v_estacion, 'Crema de elote', 0, 'SOPA', TRUE, FALSE),
    (v_restaurante_id, v_estacion, 'Arroz rojo', 0, 'ARROZ', TRUE, FALSE),
    (v_restaurante_id, v_estacion, 'Agua de jamaica', 0, 'BEBIDA_DIA', TRUE, FALSE),
    (v_restaurante_id, v_estacion, 'Mole con pollo', 75, 'GUISADO', TRUE, TRUE),
    (v_restaurante_id, v_estacion, 'Bistec a la mexicana', 75, 'GUISADO', TRUE, TRUE),
    (v_restaurante_id, v_estacion, 'Chiles rellenos', 75, 'GUISADO', TRUE, TRUE);

  -- Carta permanente (del_dia = FALSE)
  INSERT INTO platillos (restaurante_id, estacion_id, nombre, precio, categoria, del_dia) VALUES
    (v_restaurante_id, v_estacion, 'Enchiladas verdes', 70, 'CARTA', FALSE),
    (v_restaurante_id, v_estacion, 'Milanesa con papas', 80, 'CARTA', FALSE),
    (v_restaurante_id, v_estacion, 'Refresco 600 ml', 25, 'BEBIDA', FALSE);

  -- Menú de HOY: todo lo del día, con porciones para los guisados
  INSERT INTO menu_dia (restaurante_id, fecha, platillo_id, porciones_totales)
  SELECT v_restaurante_id, v_hoy, id,
         CASE WHEN categoria = 'GUISADO' THEN 50 ELSE NULL END
  FROM platillos
  WHERE restaurante_id = v_restaurante_id AND del_dia
  ON CONFLICT DO NOTHING;
END $$;
