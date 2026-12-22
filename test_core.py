import pytest, core

def user(diet="veg", allergens=("peanut",)):
    return core.create_user({"diet": diet, "allergens": list(allergens), "city": "Bengaluru", "budget": 500})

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
            assert core.violation(core.USERS[t], core.DISHES[d["dish_id"]]) is None

def test_confirmation_rules():
    t = user(); d = dish(lambda d: d["veg_type"] == "veg" and not d["allergens"])
    core.add_to_cart(t, d, 1)
    cid = core.preview(t)["confirmation_id"]
    core.add_to_cart(t, d, 2)
    with pytest.raises(ValueError): core.place(t, cid)       # cart changed
    cid = core.preview(t)["confirmation_id"]
    assert core.place(t, cid)["status"] == "PLACED"
    with pytest.raises(ValueError): core.place(t, cid)       # reuse
