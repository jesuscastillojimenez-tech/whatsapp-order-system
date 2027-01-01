-- 09. EVOLUTION API: el bot contesta en el número de la dueña como "dispositivo vinculado" (QR).
-- Idempotente: se puede correr varias veces sin romper nada.
-- whatsapp_cuentas (Cloud API de Meta) ya no se usa; se deja intacta para no borrar datos.

-- 1. Instancia de Evolution por negocio + interruptor del bot + horario de atención.
-- horario.dias usa ISO: 1 = lunes ... 7 = domingo. Las horas son en la zona_horaria del restaurante.
CREATE TABLE IF NOT EXISTS whatsapp_instancias (
  restaurante_id UUID PRIMARY KEY REFERENCES restaurantes(id) ON DELETE CASCADE,
  instancia VARCHAR NOT NULL UNIQUE,
  numero VARCHAR,
  activo BOOLEAN NOT NULL DEFAULT TRUE,
  bot_activo BOOLEAN NOT NULL DEFAULT TRUE,
  horario JSONB NOT NULL DEFAULT '{"dias": [1, 2, 3, 4, 5], "inicio": "09:30", "fin": "19:00"}'::jsonb,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- 2. Cuando la dueña contesta a mano, el bot se calla con ese cliente hasta esta hora
ALTER TABLE conversaciones ADD COLUMN IF NOT EXISTS pausado_hasta TIMESTAMP WITH TIME ZONE;

-- 3. Solo el backend (service_role) la toca: sin políticas = nadie más puede leerla
ALTER TABLE whatsapp_instancias ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON whatsapp_instancias FROM anon, authenticated;
GRANT ALL ON whatsapp_instancias TO service_role;
