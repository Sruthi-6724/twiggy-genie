"""Business rules. Guardrails live here, so no LLM can talk its way past them."""
import json, math, secrets, time
from pathlib import Path

DATA = Path(__file__).parent / "data"
def load(name): return {x["id"]: x for x in json.loads((DATA / name).read_text(encoding="utf-8"))}
RESTAURANTS, DISHES = load("restaurants.json"), load("dishes.json")
# No address yet, so assume the user is at the centre of their city's restaurants.
CENTRES = {}
for c in {r["city"] for r in RESTAURANTS.values()}:
    rs = [r for r in RESTAURANTS.values() if r["city"] == c]
    CENTRES[c.lower()] = (sum(r["lat"] for r in rs) / len(rs), sum(r["lng"] for r in rs) / len(rs))
USERS, CARTS, CONFIRMS, ORDERS = {}, {}, {}, {}   # in memory for now; Postgres later

def create_user(profile):
    if profile.get("diet") not in ("veg", "jain", "eggetarian", "nonveg"):
        raise ValueError("diet must be veg, jain, eggetarian or nonveg")
    if str(profile.get("city", "")).lower() not in CENTRES:
        raise ValueError("city not served")
    token = secrets.token_urlsafe(24)
    USERS[token], CARTS[token] = profile, {}
    return token

def violation(user, dish):
    """Why this user must not get this dish, or None."""
    has = set(dish["allergens"]) | ({"egg"} if dish["veg_type"] == "egg" else set())
    bad = {x.lower().replace(" ", "_") for x in user.get("allergens", [])} & has
    if bad: return f"contains allergen: {', '.join(sorted(bad))}"
    diet, kind = user["diet"], dish["veg_type"]
    if diet == "jain" and not (dish["jain_friendly"] and kind == "veg"): return "not Jain-friendly"
    if diet == "veg" and kind != "veg": return "not vegetarian"
    if diet == "eggetarian" and kind == "nonveg": return "contains meat"
    return None

def eta(user, dish):   # prep time + straight-line distance at an assumed 3 min/km
    r = RESTAURANTS[dish["restaurant_id"]]
    lat, lng = CENTRES[user["city"].lower()]
    km = 111 * math.hypot(r["lat"] - lat, (r["lng"] - lng) * math.cos(math.radians(lat)))
    return dish["prep_minutes"] + round(3 * km)

def info(user, d):
    return {"dish_id": d["id"], "name": d["name"], "price": d["price"], "veg_type": d["veg_type"],
            "spice_level": d["spice_level"], "rating": d["rating"], "eta_min": eta(user, d)}

FILLER = {"veg", "vegetarian", "vegan", "jain", "nonveg", "non-veg", "spicy", "food", "dish", "indian", "no", "peanut", "peanuts"}

def search(token, query=None, cuisine=None, max_price=None, min_rating=0, max_eta=None, min_spice=0):
    user, found = USERS[token], {}
    # Models often send words like "veg spicy" or cuisine "Indian": ignore what we can't match.
    query = " ".join(w for w in (query or "").lower().split() if w not in FILLER)
    if cuisine and cuisine.lower() not in {r["cuisine"].lower() for r in RESTAURANTS.values()}:
        cuisine = None
    for d in sorted(DISHES.values(), key=lambda d: -d["rating"]):
        r = RESTAURANTS[d["restaurant_id"]]
        if (not r["is_open"] or r["city"].lower() != user["city"].lower() or violation(user, d)
                or (query and query not in (d["name"] + " " + r["name"]).lower())
                or (cuisine and cuisine.lower() != r["cuisine"].lower())
                or r["rating"] < min_rating or d["spice_level"] < min_spice
                or (max_price is not None and d["price"] > max_price)
                or (max_eta is not None and eta(user, d) > max_eta)):
            continue
        g = found.setdefault(r["id"], {"restaurant_id": r["id"], "name": r["name"], "rating": r["rating"], "dishes": []})
        if len(g["dishes"]) < 4: g["dishes"].append(info(user, d))
    return sorted(found.values(), key=lambda g: -g["rating"])[:6]   # never returns descriptions

def menu(token, restaurant_id):
    user = USERS[token]
    return [{**info(user, d), "blocked": violation(user, d)}
            for d in DISHES.values() if d["restaurant_id"] == restaurant_id]

def check(token, dish_id):
    user, d = USERS[token], DISHES.get(dish_id)
    if not d: raise ValueError("unknown dish")
    r = RESTAURANTS[d["restaurant_id"]]
    if not r["is_open"]: raise ValueError("restaurant is closed")
    if r["city"].lower() != user["city"].lower(): raise ValueError("restaurant is in another city")
    why = violation(user, d)
    if why: raise ValueError(why)
    return d

def add_to_cart(token, dish_id, quantity):
    """Sets the quantity; 0 removes the dish."""
    cart = CARTS[token]
    if quantity <= 0:
        cart.pop(dish_id, None)
    else:
        d = check(token, dish_id)
        if any(DISHES[i]["restaurant_id"] != d["restaurant_id"] for i in cart):
            raise ValueError("cart has items from another restaurant; remove them first")
        cart[dish_id] = quantity
    return view_cart(token)

def view_cart(token):
    items = [{"dish_id": i, "name": DISHES[i]["name"], "quantity": q, "amount": q * DISHES[i]["price"]}
             for i, q in CARTS[token].items()]
    return {"items": items, "total": sum(x["amount"] for x in items)}

def preview(token):
    for i in CARTS[token]: check(token, i)
    cart = view_cart(token)
    if not cart["items"]: raise ValueError("cart is empty")
    cid = secrets.token_urlsafe(12)
    CONFIRMS[cid] = {"token": token, "cart": json.dumps(cart, sort_keys=True), "expires": time.time() + 300}
    return {**cart, "confirmation_id": cid,
            "over_budget": cart["total"] > USERS[token].get("budget", 500),
            "needs_extra_confirmation": cart["total"] > 2000}

def place(token, confirmation_id, confirm_high_value=False):
    c = CONFIRMS.get(confirmation_id)
    if not c or c["token"] != token or time.time() > c["expires"]:
        raise ValueError("invalid or expired confirmation id")
    cart = view_cart(token)
    if json.dumps(cart, sort_keys=True) != c["cart"]:
        raise ValueError("cart changed; preview again")
    for i in CARTS[token]: check(token, i)
    if cart["total"] > 2000 and not confirm_high_value:
        raise ValueError("above ₹2000: ask the user again, then set confirm_high_value")
    del CONFIRMS[confirmation_id]   # single use
    oid = secrets.token_hex(6)
    ORDERS[oid] = {"token": token, "cart": cart, "placed": time.time(), "cancelled": False}
    CARTS[token] = {}
    return track(token, oid)

def track(token, order_id):
    o = ORDERS.get(order_id)
    if not o or o["token"] != token: raise ValueError("order not found")
    steps = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    status = "CANCELLED" if o["cancelled"] else steps[min(int((time.time() - o["placed"]) // 30), 4)]
    return {"order_id": order_id, "status": status, "total": o["cart"]["total"]}

def cancel(token, order_id):
    if track(token, order_id)["status"] not in ("PLACED", "ACCEPTED"):
        raise ValueError("too late to cancel")
    ORDERS[order_id]["cancelled"] = True
    return track(token, order_id)