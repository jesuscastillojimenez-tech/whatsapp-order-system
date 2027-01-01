import { PGlite } from '@electric-sql/pglite'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

// Uso: cd supabase/pruebas && npm install && npm test
const raiz = process.argv[2] ?? join(import.meta.dirname, '..', '..')
const db = new PGlite()
const leer = f => readFileSync(join(raiz, f), 'utf8')
let fallos = 0
const ok = (cond, msg) => { console.log(`${cond ? 'OK ' : 'FALLA'} ${msg}`); if (!cond) fallos++ }
const esperaError = async (sql, params, patron, msg) => {
  try { await db.query(sql, params); ok(false, `${msg} (no falló)`) }
  catch (e) { ok(patron.test(e.message), `${msg} -> ${e.message}`) }
}

// Simulación mínima de Supabase
await db.exec(`
  CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
  CREATE SCHEMA auth;
  CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
  GRANT USAGE ON SCHEMA auth, public TO anon, authenticated, service_role;
  GRANT EXECUTE ON FUNCTION auth.uid() TO anon, authenticated, service_role;
  CREATE PUBLICATION supabase_realtime;
`)

for (const f of ['01_schema.sql', '02_rls.sql', '03_kds_vista.sql', '04_multitenant_atomic.sql']) await db.exec(leer(`supabase/migrations/${f}`))
// Estado "viejo": permisos abiertos como en el doc original y un pedido previo
await db.exec(`GRANT ALL ON ALL TABLES IN SCHEMA public TO anon, authenticated, service_role;`)
for (const f of ['05_sincronizar_esquema.sql', '06_dominio_fonda.sql', '07_seguridad.sql', '09_evolution.sql']) {
  await db.exec(leer(`supabase/migrations/${f}`)); console.log('aplicada', f)
}
// Idempotencia: correr de nuevo no debe fallar
for (const f of ['05_sincronizar_esquema.sql', '06_dominio_fonda.sql', '07_seguridad.sql', '09_evolution.sql']) await db.exec(leer(`supabase/migrations/${f}`))
ok(true, 'migraciones se pueden correr dos veces')

const { rows: [{ id: R }] } = await db.query(`INSERT INTO restaurantes (nombre) VALUES ('Cocina Tía') RETURNING id`)
const { rows: [{ id: R2 }] } = await db.query(`INSERT INTO restaurantes (nombre) VALUES ('Otra fonda') RETURNING id`)
await db.exec(leer('supabase/semilla_fonda_ejemplo.sql').replace('PEGA-AQUI-EL-UUID-DEL-NEGOCIO', R))

const id = async (tabla, nombre) => (await db.query(`SELECT id FROM ${tabla} WHERE nombre = $1`, [nombre])).rows[0].id
const mole = await id('platillos', 'Mole con pollo')
const bistec = await id('platillos', 'Bistec a la mexicana')
const fideo = await id('platillos', 'Sopa de fideo')
const refresco = await id('platillos', 'Refresco 600 ml')
const arroz = await id('platillos', 'Arroz rojo')
const paquete = await id('paquetes', 'Comida corrida')
const tSopa = (await db.query(`SELECT id FROM paquete_tiempos WHERE categoria='SOPA'`)).rows[0].id
const tGuisado = (await db.query(`SELECT id FROM paquete_tiempos WHERE categoria='GUISADO'`)).rows[0].id
const biblioteca = await id('sedes_entrega', 'Biblioteca')
const estacion = await id('estaciones', 'Cocina')

// Catálogo
const cat = (await db.query(`SELECT catalogo_del_dia($1) AS c`, [R])).rows[0].c
ok(cat.paquetes.length === 1, 'catálogo trae la comida corrida')
ok(!cat.platillos.some(p => p.nombre === 'Sopa de fideo'), 'sopa (solo en corrida) no se vende suelta')
ok(cat.platillos.some(p => p.nombre === 'Mole con pollo' && p.porciones_restantes === 50), 'mole con 50 porciones')
ok(cat.paquetes[0].tiempos.find(t => t.categoria === 'SOPA').opciones.length === 2, 'tiempo sopa con 2 opciones')
ok((await db.query(`SELECT catalogo_del_dia($1) AS c`, [R2])).rows[0].c.platillos.length === 0, 'otro negocio no ve este menú')

// Cotizar: agua (única opción) y arroz (opcional, única opción) se asignan solos
const items = JSON.stringify([{ platillo_id: refresco, cantidad: 1, modificadores: [] }])
const paqs = sel => JSON.stringify([{ paquete_id: paquete, cantidad: 2, notas: 'sin cebolla', selecciones: sel }])
const cot = (await db.query(`SELECT cotizar_pedido($1, $2::jsonb, $3::jsonb) AS c`, [R, items,
  paqs([{ tiempo_id: tSopa, platillo_id: fideo }, { tiempo_id: tGuisado, platillo_id: mole }])])).rows[0].c
