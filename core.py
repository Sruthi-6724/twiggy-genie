"""Business rules. Guardrails live here, so no LLM can talk its way past them."""
import hashlib, hmac, json, math, secrets, time
from pathlib import Path
import psycopg.errors
import db

DATA = Path(__file__).parent / "data"
def load(name): return {x["id"]: x for x in json.loads((DATA / name).read_text(encoding="utf-8"))}
RESTAURANTS, DISHES = load("restaurants.json"), load("dishes.json")
# No address yet, so assume the user is at the centre of their city's restaurants.
CENTRES = {}
for c in {r["city"] for r in RESTAURANTS.values()}:
    rs = [r for r in RESTAURANTS.values() if r["city"] == c]
    CENTRES[c.lower()] = (sum(r["lat"] for r in rs) / len(rs), sum(r["lng"] for r in rs) / len(rs))
DIETS = ("veg", "jain", "eggetarian", "nonveg")
sha = lambda text: hashlib.sha256(text.encode()).hexdigest()

def clean_profile(p):
    if p.get("diet") not in DIETS: raise ValueError("diet must be veg, jain, eggetarian or nonveg")
    if str(p.get("city", "")).lower() not in CENTRES: raise ValueError("city not served")
    try: budget = int(p.get("budget", 500))
    except (TypeError, ValueError): raise ValueError("budget must be a number")
    allergens = [str(x).strip().lower().replace(" ", "_") for x in p.get("allergens", [])]
    return {"diet": p["diet"], "city": p["city"], "budget": budget, "allergens": allergens,
            "address": str(p.get("address", ""))[:200]}

def hash_password(password):
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()

def password_ok(password, stored):
    salt, _, digest = stored.partition("$")
    test = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
    return hmac.compare_digest(test, digest)

def new_token(user_id):
    token = secrets.token_urlsafe(24)
    db.run("INSERT INTO tokens (token_hash, user_id) VALUES (%s, %s)", (sha(token), user_id))
    return token   # only a hash is stored

def create_user(profile):
    """Quick test user without a password (used by /api/eval/token)."""
    row = db.one("INSERT INTO users (profile) VALUES (%s::jsonb) RETURNING id",
                 (json.dumps(clean_profile(profile)),))
    return new_token(row["id"])

def signup(email, password, profile):
    email = str(email).strip().lower()
    if "@" not in email or len(password) < 8: raise ValueError("need a valid email and a password of 8+ characters")
    try:
        row = db.one("INSERT INTO users (email, password_hash, profile) VALUES (%s, %s, %s::jsonb) RETURNING id",
                     (email, hash_password(password), json.dumps(clean_profile(profile))))
    except psycopg.errors.UniqueViolation:
        raise ValueError("email already registered")
    return new_token(row["id"])

def login(email, password):
    row = db.one("SELECT id, password_hash FROM users WHERE email=%s", (str(email).strip().lower(),))
    if not row or not row["password_hash"] or not password_ok(password, row["password_hash"]):
        raise ValueError("wrong email or password")
    return new_token(row["id"])

def me(token):
    """The user's id and profile, or an error if the token is unknown."""
    row = db.one("SELECT u.id, u.profile FROM tokens t JOIN users u ON u.id = t.user_id WHERE t.token_hash=%s",
                 (sha(token),))
    if not row: raise ValueError("missing or invalid bearer token")
    return {"id": row["id"], **row["profile"]}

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

def search(token, query=None, cuisine=None, max_price=None, min_rating=0, max_eta=None, min_spice=0, veg_only=False, max_spice=None):
    user, found = me(token), {}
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
                or (veg_only and d["veg_type"] != "veg")
                or (max_spice is not None and d["spice_level"] > max_spice)
                or (max_price is not None and d["price"] > max_price)
                or (max_eta is not None and eta(user, d) > max_eta)):
            continue
        g = found.setdefault(r["id"], {"restaurant_id": r["id"], "name": r["name"], "rating": r["rating"], "dishes": []})
        if len(g["dishes"]) < 4: g["dishes"].append(info(user, d))
    return sorted(found.values(), key=lambda g: -g["rating"])[:6]   # never returns descriptions

def menu(token, restaurant_id):
    user = me(token)
    return [{**info(user, d), "blocked": violation(user, d)}
            for d in DISHES.values() if d["restaurant_id"] == restaurant_id]

def check(token, dish_id):
    user, d = me(token), DISHES.get(dish_id)
    if not d: raise ValueError("unknown dish")
    r = RESTAURANTS[d["restaurant_id"]]
    if not r["is_open"]: raise ValueError("restaurant is closed")
    if r["city"].lower() != user["city"].lower(): raise ValueError("restaurant is in another city")
    why = violation(user, d)
    if why: raise ValueError(why)
    return d

