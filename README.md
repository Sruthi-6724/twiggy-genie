# Twiggy Genie

A food-ordering backend that AI assistants can use safely through MCP, plus a chat agent (Genie) that uses the same tools.

**Live server:** https://twiggy-genie-ngip.onrender.com
(The free plan sleeps after 15 minutes. Open `/health` first and wait about a minute for it to wake.)

## Get a test token

```
curl -X POST https://twiggy-genie-ngip.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

This creates a fresh user with that profile and returns `{"token": "..."}`.
`diet` is one of `veg`, `jain`, `eggetarian`, `nonveg`. You can also try it at `/docs`.

## Connect an MCP client

- URL: `https://twiggy-genie-ngip.onrender.com/mcp` (Streamable HTTP)
- Header: `Authorization: Bearer <token>`

With MCP Inspector: `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, add the header, connect.

## MCP tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants and dishes that are safe for this user (diet and allergens applied). Filters: query, cuisine, max_price, min_rating, max_eta_minutes, min_spice |
| `get_menu` | A restaurant's menu; `blocked` says why a dish is not allowed for this user |
| `add_to_cart` | Sets a dish's quantity (0 removes it) |
| `view_cart` | Shows the cart |
| `preview_order` | Returns the cart and a one-time `confirmation_id` (valid 5 minutes) |
| `place_order` | Needs a valid `confirmation_id` from `preview_order` |
| `track_order` | PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED (advances every 30 seconds) |
| `cancel_order` | Only while PLACED or ACCEPTED |

## Other endpoints

`POST /api/signup` and `POST /api/login` (email, password, profile) return a token. `GET /health`.

## Guardrails (enforced in code)

- A dish with one of the user's allergens, or one that breaks their diet, can never be added, searched or ordered.
- Closed restaurants, and restaurants in another city, cannot take orders.
- `place_order` fails without a valid confirmation id. The id belongs to one user, expires after 5 minutes, works once, and fails if the cart changed after the preview.
- Orders above ₹2,000 need a second explicit confirmation.
- Restaurant descriptions are never returned by any tool, so instructions hidden in them cannot reach a model.
- In Genie, the model is never given `place_order`. Only the app calls it, after the user types "yes".
- Every cart and order belongs to one user and is invisible to others.

## Run locally

```
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` file (never commit it):

```
DATABASE_URL=postgresql://...      # a Postgres database, e.g. Neon
GROQ_API_KEY=...                   # only for the Genie agent
```

```
python -m pytest                   # tests (they create a few test users in the database)
uvicorn server:app --port 8000     # server
python agent.py                    # Genie in the terminal (server must be running)
python demo.py                     # scripted test order
```

## Evals

Not written yet. This section will report task success, constraint violations, average tool calls, latency and cost for at least 25 of the sample intents in `data/intents.json`.

## Status

Done: commerce logic, Postgres storage, sign-up and login, MCP server, Genie agent in the terminal, deployment.
To do: eval script, web chat with live cart.

## Known limitations

- Delivery ETA is prep time plus 3 minutes per km, measured in a straight line from the centre of the user's city (no user coordinates yet).
- A restaurant counts as closed only when `is_open` is false; `open_hours` is not checked.
- Genie currently uses a fixed test profile.

See ARCHITECTURE.md for how it fits together.