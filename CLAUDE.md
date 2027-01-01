# CocinaEnOrden

Sistema de pedidos por WhatsApp para una cocina económica (backend FastAPI, panel Next.js, Evolution API en Docker,
Supabase, Gemini o Claude). Diseño: `docs/0_overview.es.md`, `docs/1_database.es.md`, `docs/2_backend.es.md` y
`docs/3_frontend.es.md`.

## Reglas
- Las llaves (`.env`, `backend/.env`, `frontend/.env.local`) nunca se muestran ni se suben a GitHub.
- Probar el backend con `cd backend && python -m pytest -q -p no:cacheprovider` antes de aplicar cambios.
- El sistema corre en producción en el local: reiniciar solo lo necesario y avisar antes de tumbar pantallas.
