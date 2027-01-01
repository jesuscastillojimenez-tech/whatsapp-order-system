# CocinaEnOrden: WhatsApp orders, from chat to kitchen

AI reads the WhatsApp chats of a food business, turns them into orders and shows them live to the kitchen and to the
people who pack and deliver. I designed it from scratch, and it is used every working day.

![Packing screen with made-up orders](docs/img/packing-screen.png)
<sub>Illustration drawn from the screen's code, with made-up people, places and orders.</sub>

## The problem

Orders were copied by hand from WhatsApp during the lunch rush. People write the way people write: "two of the chicken,
one without rice, same place as always".

## The solution

The system reads each chat, matches it with today's menu, calculates the price in the database and updates the screens by
itself. It asks a person only when something is unclear.

## The result

- **More than 1,800 orders** in its first 33 working days, with up to 87 in one day.
- **About two thirds less** daily AI cost, with a similar number of orders.
- **486 automated tests** in the version in use. Many of them describe a real mistake that happened in the kitchen.

**Stack:** Python, FastAPI, Next.js, React, TypeScript, PostgreSQL (Supabase), Gemini and Claude APIs, Docker.

## How it works

```mermaid
flowchart LR
  A[WhatsApp chat] --> B[Evolution API]
  B -- webhook --> C[FastAPI backend]
  C -- "chat + today's menu" --> D[Gemini or Claude]
  D -- "structured order, menu ids only" --> C
  C -- "price and create" --> E[(PostgreSQL)]
  E -- realtime --> F[Next.js screens: today, kitchen tickets, packing]
```

1. The backend waits until the customer stops typing and reads the whole chat as one message.
2. The model returns a typed order that can only use ids from today's menu.
3. The database checks the order, calculates the price and saves it in one transaction.
4. The screens update by themselves. Anything doubtful is saved with a "please check" note.

## Decisions worth reading

| Decision | Why | Where |
| --- | --- | --- |
| The AI reads, the database does the math | A model never sets a price or a total | `supabase/migrations/06_dominio_fonda.sql`, `backend/app/services/pedidos.py` |
| Missing details are flagged, not invented | A wrong lunch costs more than a question | `backend/app/services/ai_service.py` |
| The menu and the rules are cached between calls | They are about 9 of every 10 input tokens | `backend/app/services/ai_service.py` |
| One model fails, the next one answers | Orders keep coming in during an outage | `_generar` in `ai_service.py` |
| Each business sees only its own rows | Row level security on every table | `supabase/migrations/07_seguridad.sql` |
| Spoken commands on the packing screen | Hands are busy at noon | `frontend/lib/voz.ts` |

## Run the tests

They need no keys: WhatsApp, the database and the AI are replaced with fakes.

```bash
cd backend && pip install -r requirements.txt pytest && python -m pytest -q
cd supabase/pruebas && npm install && npm test   # migrations on an in-memory Postgres
```

## Run it

1. Create a Supabase project and run `supabase/migrations/` in order, then `semilla_fonda_ejemplo.sql`.
2. Copy each `.env.example` (root, `backend/`, `frontend/`) and fill in your own keys.
3. Start WhatsApp with `docker compose up -d`, the backend with `uvicorn app.main:app` and the panel with `npm run dev`.

## Known limits

- Evolution API is not Meta's official client, so the number could be blocked. My
  [AI receptionist](https://github.com/jesuscastillojimenez-tech/ai-receptionist) uses the official Cloud API.
- Message grouping lives in memory, so the backend runs as a single process.

## How I build with Claude Code

I work with Claude Code every day. The project rules live in [`CLAUDE.md`](CLAUDE.md), the design in [`docs/`](docs), and
Claude reaches the database through MCP. I decide what to build, watch it work in the kitchen, and turn each failure into
a test. Many tests in `backend/tests/` describe the real mistake behind them.

Code comments, the design notes and the screens are in Spanish, the language of the people who use the system.

## About this copy

This is the real code as of November 30, 2026, published without its earlier history. The version in use is ahead of it. Customer names, places and phone
numbers were replaced with made-up ones. Copyright Jesús Bryan Castillo Jiménez. Shared so you can read and evaluate it;
ask me before using it in a product.
