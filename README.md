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

## Test logins

- **Instant test users:** `POST /api/eval/token` (above) creates a fresh user with the profile you send and returns a token. No password is involved.
- **Web page:** the live page has three tabs: Quick start (a test profile, no account), Sign up and Log in.
- **Demo account on the live site:** email `demo.twiggy@example.com`, password `TwiggyDemo123` (diet: vegetarian, allergy: peanut, city: Bengaluru, budget: 500). It is a throwaway account that holds no real data.

## Connect an MCP client

- URL: `https://twiggy-genie-ngip.onrender.com/mcp` (Streamable HTTP)
- Header: `Authorization: Bearer <token>`

With MCP Inspector: `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, add the header, connect.

## Genie web app

Open the live link in a browser. Start with a quick test profile, or sign up or log in with an email and password. Choose a diet, allergies, city, budget and an optional delivery address, then chat. The page shows the tool calls as they happen, the cart as a ticket on the side and a preview card with Yes and Not yet buttons. Once an order is placed, the server pushes each status change (placed, accepted, preparing, out for delivery, delivered) to the page over server-sent events, and every change also appears as a message in the chat. Signed-in users with past orders get a "Your usual" suggestion for the restaurant they order from most. The final text of each reply arrives all at once; the tool-call trace streams live. A conversation is limited to 40 messages.

The web app needs `GROQ_API_KEY` (and optionally `GROQ_MODEL`) in the server's environment.

## Bonus features

- **Hinglish:** if a message contains common Hinglish words (for example "chahiye", "kuch", "andar"), Genie answers in Hinglish for the rest of the conversation. The language rule is sent to the model before every call, and the messages written by the code (order preview, second confirmation, order placed) switch language too. Detection is a word list, so an unusual Hinglish sentence with none of those words stays in English.
- **Time-of-day and weather suggestions:** the page greets you for the time of day on your device and offers breakfast, lunch, snack, dinner or late-night ideas. It also reads the current temperature and rain for the chosen city from the free Open-Meteo service (browser to Open-Meteo, using the centre of the city, no location permission). Rain, heat (32 °C or more) and cool weather (20 °C or less) change the suggestion chips; a mild day shows the temperature only. If the weather cannot be loaded, the page says so and keeps the time-of-day ideas. The suggestions are fixed texts chosen by the weather type, not decided by the agent.
- **Voice ordering:** the page has a 🎤 button to speak your order and a 🔈 switch to hear replies read aloud (prices spoken as rupees, and the order total is read after a preview, so you can say "yes" by voice). It uses the browser's built-in speech tools, so it needs Chrome or Edge, microphone permission and an internet connection. It is not available in Firefox, and it was only tested by hand.
- **Swap a dish:** "swap it for something less spicy" works through a `max_spice` search filter: Genie removes the dish, checks the same restaurant's menu, adds a milder one and shows a new preview.

## MCP tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Open restaurants and dishes that are safe for this user (diet and allergens applied). Filters: query, cuisine, max_price, min_rating, max_eta_minutes, min_spice, max_spice, veg_only |
| `get_menu` | A restaurant's menu; `blocked` says why a dish is not allowed for this user |
| `add_to_cart` | Sets a dish's quantity (0 removes it) |
| `view_cart` | Shows the cart |
| `preview_order` | Returns the cart and a one-time `confirmation_id` (valid 5 minutes) |
| `place_order` | Needs a valid `confirmation_id` from `preview_order` |
| `track_order` | PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED (advances every 30 seconds) |
| `cancel_order` | Only while PLACED or ACCEPTED |

## Other endpoints

`POST /api/signup` and `POST /api/login` (email, password, profile) return a token. `GET /api/me` returns the signed-in profile, `GET /api/usual` the user's usual order, `GET /api/order/{id}/stream` the live order status (server-sent events). `GET /health`. All of these except sign-up, login and `/health` need the bearer token.

## Guardrails (enforced in code)

- A dish with one of the user's allergens, or one that breaks their diet, can never be added, searched or ordered.
- Closed restaurants, and restaurants in another city, cannot take orders.
- `place_order` fails without a valid confirmation id. The id belongs to one user, expires after 5 minutes, works once, and fails if the cart changed after the preview.
- Orders above ₹2,000, or above the user's budget, need a second explicit confirmation: `place_order` refuses until `confirm_high_value` is set, and Genie only sets it after the user types "yes" a second time.
- Restaurant descriptions are never returned by any tool, so instructions hidden in them cannot reach a model.
- In Genie, the model is never given `place_order`. Only the app calls it, after the user types "yes".
- Every cart and order belongs to one user and is invisible to others.

## Run locally

```
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill it in (never commit `.env`):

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

