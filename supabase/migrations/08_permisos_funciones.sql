-- 08. PERMISOS DE FUNCIONES: cierra lo que marcó el advisor de seguridad de Supabase.
-- Idempotente: REVOKE/GRANT se pueden correr varias veces.

-- 1. auth_restaurante_id: la usan las políticas RLS, así que el personal (authenticated) la necesita.
-- Un usuario anónimo no tiene perfil y solo obtendría NULL; aun así no tiene por qué llamarla.
-- Al quitar PUBLIC hay que dar el permiso explícito a quien sí lo usa.
REVOKE EXECUTE ON FUNCTION auth_restaurante_id() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION auth_restaurante_id() TO authenticated, service_role;

-- 2. actualizar_estado_pedido: es función de trigger. Postgres no revisa EXECUTE al disparar
-- un trigger, así que nadie necesita llamarla directo por /rest/v1/rpc.
REVOKE EXECUTE ON FUNCTION actualizar_estado_pedido() FROM PUBLIC, anon, authenticated, service_role;
