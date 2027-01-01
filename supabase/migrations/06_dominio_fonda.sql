-- 06. DOMINIO DE FONDAS Y COCINAS ECONÓMICAS
-- Menú del día con porciones, comida corrida (paquetes por tiempos), clientes recurrentes,
-- folios diarios, estado de pago y cálculo de precios 100% en la base de datos.

-- =====================================================================
-- 1. CATÁLOGO
-- =====================================================================

-- del_dia = TRUE  -> solo se vende los días que aparece en menu_dia (guisados, sopa del día, agua del día)
-- del_dia = FALSE -> menú a la carta permanente (enchiladas, refrescos...)
ALTER TABLE platillos ADD COLUMN IF NOT EXISTS del_dia BOOLEAN NOT NULL DEFAULT FALSE;
-- vendible_solo = FALSE -> solo se puede pedir dentro de una comida corrida (ej. el arroz)
ALTER TABLE platillos ADD COLUMN IF NOT EXISTS vendible_solo BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE platillos ADD COLUMN IF NOT EXISTS descripcion TEXT;

ALTER TABLE sedes_entrega ADD COLUMN IF NOT EXISTS activa BOOLEAN NOT NULL DEFAULT TRUE;

-- Lo que se cocina cada día y cuántas porciones hay
CREATE TABLE IF NOT EXISTS menu_dia (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID NOT NULL REFERENCES restaurantes(id) ON DELETE CASCADE,
  fecha DATE NOT NULL,
  platillo_id UUID NOT NULL REFERENCES platillos(id) ON DELETE CASCADE,
  porciones_totales INT CHECK (porciones_totales IS NULL OR porciones_totales >= 0), -- NULL = sin límite
  porciones_vendidas INT NOT NULL DEFAULT 0 CHECK (porciones_vendidas >= 0),
  agotado BOOLEAN NOT NULL DEFAULT FALSE, -- "se acabó" manual desde el panel
  UNIQUE (restaurante_id, fecha, platillo_id)
);
CREATE INDEX IF NOT EXISTS idx_menu_dia_fecha ON menu_dia (restaurante_id, fecha);

-- Comida corrida: precio fijo y el cliente elige una opción por cada tiempo
CREATE TABLE IF NOT EXISTS paquetes (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID NOT NULL REFERENCES restaurantes(id) ON DELETE CASCADE,
  nombre VARCHAR NOT NULL,       -- "Comida corrida"
  descripcion TEXT,              -- "Sopa, arroz, guisado, agua y tortillas"
  precio DECIMAL(10,2) NOT NULL CHECK (precio >= 0),
  activo BOOLEAN NOT NULL DEFAULT TRUE
);

-- Las opciones de cada tiempo son los platillos disponibles hoy con esa categoría
CREATE TABLE IF NOT EXISTS paquete_tiempos (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  paquete_id UUID NOT NULL REFERENCES paquetes(id) ON DELETE CASCADE,
  nombre VARCHAR NOT NULL,       -- "Primer tiempo", "Guisado", "Agua"
  categoria VARCHAR NOT NULL,    -- Debe coincidir con platillos.categoria
  orden INT NOT NULL DEFAULT 1,
  obligatorio BOOLEAN NOT NULL DEFAULT TRUE
);

-- =====================================================================
-- 2. CLIENTES Y PEDIDOS
-- =====================================================================

CREATE TABLE IF NOT EXISTS clientes (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID NOT NULL REFERENCES restaurantes(id) ON DELETE CASCADE,
  telefono VARCHAR NOT NULL,
  nombre VARCHAR,
  sede_habitual_id UUID REFERENCES sedes_entrega(id) ON DELETE SET NULL,
  notas TEXT,                    -- "Sin cebolla", "Paga los viernes"
  total_pedidos INT NOT NULL DEFAULT 0,
  ultimo_pedido_at TIMESTAMP WITH TIME ZONE,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  UNIQUE (restaurante_id, telefono)
);