ok(Number(cot.total) === 195, `total 2x85 + 25 = 195 (dio ${cot.total})`)
const sels = cot.lineas.find(l => l.tipo === 'PAQUETE').selecciones.map(s => s.nombre)
ok(sels.includes('Agua de jamaica') && sels.includes('Arroz rojo'), `auto-asigna agua y arroz: ${sels.join(', ')}`)

await esperaError(`SELECT cotizar_pedido($1, '[]'::jsonb, $2::jsonb)`, [R, paqs([{ tiempo_id: tSopa, platillo_id: fideo }])], /Falta elegir guisado/, 'corrida sin guisado')
await esperaError(`SELECT cotizar_pedido($1, $2::jsonb, '[]'::jsonb)`, [R, JSON.stringify([{ platillo_id: fideo, cantidad: 1 }])], /solo se vende dentro/, 'sopa suelta')
await esperaError(`SELECT cotizar_pedido($1, $2::jsonb, '[]'::jsonb)`, [R2, items], /no existe/, 'platillo de otro negocio')
await esperaError(`SELECT cotizar_pedido($1, $2::jsonb, '[]'::jsonb)`, [R, JSON.stringify([{ platillo_id: refresco, cantidad: -3 }])], /Cantidad inválida/, 'cantidad negativa')

// Crear pedidos
const crear = (paq, sede = biblioteca) => db.query(
  `SELECT crear_pedido_transaccional($1, $2, '5215511111111', 'Ana', NULL, NULL, $3::jsonb, $4::jsonb) AS p`,
  [R, sede, items, paq])
const p1 = (await crear(paqs([{ tiempo_id: tSopa, platillo_id: fideo }, { tiempo_id: tGuisado, platillo_id: mole }]))).rows[0].p
const p2 = (await crear(paqs([{ tiempo_id: tSopa, platillo_id: fideo }, { tiempo_id: tGuisado, platillo_id: bistec }]))).rows[0].p
ok(p1.folio === 1 && p2.folio === 2, `folios 1 y 2 (dio ${p1.folio}, ${p2.folio})`)
const vendidas = (await db.query(`SELECT porciones_vendidas v FROM menu_dia WHERE platillo_id = $1`, [mole])).rows[0].v
ok(vendidas === 2, `mole: 2 porciones vendidas (dio ${vendidas})`)
const cli = (await db.query(`SELECT total_pedidos, sede_habitual_id FROM clientes WHERE telefono='5215511111111'`)).rows[0]
ok(cli.total_pedidos === 2 && cli.sede_habitual_id === biblioteca, 'cliente recurrente registrado')
const nItems = (await db.query(`SELECT count(*)::int n FROM items_pedido WHERE pedido_id = $1`, [p1.pedido_id])).rows[0].n
ok(nItems === 5, `pedido 1: refresco + 4 componentes de corrida (dio ${nItems})`)

await db.query(`UPDATE menu_dia SET porciones_totales = 3 WHERE platillo_id = $1`, [mole])
await esperaError(`SELECT crear_pedido_transaccional($1, $2, '1', 'X', NULL, NULL, '[]'::jsonb, $3::jsonb)`,
  [R, biblioteca, paqs([{ tiempo_id: tSopa, platillo_id: fideo }, { tiempo_id: tGuisado, platillo_id: mole }])],
  /Solo quedan 1 porciones/, 'no vende más porciones de las que hay')
const { rows: [{ id: sedeAjena }] } = await db.query(`INSERT INTO sedes_entrega (restaurante_id, nombre) VALUES ($1, 'Ajena') RETURNING id`, [R2])
await esperaError(`SELECT crear_pedido_transaccional($1, $2, '1', 'X', NULL, NULL, $3::jsonb, '[]'::jsonb)`, [R, sedeAjena, items], /punto de entrega/, 'sede de otro negocio')

// Trigger de estado
await db.query(`UPDATE items_pedido SET estado_preparacion='LISTO' WHERE id = (SELECT id FROM items_pedido WHERE pedido_id=$1 LIMIT 1)`, [p1.pedido_id])
ok((await db.query(`SELECT estado FROM pedidos WHERE id=$1`, [p1.pedido_id])).rows[0].estado === 'PREPARANDO', 'un item listo -> PREPARANDO')
await db.query(`UPDATE items_pedido SET estado_preparacion='LISTO' WHERE pedido_id=$1`, [p1.pedido_id])
ok((await db.query(`SELECT estado FROM pedidos WHERE id=$1`, [p1.pedido_id])).rows[0].estado === 'LISTO', 'todo listo -> LISTO')