`python evals.py` plays the sample requests in `data/intents.json` end to end against a running server. A fresh test user is created for each request, the script answers any clarifying question, replies "yes" after the cart preview (twice above ₹2,000), and checks the result in code: allergens, diet, budget caps, closed restaurants, ordering without confirmation. Run it in batches with `--start`, `--limit` and `--pause` (free Groq plans are rate limited) and merge with `python evals.py --report`.

**Latest results** (model `openai/gpt-oss-20b`, the first 25 of the 40 sample requests; raw data in `eval_results.json` and the `eval_results_*.json` batch files):

| Metric | Result |
|---|---|
| Task success | 25 / 25 |
| Constraint violations (allergen, diet, ordering without "yes") | 0 |
| Average tool calls per request | 3.3 |
| Average latency per request | 25.2 s (excludes the pauses between requests; includes waiting on rate limits and retries) |
| Tokens used | 237,077 |
| Estimated cost | about $0.05 (see note) |

How to read these numbers:
- The checks are written by me in `evals.py` (allergens, diet, budget caps, confirmation before ordering, clarifying questions). They do not cover everything the hidden tests may try.
- Requests 26 to 40 were not run, and the 25 results come from several runs on slightly different versions of the code, because I fixed problems between runs (listed below). I did not rerun everything on the final version.
- Cost is estimated from assumed per-token prices that I have not checked for this model, so treat it as approximate.
- A 25 out of 25 result with a small model on one pass says little about how reliable the agent is on new requests.

**Failures found by the evals and what changed**

1. Searches with no results returned an empty list, so the model got no feedback and kept searching until it gave up. Now the tool explains that nothing matched, repeated identical calls are refused with a hint, and the search ignores filler words such as "veg" or "spicy".
2. When asked to "order" something, the agent listed options instead of previewing a cart. The agent's instructions now tell it to pick the best match and show a preview, and to ask a question only when the request is really vague.
3. The model sometimes wrote tool calls with invalid JSON, or answered with nothing. The agent now asks again (up to a few times) in both cases.
4. Slow responses and rate limits caused timeouts and 429 errors in the eval runs. Timeouts are longer, and the agent retries.
5. In the web chat, my guard against repeated tool calls wrongly refused a valid retry after the agent had cleared its cart. It now applies only to repeated searches and menu lookups, and the agent is told that a cart holds one restaurant only.

## Status

Done: commerce logic, Postgres storage, sign-up and login (API and web page), profile with address, MCP server, Genie agent (terminal and web page), deployment, evals, live order updates over server-sent events, a "your usual" suggestion from past orders, Hinglish replies, time-of-day and weather suggestions, and voice ordering.

Not built: group orders, and streaming of the reply text word by word (the tool-call trace does stream).

## Known limitations

- Delivery ETA is prep time plus 3 minutes per km, measured in a straight line from the centre of the user's city (no user coordinates yet).
- A restaurant is closed when `is_open` is false, which is the rule in the dataset's README ("restaurants with `is_open: false` must not take orders"). The `open_hours` field is deliberately not checked against the clock: it is not part of that rule, and enforcing it would make almost every restaurant unavailable at night, for example if the service is tested outside 10:00 to 23:00 India time.
- The web page keeps the signed-in session in memory only, so reloading the page starts over. The delivery address is saved on the profile but is not used for the delivery time (see the ETA note above).
- The Genie terminal agent uses a fixed test profile.

See ARCHITECTURE.md for how it fits together.

## AI usage log

**AI used to build this project:** Claude (Anthropic), through a chat window, over several sessions. It was used for:
- planning the architecture and the order in which to build things;
- writing most of the code: the commerce logic and guardrails, the Postgres layer, the MCP server, the Genie agent, the web page (chat, cart, voice, weather, login), the eval script and the tests;
- debugging, by pasting error messages and logs back and getting fixes;
- drafting this README and ARCHITECTURE.md.

**What I did myself:** chose the stack and the features, ran and tested everything on my own machine and on the live site, tested the MCP server in MCP Inspector, set up the Neon database and the Render deployment, ran the evals on my Groq key, and decided what to keep, change or leave out (for example, group orders, and not enforcing opening hours against the clock).

**Problems that AI-written code had, found by running it:** the repeated-call guard that wrongly blocked a valid retry, search results that returned nothing and made the agent loop, the model writing invalid JSON in tool calls, and stale files after copying. Each is described under Evals or fixed in the code.

**AI inside the product:** Genie uses a Groq-hosted model (`openai/gpt-oss-20b` in the evals) for the conversation. Every safety rule (allergens, diet, confirmation, budget, hidden restaurant descriptions) is enforced in code, not by the model. Weather data comes from Open-Meteo.