ALTER TABLE pedidos ADD COLUMN IF NOT EXISTS cliente_id UUID REFERENCES clientes(id) ON DELETE SET NULL;
ALTER TABLE pedidos ADD COLUMN IF NOT EXISTS folio INT;                -- Número corto del día: #1, #2...
ALTER TABLE pedidos ADD COLUMN IF NOT EXISTS fecha_operacion DATE;     -- Día del negocio (zona horaria local)
ALTER TABLE pedidos ADD COLUMN IF NOT EXISTS canal VARCHAR NOT NULL DEFAULT 'WHATSAPP'; -- 'WHATSAPP' | 'MOSTRADOR'
ALTER TABLE pedidos ADD COLUMN IF NOT EXISTS estado_pago VARCHAR NOT NULL DEFAULT 'PENDIENTE'; -- 'PENDIENTE' | 'PAGADO'
ALTER TABLE pedidos ADD COLUMN IF NOT EXISTS notas TEXT;
-- Estados: 'RECIBIDO', 'PREPARANDO', 'LISTO', 'EN_CAMINO', 'ENTREGADO', 'CANCELADO'

UPDATE pedidos
SET fecha_operacion = (created_at AT TIME ZONE 'America/Mexico_City')::date
WHERE fecha_operacion IS NULL;

CREATE INDEX IF NOT EXISTS idx_pedidos_dia ON pedidos (restaurante_id, fecha_operacion);

CREATE TABLE IF NOT EXISTS pedido_paquetes (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  pedido_id UUID NOT NULL REFERENCES pedidos(id) ON DELETE CASCADE,
  paquete_id UUID NOT NULL REFERENCES paquetes(id),
  cantidad INT NOT NULL CHECK (cantidad >= 1),
  precio_unitario DECIMAL(10,2) NOT NULL,
  notas TEXT
);

-- Cada componente de una comida corrida es un item más para que la cocina lo vea por platillo
ALTER TABLE items_pedido ADD COLUMN IF NOT EXISTS pedido_paquete_id UUID REFERENCES pedido_paquetes(id) ON DELETE CASCADE;
ALTER TABLE items_pedido ADD COLUMN IF NOT EXISTS precio_unitario DECIMAL(10,2) NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_items_pedido_pedido ON items_pedido (pedido_id);

-- =====================================================================
-- 3. FUNCIONES DE APOYO
-- =====================================================================

-- Fecha de hoy en la zona horaria del negocio
CREATE OR REPLACE FUNCTION fecha_local(p_restaurante_id UUID)
RETURNS DATE
LANGUAGE sql STABLE SET search_path = public AS $$
  SELECT (NOW() AT TIME ZONE COALESCE(
    (SELECT zona_horaria FROM restaurantes WHERE id = p_restaurante_id),
    'America/Mexico_City'
  ))::date;
$$;

-- Un platillo y si se puede vender en la fecha indicada
CREATE OR REPLACE FUNCTION platillo_en_fecha(p_restaurante_id UUID, p_platillo_id UUID, p_fecha DATE)
RETURNS TABLE (
  id UUID, nombre VARCHAR, precio NUMERIC, categoria VARCHAR, del_dia BOOLEAN,
  vendible_solo BOOLEAN, disponible_hoy BOOLEAN, porciones_restantes INT
)
LANGUAGE sql STABLE SET search_path = public AS $$
  SELECT
    pl.id, pl.nombre, pl.precio, pl.categoria, pl.del_dia, pl.vendible_solo,
    COALESCE(pl.disponible, FALSE)
      AND (NOT pl.del_dia OR md.id IS NOT NULL)
      AND NOT COALESCE(md.agotado, FALSE),
    CASE WHEN md.porciones_totales IS NULL THEN NULL
         ELSE md.porciones_totales - md.porciones_vendidas END
  FROM platillos pl
  LEFT JOIN menu_dia md ON md.platillo_id = pl.id AND md.fecha = p_fecha
  WHERE pl.id = p_platillo_id AND pl.restaurante_id = p_restaurante_id;
$$;

-- =====================================================================
-- 4. CATÁLOGO DEL DÍA (lo que la IA puede ofrecer)
-- =====================================================================