// KDS
const kds = (await db.query(`SELECT platillo, cantidad_total FROM vista_kds_estaciones ORDER BY platillo`)).rows
ok(kds.some(k => k.platillo === 'Bistec a la mexicana' && Number(k.cantidad_total) === 2), 'KDS agrupa bistec x2')

// WhatsApp (Evolution)
await db.query(`INSERT INTO whatsapp_instancias (restaurante_id, instancia) VALUES ($1, 'cocina_prueba')`, [R])
const inst = (await db.query(`SELECT bot_activo, horario FROM whatsapp_instancias WHERE restaurante_id = $1`, [R])).rows[0]
ok(inst.bot_activo === true && inst.horario.inicio === '09:30' && inst.horario.fin === '19:00' && inst.horario.dias.join() === '1,2,3,4,5', 'instancia con horario L-V 9:30-19:00 por defecto')
await db.query(`INSERT INTO conversaciones (restaurante_id, telefono, pausado_hasta) VALUES ($1, '5215511111111', NOW())`, [R])
ok(true, 'conversaciones acepta pausado_hasta')

// Seguridad
const uid = '11111111-1111-1111-1111-111111111111'
const uidOtro = '22222222-2222-2222-2222-222222222222'
await db.query(`INSERT INTO perfiles_usuarios (user_id, restaurante_id, rol) VALUES ($1, $2, 'ADMIN'), ($3, $4, 'ADMIN')`, [uid, R, uidOtro, R2])

await db.exec(`SET ROLE anon`)
await esperaError(`SELECT * FROM pedidos`, [], /permission denied/, 'anon no puede leer pedidos')
await esperaError(`SELECT crear_pedido_transaccional($1, $2, '1', 'X', NULL, NULL, $3::jsonb, '[]'::jsonb)`, [R, biblioteca, items], /permission denied/, 'anon no puede crear pedidos')
const seg = (await db.query(`SELECT obtener_seguimiento($1) s`, [p1.pedido_id])).rows[0].s
ok(seg.folio === 1 && seg.paquetes.length === 1 && !('cliente_telefono' in seg), 'anon ve su seguimiento sin teléfono')
await db.exec(`RESET ROLE`)

await db.exec(`SET ROLE authenticated; SELECT set_config('request.jwt.claim.sub', '${uid}', false)`)
ok((await db.query(`SELECT count(*)::int n FROM pedidos`)).rows[0].n === 2, 'admin ve sus 2 pedidos')
await esperaError(`SELECT * FROM conversaciones`, [], /permission denied/, 'personal no lee conversaciones')
await esperaError(`SELECT * FROM whatsapp_instancias`, [], /permission denied/, 'personal no lee la instancia de WhatsApp')
await esperaError(`SELECT cotizar_pedido($1, $2::jsonb, '[]'::jsonb)`, [R, items], /permission denied/, 'personal no llama cotizar directo')
await db.query(`UPDATE menu_dia SET agotado = true WHERE platillo_id = $1`, [bistec])
await db.exec(`SELECT set_config('request.jwt.claim.sub', '${uidOtro}', false)`)
ok((await db.query(`SELECT count(*)::int n FROM pedidos`)).rows[0].n === 0, 'otro negocio no ve pedidos ajenos')
await esperaError(`INSERT INTO platillos (restaurante_id, estacion_id, nombre, precio) VALUES ($1, $2, 'X', 1)`, [R, estacion], /row-level security|violates/, 'no puede insertar en otro negocio')
await db.exec(`RESET ROLE`)

const cat2 = (await db.query(`SELECT catalogo_del_dia($1) AS c`, [R])).rows[0].c
ok(!cat2.platillos.some(p => p.nombre === 'Bistec a la mexicana'), 'bistec agotado ya no se ofrece')
const opcGuisado = cat2.paquetes[0].tiempos.find(t => t.categoria === 'GUISADO').opciones.map(o => o.nombre).sort()
ok(cat2.platillos.some(p => p.nombre === 'Mole con pollo' && p.porciones_restantes === 1), 'mole sigue con 1 porción restante')
ok(JSON.stringify(opcGuisado) === JSON.stringify(['Chiles rellenos', 'Mole con pollo']), `opciones de guisado sin el agotado: ${opcGuisado}`)

console.log(fallos === 0 ? '\nTODO OK' : `\n${fallos} FALLAS`)
process.exit(fallos ? 1 : 0)
