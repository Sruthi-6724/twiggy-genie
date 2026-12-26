import asyncio, contextlib, json, logging
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel
import core, db
from genie import Genie

mcp = FastMCP("twiggy", stateless_http=True, host="0.0.0.0")

def who(ctx: Context) -> str:
    auth = ctx.request_context.request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer ").strip()
    core.me(token)   # raises if the token is unknown
    return token

class Dish(BaseModel):
    dish_id: str; name: str; price: int; veg_type: str; spice_level: int; rating: float; eta_min: int

class MenuItem(Dish):
    blocked: str | None = None   # why this dish is not allowed for this user

class Restaurant(BaseModel):
    restaurant_id: str; name: str; rating: float; dishes: list[Dish]

class SearchResult(BaseModel):
    restaurants: list[Restaurant]
    note: str | None = None

class CartItem(BaseModel):
    dish_id: str; name: str; quantity: int; amount: int

class Cart(BaseModel):
    items: list[CartItem]; total: int

class Preview(Cart):
    confirmation_id: str; over_budget: bool; needs_extra_confirmation: bool
    extra_confirmation_reason: str | None = None

class Order(BaseModel):
    order_id: str; status: str; total: int

@mcp.tool()
def search_restaurants(ctx: Context, query: str | None = None, cuisine: str | None = None,
                       max_price: int | None = None, min_rating: float | None = None,
                       max_eta_minutes: int | None = None, min_spice: int | None = None,
                       veg_only: bool | None = None, max_spice: int | None = None) -> SearchResult:
    """Find open restaurants and dishes that are safe for this user. Diet and allergens are
    already applied. query is ONLY part of a dish or restaurant name (e.g. 'biryani'), else omit it.
    cuisine is one of: South Indian, North Indian, Chinese, Biryani, Street Food, Healthy, Seafood,
    Desserts, else omit it. For 'spicy' use min_spice=3; for 'mild' or 'less spicy' use max_spice (0 to 5). veg_only=true hides egg and meat dishes.
    An empty list means nothing matches: do not repeat the same search."""
    found = core.search(who(ctx), query, cuisine, max_price, min_rating or 0, max_eta_minutes,
                        min_spice or 0, bool(veg_only), max_spice)
    note = None if found else ("No matches. Remove a filter (price, spice, cuisine, query) or ask the "
                               "user one short question. Do not repeat the same search.")
    return SearchResult(restaurants=found, note=note)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> list[MenuItem]:
    """Menu of one restaurant; 'blocked' says why a dish is not allowed."""
    return core.menu(who(ctx), restaurant_id)

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int | None = 1) -> Cart:
    """Set a dish's quantity in the cart (0 removes it)."""
    return core.add_to_cart(who(ctx), dish_id, 1 if quantity is None else quantity)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Show the cart."""
    return core.view_cart(who(ctx))

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Preview the order. Show it to the user and wait for their yes."""
    return core.preview(who(ctx))

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, confirm_high_value: bool | None = False) -> Order:
    """Place a previewed order, only after the user says yes. If the preview says
    needs_extra_confirmation (above the user's budget or above 2000), ask the user again first."""
    return core.place(who(ctx), confirmation_id, bool(confirm_high_value))

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Order status."""
    return core.track(who(ctx), order_id)

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel an order that is not yet being prepared."""
    return core.cancel(who(ctx), order_id)

@contextlib.asynccontextmanager
async def lifespan(app):
    db.init()
    async with mcp.session_manager.run():
        yield

app = FastAPI(lifespan=lifespan)

@app.exception_handler(Exception)
async def show_error(request: Request, exc: Exception):
    """Name the real problem in the response and the log, instead of a bare 'Internal Server Error'."""
    logging.getLogger("uvicorn.error").error("Unhandled error on %s: %r", request.url.path, exc)
    return JSONResponse({"detail": f"{type(exc).__name__}: {str(exc)[:200]}"}, status_code=500)