CREATE OR REPLACE FUNCTION catalogo_del_dia(p_restaurante_id UUID, p_fecha DATE DEFAULT NULL)
RETURNS JSONB
LANGUAGE sql STABLE SET search_path = public AS $$
WITH f AS (
  SELECT COALESCE(p_fecha, fecha_local(p_restaurante_id)) AS fecha
),
disp AS (
  SELECT
    pl.id, pl.nombre, pl.precio, pl.categoria, pl.del_dia, pl.vendible_solo, pl.descripcion,
    CASE WHEN md.porciones_totales IS NULL THEN NULL
         ELSE md.porciones_totales - md.porciones_vendidas END AS porciones_restantes
  FROM platillos pl
  CROSS JOIN f
  LEFT JOIN menu_dia md ON md.platillo_id = pl.id AND md.fecha = f.fecha
  WHERE pl.restaurante_id = p_restaurante_id
    AND COALESCE(pl.disponible, FALSE)
    AND (NOT pl.del_dia OR md.id IS NOT NULL)
    AND NOT COALESCE(md.agotado, FALSE)
    AND (md.porciones_totales IS NULL OR md.porciones_totales > md.porciones_vendidas)
),
paq AS (
  -- Solo paquetes cuyos tiempos obligatorios tienen al menos una opción hoy
  SELECT pq.*
  FROM paquetes pq
  WHERE pq.restaurante_id = p_restaurante_id
    AND pq.activo
    AND NOT EXISTS (
      SELECT 1 FROM paquete_tiempos t
      WHERE t.paquete_id = pq.id AND t.obligatorio
        AND NOT EXISTS (SELECT 1 FROM disp d WHERE d.categoria = t.categoria)
    )
)
SELECT jsonb_build_object(
  'fecha', (SELECT fecha FROM f),
  'platillos', COALESCE((
    SELECT jsonb_agg(jsonb_build_object(
      'id', d.id, 'nombre', d.nombre, 'precio', d.precio, 'categoria', d.categoria,
      'del_dia', d.del_dia, 'porciones_restantes', d.porciones_restantes, 'descripcion', d.descripcion
    ) ORDER BY d.categoria, d.nombre)
    FROM disp d WHERE d.vendible_solo
  ), '[]'::jsonb),
  'paquetes', COALESCE((
    SELECT jsonb_agg(jsonb_build_object(
      'id', pq.id, 'nombre', pq.nombre, 'precio', pq.precio, 'descripcion', pq.descripcion,
      'tiempos', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object(
          'id', t.id, 'nombre', t.nombre, 'categoria', t.categoria, 'obligatorio', t.obligatorio,
          'opciones', (
            SELECT COALESCE(jsonb_agg(jsonb_build_object(
              'id', d.id, 'nombre', d.nombre, 'porciones_restantes', d.porciones_restantes
            ) ORDER BY d.nombre), '[]'::jsonb)
            FROM disp d WHERE d.categoria = t.categoria
          )
        ) ORDER BY t.orden), '[]'::jsonb)
        FROM paquete_tiempos t WHERE t.paquete_id = pq.id
      )
    ) ORDER BY pq.nombre)
    FROM paq pq
  ), '[]'::jsonb),
  'sedes', COALESCE((
    SELECT jsonb_agg(jsonb_build_object('id', s.id, 'nombre', s.nombre) ORDER BY s.nombre)
    FROM sedes_entrega s
    WHERE s.restaurante_id = p_restaurante_id AND s.activa
  ), '[]'::jsonb),
  'modificadores', COALESCE((
    SELECT jsonb_agg(jsonb_build_object(
      'grupo', g.nombre,
      'opciones', (
        SELECT COALESCE(jsonb_agg(jsonb_build_object('nombre', m.nombre, 'precio_extra', m.precio_extra)), '[]'::jsonb)
        FROM modificadores m WHERE m.grupo_id = g.id
      )
    ))
    FROM grupos_modificadores g WHERE g.restaurante_id = p_restaurante_id
  ), '[]'::jsonb)
);
$$;

