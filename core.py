import contextlib
from fastapi import FastAPI, HTTPException
from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel
import core, db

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
                       veg_only: bool | None = None) -> SearchResult:
    """Find open restaurants and dishes that are safe for this user. Diet and allergens are
    already applied. query is ONLY part of a dish or restaurant name (e.g. 'biryani'), else omit it.
    cuisine is one of: South Indian, North Indian, Chinese, Biryani, Street Food, Healthy, Seafood,
    Desserts, else omit it. For 'spicy' use min_spice=3. veg_only=true hides egg and meat dishes.
    An empty list means nothing matches: do not repeat the same search."""
    found = core.search(who(ctx), query, cuisine, max_price, min_rating or 0, max_eta_minutes,
                        min_spice or 0, bool(veg_only))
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

app.mount("/", mcp.streamable_http_app())   # serves /mcp