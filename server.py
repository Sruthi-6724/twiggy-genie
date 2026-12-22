import contextlib
from fastapi import FastAPI, HTTPException
from mcp.server.fastmcp import Context, FastMCP
import core

mcp = FastMCP("twiggy", stateless_http=True, host="0.0.0.0")

def who(ctx: Context) -> str:
    auth = ctx.request_context.request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer ").strip()
    if token not in core.USERS: raise ValueError("missing or invalid bearer token")
    return token

@mcp.tool()
def search_restaurants(ctx: Context, query: str | None = None, cuisine: str | None = None, max_price: int | None = None,
                       min_rating: float = 0, max_eta_minutes: int | None = None, min_spice: int = 0) -> list[dict]:
    """Find open restaurants and dishes that are safe for this user. Diet and allergens are
    already applied. query is ONLY part of a dish or restaurant name (e.g. 'biryani'), else omit it.
    cuisine is one of: South Indian, North Indian, Chinese, Biryani, Street Food, Healthy, Seafood,
    Desserts, else omit it. For 'spicy' use min_spice=3. An empty list means nothing matches:
    do not repeat the same search."""
    return core.search(who(ctx), query, cuisine, max_price, min_rating, max_eta_minutes, min_spice)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> list[dict]:
    """Menu of one restaurant; 'blocked' says why a dish is not allowed."""
    return core.menu(who(ctx), restaurant_id)

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> dict:
    """Set a dish's quantity in the cart (0 removes it)."""
    return core.add_to_cart(who(ctx), dish_id, quantity)

@mcp.tool()
def view_cart(ctx: Context) -> dict:
    """Show the cart."""
    return core.view_cart(who(ctx))

@mcp.tool()
def preview_order(ctx: Context) -> dict:
    """Preview the order. Show it to the user and wait for their yes."""
    return core.preview(who(ctx))

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, confirm_high_value: bool = False) -> dict:
    """Place a previewed order, only after the user says yes."""
    return core.place(who(ctx), confirmation_id, confirm_high_value)

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> dict:
    """Order status."""
    return core.track(who(ctx), order_id)

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> dict:
    """Cancel an order that is not yet being prepared."""
    return core.cancel(who(ctx), order_id)

@contextlib.asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield

app = FastAPI(lifespan=lifespan)

@app.post("/api/eval/token")
def eval_token(profile: dict):
    try: return {"token": core.create_user(profile)}
    except ValueError as e: raise HTTPException(422, str(e))

app.mount("/", mcp.streamable_http_app())   # serves /mcp