-- =====================================================================
-- 5. COTIZAR: valida todo y calcula precios SIN guardar nada.
-- La usa el bot para mostrar el resumen antes del "sí" y la reutiliza crear_pedido_transaccional.
--
-- p_items:    [{"platillo_id": uuid, "cantidad": 1, "notas": "...", "modificadores": [{"nombre": "..."}]}]
-- p_paquetes: [{"paquete_id": uuid, "cantidad": 1, "notas": "...",
--               "selecciones": [{"tiempo_id": uuid, "platillo_id": uuid}]}]
-- =====================================================================

CREATE OR REPLACE FUNCTION cotizar_pedido(
  p_restaurante_id UUID,
  p_items JSONB DEFAULT '[]'::jsonb,
  p_paquetes JSONB DEFAULT '[]'::jsonb,
  p_fecha DATE DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
DECLARE
  v_fecha DATE := COALESCE(p_fecha, fecha_local(p_restaurante_id));
  v_items JSONB := COALESCE(p_items, '[]'::jsonb);
  v_paquetes JSONB := COALESCE(p_paquetes, '[]'::jsonb);
  v_lineas JSONB := '[]'::jsonb;
  v_total NUMERIC(10,2) := 0;
  v_item JSONB;
  v_mod JSONB;
  v_sel JSONB;
  v_pl RECORD;
  v_paq RECORD;
  v_tiempo RECORD;
  v_mod_rec RECORD;
  v_cantidad INT;
  v_precio NUMERIC(10,2);
  v_mods JSONB;
  v_selecciones JSONB;
  v_platillo_id UUID;
  v_opciones INT;
BEGIN
  IF jsonb_array_length(v_items) + jsonb_array_length(v_paquetes) = 0 THEN
    RAISE EXCEPTION 'El pedido no tiene platillos';
  END IF;

  -- Platillos sueltos (a la carta, bebidas, guisado solo...)
  FOR v_item IN SELECT value FROM jsonb_array_elements(v_items)
  LOOP
    v_cantidad := COALESCE((v_item->>'cantidad')::INT, 1);
    IF v_cantidad < 1 OR v_cantidad > 50 THEN
      RAISE EXCEPTION 'Cantidad inválida: %', v_cantidad;
    END IF;

    SELECT * INTO v_pl FROM platillo_en_fecha(p_restaurante_id, (v_item->>'platillo_id')::UUID, v_fecha);
    IF NOT FOUND THEN
      RAISE EXCEPTION 'Ese platillo no existe en el menú';
    END IF;
    IF NOT v_pl.disponible_hoy THEN
      RAISE EXCEPTION 'Hoy no tenemos %', v_pl.nombre;
    END IF;
    IF NOT v_pl.vendible_solo THEN
      RAISE EXCEPTION '% solo se vende dentro de la comida corrida', v_pl.nombre;
    END IF;
    IF v_pl.porciones_restantes IS NOT NULL AND v_pl.porciones_restantes < v_cantidad THEN
      RAISE EXCEPTION 'Solo quedan % porciones de %', GREATEST(v_pl.porciones_restantes, 0), v_pl.nombre;
    END IF;

    v_precio := COALESCE(v_pl.precio, 0);
    v_mods := '[]'::jsonb;
    IF jsonb_typeof(v_item->'modificadores') = 'array' THEN
      FOR v_mod IN SELECT value FROM jsonb_array_elements(v_item->'modificadores')
      LOOP
        SELECT m.nombre, m.precio_extra INTO v_mod_rec
        FROM modificadores m
        JOIN grupos_modificadores gm ON m.grupo_id = gm.id
        WHERE lower(m.nombre) = lower(COALESCE(v_mod->>'nombre', v_mod #>> '{}'))
          AND gm.restaurante_id = p_restaurante_id
        LIMIT 1;
        IF FOUND THEN
          v_precio := v_precio + COALESCE(v_mod_rec.precio_extra, 0);
          v_mods := v_mods || jsonb_build_object('nombre', v_mod_rec.nombre, 'precio_extra', v_mod_rec.precio_extra);
        END IF;
      END LOOP;
    END IF;

    v_total := v_total + v_precio * v_cantidad;
    v_lineas := v_lineas || jsonb_build_object(
      'tipo', 'PLATILLO',
      'platillo_id', v_pl.id,
      'nombre', v_pl.nombre,
      'del_dia', v_pl.del_dia,
      'cantidad', v_cantidad,
      'precio_unitario', v_precio,
      'subtotal', v_precio * v_cantidad,
      'notas', NULLIF(v_item->>'notas', ''),
      'modificadores', v_mods
    );
  END LOOP;

  -- Comidas corridas
  FOR v_item IN SELECT value FROM jsonb_array_elements(v_paquetes)
  LOOP
    v_cantidad := COALESCE((v_item->>'cantidad')::INT, 1);
    IF v_cantidad < 1 OR v_cantidad > 50 THEN
      RAISE EXCEPTION 'Cantidad inválida: %', v_cantidad;
    END IF;

    SELECT * INTO v_paq FROM paquetes
    WHERE id = (v_item->>'paquete_id')::UUID AND restaurante_id = p_restaurante_id AND activo;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'Ese paquete no está disponible';
    END IF;

    v_selecciones := '[]'::jsonb;
    FOR v_tiempo IN SELECT * FROM paquete_tiempos WHERE paquete_id = v_paq.id ORDER BY orden
    LOOP
      -- ¿Qué eligió el cliente para este tiempo?
      v_platillo_id := NULL;
      IF jsonb_typeof(v_item->'selecciones') = 'array' THEN
        SELECT (s->>'platillo_id')::UUID INTO v_platillo_id
        FROM jsonb_array_elements(v_item->'selecciones') s
        WHERE s->>'tiempo_id' = v_tiempo.id::text
        LIMIT 1;
      END IF;

      -- Si no eligió y hoy solo hay una opción (ej. el agua del día), se asigna sola
      IF v_platillo_id IS NULL THEN
        SELECT COUNT(*), MIN(pl.id::text)::UUID INTO v_opciones, v_platillo_id
        FROM platillos pl
        WHERE pl.restaurante_id = p_restaurante_id AND pl.categoria = v_tiempo.categoria
          AND (SELECT x.disponible_hoy AND COALESCE(x.porciones_restantes, 1) > 0
               FROM platillo_en_fecha(p_restaurante_id, pl.id, v_fecha) x);
        IF v_opciones <> 1 THEN
          v_platillo_id := NULL;
        END IF;
      END IF;

      IF v_platillo_id IS NULL THEN
        IF v_tiempo.obligatorio THEN
          RAISE EXCEPTION 'Falta elegir % para %', lower(v_tiempo.nombre), v_paq.nombre;
        END IF;
        CONTINUE;
      END IF;

      SELECT * INTO v_pl FROM platillo_en_fecha(p_restaurante_id, v_platillo_id, v_fecha);
      IF NOT FOUND OR v_pl.categoria IS DISTINCT FROM v_tiempo.categoria THEN
        RAISE EXCEPTION 'Esa opción no corresponde a % de %', lower(v_tiempo.nombre), v_paq.nombre;
      END IF;
      IF NOT v_pl.disponible_hoy THEN
        RAISE EXCEPTION 'Hoy no tenemos %', v_pl.nombre;
      END IF;
      IF v_pl.porciones_restantes IS NOT NULL AND v_pl.porciones_restantes < v_cantidad THEN
        RAISE EXCEPTION 'Solo quedan % porciones de %', GREATEST(v_pl.porciones_restantes, 0), v_pl.nombre;
      END IF;

      v_selecciones := v_selecciones || jsonb_build_object(
        'tiempo_id', v_tiempo.id,
        'tiempo', v_tiempo.nombre,
        'platillo_id', v_pl.id,
        'nombre', v_pl.nombre,
        'del_dia', v_pl.del_dia
      );
    END LOOP;

    v_total := v_total + v_paq.precio * v_cantidad;
    v_lineas := v_lineas || jsonb_build_object(
      'tipo', 'PAQUETE',
      'paquete_id', v_paq.id,
      'nombre', v_paq.nombre,
      'cantidad', v_cantidad,
      'precio_unitario', v_paq.precio,
      'subtotal', v_paq.precio * v_cantidad,
      'notas', NULLIF(v_item->>'notas', ''),
      'selecciones', v_selecciones
    );
  END LOOP;

  RETURN jsonb_build_object('fecha', v_fecha, 'total', v_total, 'lineas', v_lineas);
END;
$$;

-- =====================================================================
-- 6. CREAR PEDIDO (transaccional): cotiza, descuenta porciones, registra al cliente,
-- asigna folio del día e inserta todo. Si algo falla no se guarda nada.
-- =====================================================================

DROP FUNCTION IF EXISTS crear_pedido_transaccional(UUID, UUID, VARCHAR, VARCHAR, VARCHAR, TIMESTAMP WITH TIME ZONE, JSONB);

CREATE OR REPLACE FUNCTION crear_pedido_transaccional(
  p_restaurante_id UUID,
  p_sede_id UUID,
  p_cliente_telefono VARCHAR,
  p_cliente_nombre VARCHAR,
  p_metodo_pago VARCHAR,
  p_hora_entrega_programada TIMESTAMP WITH TIME ZONE,
  p_items JSONB DEFAULT '[]'::jsonb,
  p_paquetes JSONB DEFAULT '[]'::jsonb,
  p_canal VARCHAR DEFAULT 'WHATSAPP',
  p_notas TEXT DEFAULT NULL
) RETURNS JSONB
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
  v_fecha DATE := fecha_local(p_restaurante_id);
  v_cotizacion JSONB;
  v_linea JSONB;
  v_sel JSONB;
  v_demanda RECORD;
  v_cliente_id UUID;
  v_folio INT;
  v_pedido_id UUID;
  v_pedido_paquete_id UUID;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM sedes_entrega WHERE id = p_sede_id AND restaurante_id = p_restaurante_id) THEN
    RAISE EXCEPTION 'El punto de entrega no pertenece a este negocio';
  END IF;

  -- Un pedido a la vez por negocio: evita vender porciones de más y folios repetidos
  PERFORM pg_advisory_xact_lock(hashtextextended(p_restaurante_id::text, 0));

  v_cotizacion := cotizar_pedido(p_restaurante_id, p_items, p_paquetes, v_fecha);

  -- Descontar porciones de los platillos del día (sueltos + dentro de comidas corridas)
  FOR v_demanda IN
    SELECT d.platillo_id, d.nombre, SUM(d.cantidad) AS cantidad
    FROM (
      SELECT (l->>'platillo_id')::UUID AS platillo_id, l->>'nombre' AS nombre, (l->>'cantidad')::INT AS cantidad
      FROM jsonb_array_elements(v_cotizacion->'lineas') l
      WHERE l->>'tipo' = 'PLATILLO' AND (l->>'del_dia')::BOOLEAN
      UNION ALL
      SELECT (s->>'platillo_id')::UUID, s->>'nombre', (l->>'cantidad')::INT
      FROM jsonb_array_elements(v_cotizacion->'lineas') l
      CROSS JOIN LATERAL jsonb_array_elements(l->'selecciones') s
      WHERE l->>'tipo' = 'PAQUETE' AND (s->>'del_dia')::BOOLEAN
    ) d
    GROUP BY d.platillo_id, d.nombre
  LOOP
    UPDATE menu_dia
    SET porciones_vendidas = porciones_vendidas + v_demanda.cantidad
    WHERE restaurante_id = p_restaurante_id
      AND fecha = v_fecha
      AND platillo_id = v_demanda.platillo_id
      AND (porciones_totales IS NULL OR porciones_vendidas + v_demanda.cantidad <= porciones_totales);
    IF NOT FOUND THEN
      RAISE EXCEPTION 'Ya no alcanzan las porciones de %', v_demanda.nombre;
    END IF;
  END LOOP;

  -- Cliente recurrente
  IF NULLIF(trim(p_cliente_telefono), '') IS NOT NULL THEN
    INSERT INTO clientes (restaurante_id, telefono, nombre, sede_habitual_id, total_pedidos, ultimo_pedido_at)
    VALUES (p_restaurante_id, trim(p_cliente_telefono), NULLIF(trim(p_cliente_nombre), ''), p_sede_id, 1, NOW())
    ON CONFLICT (restaurante_id, telefono) DO UPDATE
      SET nombre = COALESCE(EXCLUDED.nombre, clientes.nombre),
          sede_habitual_id = EXCLUDED.sede_habitual_id,
          total_pedidos = clientes.total_pedidos + 1,
          ultimo_pedido_at = NOW()
    RETURNING id INTO v_cliente_id;
  END IF;

  SELECT COALESCE(MAX(folio), 0) + 1 INTO v_folio
  FROM pedidos WHERE restaurante_id = p_restaurante_id AND fecha_operacion = v_fecha;

  INSERT INTO pedidos (
    restaurante_id, sede_id, cliente_id, cliente_telefono, cliente_nombre, estado,
    metodo_pago, total, hora_entrega_programada, folio, fecha_operacion, canal, notas
  ) VALUES (
    p_restaurante_id, p_sede_id, v_cliente_id, p_cliente_telefono, p_cliente_nombre, 'RECIBIDO',
    COALESCE(p_metodo_pago, 'Efectivo'), (v_cotizacion->>'total')::NUMERIC, p_hora_entrega_programada,
    v_folio, v_fecha, COALESCE(p_canal, 'WHATSAPP'), p_notas
  ) RETURNING id INTO v_pedido_id;

  FOR v_linea IN SELECT value FROM jsonb_array_elements(v_cotizacion->'lineas')
  LOOP
    IF v_linea->>'tipo' = 'PLATILLO' THEN
      INSERT INTO items_pedido (pedido_id, platillo_id, cantidad, precio_unitario, modificadores_json)
      VALUES (
        v_pedido_id,
        (v_linea->>'platillo_id')::UUID,
        (v_linea->>'cantidad')::INT,
        (v_linea->>'precio_unitario')::NUMERIC,
        jsonb_build_object('notas', v_linea->>'notas', 'modificadores', v_linea->'modificadores')
      );
    ELSE
      INSERT INTO pedido_paquetes (pedido_id, paquete_id, cantidad, precio_unitario, notas)
      VALUES (
        v_pedido_id,
        (v_linea->>'paquete_id')::UUID,
        (v_linea->>'cantidad')::INT,
        (v_linea->>'precio_unitario')::NUMERIC,
        v_linea->>'notas'
      ) RETURNING id INTO v_pedido_paquete_id;

      FOR v_sel IN SELECT value FROM jsonb_array_elements(v_linea->'selecciones')
      LOOP
        INSERT INTO items_pedido (pedido_id, pedido_paquete_id, platillo_id, cantidad, precio_unitario, modificadores_json)
        VALUES (
          v_pedido_id,
          v_pedido_paquete_id,
          (v_sel->>'platillo_id')::UUID,
          (v_linea->>'cantidad')::INT,
          0,
          jsonb_build_object('notas', v_linea->>'notas', 'modificadores', '[]'::jsonb, 'paquete', v_linea->>'nombre')
        );
      END LOOP;
    END IF;
  END LOOP;

  RETURN jsonb_build_object(
    'pedido_id', v_pedido_id,
    'folio', v_folio,
    'total', (v_cotizacion->>'total')::NUMERIC,
    'lineas', v_cotizacion->'lineas'
  );
END;
$$;

-- =====================================================================
-- 7. ESTADO AUTOMÁTICO: cuando cocina marca platillos como LISTO, el pedido avanza solo
-- =====================================================================

CREATE OR REPLACE FUNCTION actualizar_estado_pedido()
RETURNS TRIGGER
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
  v_total INT;
  v_listos INT;
BEGIN
  SELECT COUNT(*), COUNT(*) FILTER (WHERE estado_preparacion = 'LISTO')
  INTO v_total, v_listos
  FROM items_pedido WHERE pedido_id = NEW.pedido_id;

  UPDATE pedidos
  SET estado = CASE
    WHEN v_listos = v_total THEN 'LISTO'
    WHEN v_listos > 0 THEN 'PREPARANDO'
    ELSE 'RECIBIDO'
  END
  WHERE id = NEW.pedido_id
    AND estado IN ('RECIBIDO', 'PREPARANDO', 'LISTO');

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_items_estado_pedido ON items_pedido;
CREATE TRIGGER trg_items_estado_pedido
AFTER UPDATE OF estado_preparacion ON items_pedido
FOR EACH ROW
WHEN (OLD.estado_preparacion IS DISTINCT FROM NEW.estado_preparacion)
EXECUTE FUNCTION actualizar_estado_pedido();

-- =====================================================================
-- 8. VISTA KDS: ahora con folio, hora de entrega y comida corrida; ordenada por urgencia
-- =====================================================================

DROP VIEW IF EXISTS vista_kds_estaciones;
CREATE VIEW vista_kds_estaciones WITH (security_invoker = true) AS
SELECT
    p.restaurante_id,
    pl.estacion_id,
    pl.id AS platillo_id,
    pl.nombre AS platillo,
    SUM(ip.cantidad) AS cantidad_total,
    MIN(COALESCE(p.hora_entrega_programada, p.created_at)) AS primera_entrega,
    jsonb_agg(
        jsonb_build_object(
            'item_id', ip.id,
            'pedido_id', p.id,
            'folio', p.folio,
            'cliente', p.cliente_nombre,
            'cantidad_individual', ip.cantidad,
            'notas', ip.modificadores_json,
            'hora_pedido', p.created_at,
            'hora_entrega', p.hora_entrega_programada
        )
        ORDER BY COALESCE(p.hora_entrega_programada, p.created_at)
    ) AS tickets_agrupados
FROM items_pedido ip
JOIN pedidos p ON ip.pedido_id = p.id
JOIN platillos pl ON pl.id = ip.platillo_id
WHERE ip.estado_preparacion = 'PENDIENTE'
  AND p.estado NOT IN ('CANCELADO', 'ENTREGADO')
GROUP BY p.restaurante_id, pl.estacion_id, pl.id, pl.nombre;

-- =====================================================================
-- 9. SEGUIMIENTO PÚBLICO DEL CLIENTE (sin teléfonos ni datos de otros pedidos)
-- =====================================================================

CREATE OR REPLACE FUNCTION obtener_seguimiento(p_pedido_id UUID)
RETURNS JSONB
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT jsonb_build_object(
    'folio', p.folio,
    'estado', p.estado,
    'total', p.total,
    'estado_pago', p.estado_pago,
    'hora_entrega_programada', p.hora_entrega_programada,
    'sede', s.nombre,
    'negocio', r.nombre,
    'paquetes', COALESCE((
      SELECT jsonb_agg(jsonb_build_object(
        'cantidad', pp.cantidad,
        'nombre', pq.nombre,
        'detalle', (
          SELECT COALESCE(jsonb_agg(pl.nombre), '[]'::jsonb)
          FROM items_pedido ip JOIN platillos pl ON pl.id = ip.platillo_id
          WHERE ip.pedido_paquete_id = pp.id
        )
      ))
      FROM pedido_paquetes pp JOIN paquetes pq ON pq.id = pp.paquete_id
      WHERE pp.pedido_id = p.id
    ), '[]'::jsonb),
    'items', COALESCE((
      SELECT jsonb_agg(jsonb_build_object('cantidad', ip.cantidad, 'nombre', pl.nombre))
      FROM items_pedido ip JOIN platillos pl ON pl.id = ip.platillo_id
      WHERE ip.pedido_id = p.id AND ip.pedido_paquete_id IS NULL
    ), '[]'::jsonb)
  )
  FROM pedidos p
  JOIN sedes_entrega s ON s.id = p.sede_id
  JOIN restaurantes r ON r.id = p.restaurante_id
  WHERE p.id = p_pedido_id;
$$;
