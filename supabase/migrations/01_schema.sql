-- 1. INQUILINOS (Los Negocios)
-- Esta tabla es la más importante. Cada fonda, taquería o restaurante tendrá un ID único aquí.
CREATE TABLE restaurantes (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  nombre VARCHAR NOT NULL,
  modo_operacion VARCHAR DEFAULT 'FLUJO' -- Puede ser 'FLUJO' (continuo) o 'BLOQUE' (ej. para comida corrida)
);

-- 2. USUARIOS Y ROLES
-- Aquí vincularemos quién trabaja en qué restaurante. 
CREATE TABLE perfiles_usuarios (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  user_id UUID NOT NULL, -- Más adelante esto se conectará con el sistema de login
  restaurante_id UUID REFERENCES restaurantes(id) NOT NULL, -- Así sabemos a qué negocio pertenece
  rol VARCHAR NOT NULL -- Puede ser 'ADMIN', 'COCINERO' o 'REPARTIDOR'
);

-- 3. INFRAESTRUCTURA FÍSICA
-- Las estaciones de cocina (ej. Plancha, Freidora, Barra Fría)
CREATE TABLE estaciones (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID REFERENCES restaurantes(id) NOT NULL,
  nombre VARCHAR NOT NULL,
  activa BOOLEAN DEFAULT TRUE
);

-- Las zonas o métodos de entrega (ej. Mostrador, Domicilio, Oficina)
CREATE TABLE sedes_entrega (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID REFERENCES restaurantes(id) NOT NULL,
  nombre VARCHAR NOT NULL
);

-- 4. CATÁLOGO DE ALIMENTOS (Menú)
-- Los platillos o productos que vende el restaurante
CREATE TABLE platillos (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID REFERENCES restaurantes(id) NOT NULL,
  estacion_id UUID REFERENCES estaciones(id) NOT NULL, -- Aquí indicamos a qué estación debe enviarse (ej. a la Plancha)
  nombre VARCHAR NOT NULL,
  precio DECIMAL(10,2) NOT NULL,
  disponible BOOLEAN DEFAULT TRUE
);

-- Grupos de opciones o extras (ej. 'Extras', 'Salsas', 'Bebidas')
CREATE TABLE grupos_modificadores (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID REFERENCES restaurantes(id) NOT NULL,
  nombre VARCHAR NOT NULL
);

-- Los modificadores o ingredientes específicos dentro de cada grupo
CREATE TABLE modificadores (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  grupo_id UUID REFERENCES grupos_modificadores(id) NOT NULL,
  nombre VARCHAR NOT NULL,
  precio_extra DECIMAL(10,2) DEFAULT 0.00
);

-- 5. TRANSACCIONES (Pedidos y Comandas)
-- La cabecera general de la comanda o ticket
CREATE TABLE pedidos (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  restaurante_id UUID REFERENCES restaurantes(id) NOT NULL,
  sede_id UUID REFERENCES sedes_entrega(id) NOT NULL,
  cliente_telefono VARCHAR,
  cliente_nombre VARCHAR,
  estado VARCHAR DEFAULT 'RECIBIDO', -- 'RECIBIDO', 'PREPARANDO', 'EMPACADO', 'EN_CAMINO', 'ENTREGADO'
  metodo_pago VARCHAR,
  total DECIMAL(10,2) NOT NULL,
  hora_entrega_programada TIMESTAMP WITH TIME ZONE, -- Se usa para comida corrida o pedidos anticipados
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW() -- La hora exacta en que entró el pedido (vital para los cronómetros de cocina)
);

-- Los platillos individuales dentro de cada pedido
CREATE TABLE items_pedido (
  id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
  pedido_id UUID REFERENCES pedidos(id) NOT NULL,
  platillo_id UUID REFERENCES platillos(id) NOT NULL,
  cantidad INT NOT NULL DEFAULT 1,
  modificadores_json JSONB, -- Opciones elegidas guardadas de forma flexible (ej. [{"nombre": "Sin Cebolla"}])
  estado_preparacion VARCHAR DEFAULT 'PENDIENTE', -- 'PENDIENTE' o 'LISTO'
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);