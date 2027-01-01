-- 1. Agregamos el campo para Evolution API
ALTER TABLE restaurantes ADD COLUMN IF NOT EXISTS evolution_instance VARCHAR UNIQUE;

-- 2. Creamos la función transaccional
CREATE OR REPLACE FUNCTION crear_pedido_transaccional(
    p_restaurante_id UUID,
    p_sede_id UUID,
    p_cliente_telefono VARCHAR,
    p_cliente_nombre VARCHAR,
    p_metodo_pago VARCHAR,
    p_hora_entrega_programada TIMESTAMP WITH TIME ZONE,
    p_items JSONB
) RETURNS UUID AS $$
DECLARE
    v_pedido_id UUID;
    v_total DECIMAL(10,2) := 0;
    v_item jsonb;
    v_platillo RECORD;
    v_modificador jsonb;
    v_mod_record RECORD;
    v_precio_item DECIMAL(10,2);
BEGIN
    -- Validar platillos y calcular total real
    FOR v_item IN SELECT value FROM jsonb_array_elements(p_items)
    LOOP
        -- Buscar platillo asegurando que pertenezca al restaurante y esté disponible
        SELECT * INTO v_platillo FROM platillos 
        WHERE id = (v_item->>'platillo_id')::UUID 
        AND restaurante_id = p_restaurante_id;
        
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Platillo % no pertenece al restaurante', v_item->>'platillo_id';
        END IF;
        
        IF NOT COALESCE(v_platillo.disponible, FALSE) THEN
            RAISE EXCEPTION 'Platillo % no está disponible', v_platillo.nombre;
        END IF;

        v_precio_item := COALESCE(v_platillo.precio, 0);

        -- Calcular extra de modificadores si existen
        IF v_item->'modificadores' IS NOT NULL AND jsonb_typeof(v_item->'modificadores') = 'array' THEN
            FOR v_modificador IN SELECT value FROM jsonb_array_elements(v_item->'modificadores')
            LOOP
                -- Buscar modificador por nombre y restaurante
                SELECT m.* INTO v_mod_record 
                FROM modificadores m
                JOIN grupos_modificadores gm ON m.grupo_id = gm.id
                WHERE m.nombre = v_modificador->>'nombre' 
                AND gm.restaurante_id = p_restaurante_id 
                LIMIT 1;

                IF FOUND THEN
                    v_precio_item := v_precio_item + COALESCE(v_mod_record.precio_extra, 0);
                END IF;
            END LOOP;
        END IF;

        v_total := v_total + (v_precio_item * COALESCE((v_item->>'cantidad')::INT, 1));
    END LOOP;

    -- Insertar el pedido con el total calculado
    INSERT INTO pedidos (
        restaurante_id, 
        sede_id, 
        cliente_telefono, 
        cliente_nombre, 
        estado, 
        metodo_pago, 
        total, 
        hora_entrega_programada
    ) VALUES (
        p_restaurante_id, 
        p_sede_id, 
        p_cliente_telefono, 
        p_cliente_nombre,
        'RECIBIDO', 
        p_metodo_pago, 
        v_total, 
        p_hora_entrega_programada
    ) RETURNING id INTO v_pedido_id;

    -- Insertar los ítems del pedido
    FOR v_item IN SELECT value FROM jsonb_array_elements(p_items)
    LOOP
        INSERT INTO items_pedido (
            pedido_id, 
            platillo_id, 
            cantidad, 
            modificadores_json
        ) VALUES (
            v_pedido_id, 
            (v_item->>'platillo_id')::UUID, 
            COALESCE((v_item->>'cantidad')::INT, 1), 
            jsonb_build_object(
                'notas', v_item->>'notas', 
                'modificadores', v_item->'modificadores'
            )
        );
    END LOOP;

    RETURN v_pedido_id;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;