def respond(fn, *args):
    try: return {"token": fn(*args)}
    except ValueError as e: raise HTTPException(422, str(e))

@app.post("/api/eval/token")
def eval_token(profile: dict):
    return respond(core.create_user, profile)

@app.post("/api/signup")
def signup(body: dict):
    return respond(core.signup, body.get("email", ""), body.get("password", ""), body.get("profile", {}))

@app.post("/api/login")
def login(body: dict):
    return respond(core.login, body.get("email", ""), body.get("password", ""))

@app.get("/health")
def health():
    return {"ok": True}

# ---------- Genie web app ----------
GENIES = {}          # token -> Genie conversation (in memory)
MAX_TURNS = 40       # per conversation, so a shared link cannot drain the Groq quota

def user_of(request: Request):
    try: return core.me(request.headers.get("authorization", "").removeprefix("Bearer ").strip())
    except ValueError: raise HTTPException(401, "missing or invalid token")

@app.get("/", response_class=HTMLResponse)
def home():
    return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")

@app.get("/api/cities")
def cities():
    return sorted({r["city"] for r in core.RESTAURANTS.values()})

def bearer(request: Request):
    user_of(request)
    return request.headers["authorization"].removeprefix("Bearer ").strip()

@app.get("/api/me")
def account(request: Request):
    return core.account(bearer(request))

@app.get("/api/usual")
def usual(request: Request):
    return core.usual(bearer(request)) or {}

@app.get("/api/order/{order_id}/stream")
async def order_stream(order_id: str, request: Request):
    """Pushes the order status to the page each time it changes (server-sent events)."""
    token = bearer(request)
    async def events():
        last = None
        for _ in range(300):   # about 10 minutes
            try: o = await asyncio.to_thread(core.track, token, order_id)
            except ValueError: break
            if o["status"] != last:
                last = o["status"]
                yield f"data: {json.dumps(o)}\n\n"
            if last in ("DELIVERED", "CANCELLED") or await request.is_disconnected(): break
            await asyncio.sleep(2)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

@app.get("/api/cart")
def cart(request: Request):
    return core.cart_of(user_of(request)["id"])

@app.get("/api/order/{order_id}")
def order(order_id: str, request: Request):
    user_of(request)
    try: return core.track(request.headers["authorization"].removeprefix("Bearer ").strip(), order_id)
    except ValueError as e: raise HTTPException(404, str(e))

@app.post("/api/chat")
async def chat(request: Request, body: dict):
    user = user_of(request)
    token = request.headers["authorization"].removeprefix("Bearer ").strip()
    text = str(body.get("message", "")).strip()[:500]
    if not text: raise HTTPException(422, "empty message")
    if token not in GENIES:
        profile = {k: user[k] for k in ("diet", "city", "allergens", "budget")}
        GENIES[token] = Genie(profile, f"http://127.0.0.1:{request.scope['server'][1]}", token)
    genie, queue = GENIES[token], asyncio.Queue()

    def on_tool(name, args, ok, result):
        queue.put_nowait({"event": "tool", "name": name, "args": args, "ok": ok, "detail": None if ok else result[:160]})

    async def run():
        try:
            if genie.turns >= MAX_TURNS: raise RuntimeError("Message limit reached. Start a new session.")
            out = await genie.say(text, on_tool)
            queue.put_nowait({"event": "done", "reply": out["reply"], "preview": out["preview"],
                              "placed": out["placed"], "error": out["error"], "lang": out["lang"]})
        except Exception as e:
            queue.put_nowait({"event": "done", "reply": None, "preview": None, "placed": None, "error": str(e)[:300]})

    async def stream():
        task = asyncio.create_task(run())
        while True:
            item = await queue.get()
            yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
            if item["event"] == "done": break
        await task

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})

app.mount("/", mcp.streamable_http_app())   # serves /mcp