def add_to_cart(token, dish_id, quantity):
    """Sets the quantity; 0 removes the dish."""
    user = me(token)
    if quantity <= 0:
        db.run("DELETE FROM carts WHERE user_id=%s AND dish_id=%s", (user["id"], dish_id))
    else:
        d = check(token, dish_id)
        for row in db.run("SELECT dish_id FROM carts WHERE user_id=%s", (user["id"],)):
            if row["dish_id"] != dish_id and DISHES[row["dish_id"]]["restaurant_id"] != d["restaurant_id"]:
                raise ValueError("cart has items from another restaurant; remove them first")
        db.run("""INSERT INTO carts (user_id, dish_id, quantity) VALUES (%s, %s, %s)
                  ON CONFLICT (user_id, dish_id) DO UPDATE SET quantity = EXCLUDED.quantity""",
               (user["id"], dish_id, quantity))
    return view_cart(token)

def cart_of(user_id, c=None):
    sql = "SELECT dish_id, quantity FROM carts WHERE user_id=%s ORDER BY dish_id"
    rows = c.execute(sql, (user_id,)).fetchall() if c else db.run(sql, (user_id,))
    items = [{"dish_id": r["dish_id"], "name": DISHES[r["dish_id"]]["name"], "quantity": r["quantity"],
              "amount": r["quantity"] * DISHES[r["dish_id"]]["price"]} for r in rows]
    return {"items": items, "total": sum(x["amount"] for x in items)}

def view_cart(token):
    return cart_of(me(token)["id"])

def preview(token):
    user = me(token)
    cart = cart_of(user["id"])
    if not cart["items"]: raise ValueError("cart is empty")
    for i in cart["items"]: check(token, i["dish_id"])
    cid = secrets.token_urlsafe(12)
    db.run("INSERT INTO confirmations (id, user_id, cart, expires) VALUES (%s, %s, %s, %s)",
           (cid, user["id"], json.dumps(cart, sort_keys=True), time.time() + 300))
    reason = None
    if cart["total"] > 2000: reason = "above ₹2000"
    elif cart["total"] > user["budget"]: reason = f"above your budget of ₹{user['budget']}"
    return {**cart, "confirmation_id": cid, "over_budget": cart["total"] > user["budget"],
            "needs_extra_confirmation": reason is not None, "extra_confirmation_reason": reason}

def place(token, confirmation_id, confirm_high_value=False):
    user = me(token)
    with db.tx() as c:   # any error below rolls everything back, including the delete
        row = c.execute("DELETE FROM confirmations WHERE id=%s AND user_id=%s AND expires>%s RETURNING cart",
                        (confirmation_id, user["id"], time.time())).fetchone()
        if not row: raise ValueError("invalid or expired confirmation id")
        cart = cart_of(user["id"], c)
        if json.dumps(cart, sort_keys=True) != row["cart"]: raise ValueError("cart changed; preview again")
        for i in cart["items"]: check(token, i["dish_id"])
        reason = "above ₹2000" if cart["total"] > 2000 else \
                 f"above your budget of ₹{user['budget']}" if cart["total"] > user["budget"] else None
        if reason and not confirm_high_value:
            raise ValueError(f"order is {reason}: ask the user again, then set confirm_high_value")
        oid = secrets.token_hex(6)
        c.execute("INSERT INTO orders (id, user_id, cart, placed) VALUES (%s, %s, %s::jsonb, %s)",
                  (oid, user["id"], json.dumps(cart), time.time()))
        c.execute("DELETE FROM carts WHERE user_id=%s", (user["id"],))
    return track(token, oid)

def track(token, order_id):
    o = db.one("SELECT * FROM orders WHERE id=%s AND user_id=%s", (order_id, me(token)["id"]))
    if not o: raise ValueError("order not found")
    steps = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    status = "CANCELLED" if o["cancelled"] else steps[min(int((time.time() - o["placed"]) // 30), 4)]
    return {"order_id": order_id, "status": status, "total": o["cart"]["total"]}

def cancel(token, order_id):
    if track(token, order_id)["status"] not in ("PLACED", "ACCEPTED"):
        raise ValueError("too late to cancel")
    db.run("UPDATE orders SET cancelled=TRUE WHERE id=%s", (order_id,))
    return track(token, order_id)

def account(token):
    """The signed-in user's email and profile."""
    user = me(token)
    row = db.one("SELECT email FROM users WHERE id=%s", (user["id"],))
    return {"email": row["email"], "diet": user["diet"], "city": user["city"], "budget": user["budget"],
            "allergens": user["allergens"], "address": user.get("address", "")}

def usual(token):
    """The restaurant the user orders from most (ties: the most recent) and what they last ordered there."""
    user = me(token)
    rows = db.run("SELECT cart FROM orders WHERE user_id=%s AND NOT cancelled ORDER BY placed DESC", (user["id"],))
    rid = lambda cart: DISHES[cart["items"][0]["dish_id"]]["restaurant_id"]
    counts = {}
    for r in rows: counts[rid(r["cart"])] = counts.get(rid(r["cart"]), 0) + 1
    if not counts: return None
    best = max(counts, key=counts.get)   # first maximum = most recently ordered among ties
    last = next(r["cart"] for r in rows if rid(r["cart"]) == best)
    return {"restaurant": RESTAURANTS[best]["name"], "times": counts[best],
            "items": [{"name": i["name"], "quantity": i["quantity"]} for i in last["items"]]}