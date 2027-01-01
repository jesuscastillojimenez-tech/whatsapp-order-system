-- 05. SINCRONIZAR EL ESQUEMA CON LO QUE YA USA EL CÓDIGO + TABLAS DE WHATSAPP
-- Todas las sentencias son idempotentes: se pueden correr sobre la base actual sin romperla.

-- 1. Columnas que el código usaba pero no estaban en las migraciones
ALTER TABLE platillos ADD COLUMN IF NOT EXISTS categoria VARCHAR DEFAULT 'CARTA';
-- 'SOPA', 'ARROZ', 'GUISADO', 'GUARNICION', 'BEBIDA', 'POSTRE', 'CARTA', 'EXTRA'

-- 2. Datos generales del negocio
ALTER TABLE restaurantes ADD COLUMN IF NOT EXISTS zona_horaria VARCHAR NOT NULL DEFAULT 'America/Mexico_City';
ALTER TABLE restaurantes ADD COLUMN IF NOT EXISTS telefono VARCHAR;
ALTER TABLE restaurantes ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();

-- Evolution API ya no se usa
ALTER TABLE restaurantes DROP COLUMN IF EXISTS evolution_instance;

-- 3. Cuenta oficial de WhatsApp Cloud API por negocio.
-- Meta envía en cada webhook el phone_number_id: con él sabemos a qué negocio pertenece el mensaje.
-- Solo el backend (service_role) puede leer esta tabla porque guarda el token de acceso.
CREATE TABLE IF NOT EXISTS whatsapp_cuentas (
  restaurante_id UUID PRIMARY KEY REFERENCES restaurantes(id) ON DELETE CASCADE,
  phone_number_id VARCHAR NOT NULL UNIQUE,
  waba_id VARCHAR,
  access_token TEXT, -- NULL = usar WHATSAPP_ACCESS_TOKEN del .env
  activo BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 4. Idempotencia: Meta reintenta webhooks; cada mensaje se procesa una sola vez
CREATE TABLE IF NOT EXISTS whatsapp_mensajes_procesados (
  wa_message_id VARCHAR PRIMARY KEY,
  restaurante_id UUID REFERENCES restaurantes(id) ON DELETE CASCADE,
  recibido_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 5. Memoria de la conversación (antes vivía en RAM y se perdía al reiniciar)
CREATE TABLE IF NOT EXISTS conversaciones (
  restaurante_id UUID NOT NULL REFERENCES restaurantes(id) ON DELETE CASCADE,
  telefono VARCHAR NOT NULL,
  historial JSONB NOT NULL DEFAULT '[]'::jsonb, -- [{"rol": "cliente"|"asistente", "texto": "..."}]
  borrador JSONB,                               -- Pedido propuesto esperando el "sí" del cliente
  updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  PRIMARY KEY (restaurante_id, telefono)
);
