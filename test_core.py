import pytest, core, db

db.init()

def user(diet="veg", allergens=("peanut",)):
    return core.create_user({"diet": diet, "allergens": list(allergens), "city": "Bengaluru", "budget": 5000})

def dish(want):
    return next(d["id"] for d in core.DISHES.values()
                if core.RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
                and core.RESTAURANTS[d["restaurant_id"]]["is_open"] and want(d))

@pytest.mark.parametrize("diet,want", [
    ("veg", lambda d: "peanut" in d["allergens"]),
    ("veg", lambda d: d["veg_type"] == "nonveg"),
    ("jain", lambda d: not d["jain_friendly"]),
    ("eggetarian", lambda d: d["veg_type"] == "nonveg")])
def test_blocks(diet, want):
    with pytest.raises(ValueError): core.add_to_cart(user(diet), dish(want), 1)

def test_search_is_safe():
    t = user()
    for group in core.search(t, max_price=300):
        for d in group["dishes"]:
            assert core.violation(core.me(t), core.DISHES[d["dish_id"]]) is None

def test_confirmation_rules():
    t = user(); d = dish(lambda d: d["veg_type"] == "veg" and not d["allergens"])
    core.add_to_cart(t, d, 1)
    cid = core.preview(t)["confirmation_id"]
    core.add_to_cart(t, d, 2)
    with pytest.raises(ValueError): core.place(t, cid)       # cart changed
    cid = core.preview(t)["confirmation_id"]
    assert core.place(t, cid)["status"] == "PLACED"
    with pytest.raises(ValueError): core.place(t, cid)       # reuse

def test_search_ignores_filler_words():
    assert core.search(user(), query="veg spicy", cuisine="Indian", max_price=300, min_spice=3)

def test_signup_login_and_isolation():
    email = f"t{core.secrets.token_hex(4)}@example.com"
    t1 = core.signup(email, "password123", {"diet": "veg", "city": "Bengaluru", "allergens": []})
    with pytest.raises(ValueError): core.signup(email, "password123", {"diet": "veg", "city": "Bengaluru"})
    with pytest.raises(ValueError): core.login(email, "wrong-password")
    t2 = core.login(email, "password123")
    assert core.me(t1)["id"] == core.me(t2)["id"]
    d = dish(lambda d: d["veg_type"] == "veg" and not d["allergens"])
    core.add_to_cart(t1, d, 1)
    order = core.place(t1, core.preview(t1)["confirmation_id"])
    other = user()
    with pytest.raises(ValueError): core.track(other, order["order_id"])   # another user's order
    with pytest.raises(ValueError): core.me("not-a-token")

def test_high_value_needs_second_confirmation():
    t = user(); d = dish(lambda d: d["veg_type"] == "veg" and not d["allergens"] and d["price"] > 100)
    core.add_to_cart(t, d, 2000 // core.DISHES[d]["price"] + 1)
    p = core.preview(t)
    assert p["needs_extra_confirmation"]
    with pytest.raises(ValueError): core.place(t, p["confirmation_id"])
    assert core.place(t, p["confirmation_id"], True)["status"] == "PLACED"   # id survives the refusal

def test_over_budget_needs_second_confirmation():
    t = core.create_user({"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 100})
    d = dish(lambda d: d["veg_type"] == "veg" and not d["allergens"] and d["price"] > 100)
    core.add_to_cart(t, d, 1)
    p = core.preview(t)
    assert p["needs_extra_confirmation"] and "budget" in p["extra_confirmation_reason"]
    with pytest.raises(ValueError): core.place(t, p["confirmation_id"])
    assert core.place(t, p["confirmation_id"], True)["status"] == "PLACED"

def test_veg_only_filter():
    t = core.create_user({"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 5000})
    for g in core.search(t, veg_only=True):
        for d in g["dishes"]: assert core.DISHES[d["dish_id"]]["veg_type"] == "veg"
    assert any(core.DISHES[d["dish_id"]]["veg_type"] != "veg" for g in core.search(t) for d in g["dishes"])

def test_every_dish_fits_the_output_schema():
    import server
    for did, d in core.DISHES.items():
        server.Dish(**core.info({"city": "Bengaluru"}, d))

def test_max_spice_filter():
    t = user()
    found = core.search(t, max_spice=1)
    assert found
    for g in found:
        for d in g["dishes"]: assert d["spice_level"] <= 1

def test_account_and_usual():
    email = f"u{core.secrets.token_hex(4)}@example.com"
    t = core.signup(email, "password123", {"diet": "veg", "city": "Bengaluru", "allergens": [], "budget": 5000,
                                           "address": "12 MG Road"})
    acct = core.account(t)
    assert acct["email"] == email and acct["address"] == "12 MG Road" and acct["city"] == "Bengaluru"
    assert core.usual(t) is None
    d = dish(lambda d: d["veg_type"] == "veg" and not d["allergens"])
    for _ in range(2):
        core.add_to_cart(t, d, 1)
        core.place(t, core.preview(t)["confirmation_id"])
    u = core.usual(t)
    assert u["times"] == 2 and u["items"][0]["quantity"] == 1