import pytest

from midway_assistant.shop_model import (
    estimate_marginals,
    limited_offers,
    purchase_plan,
    shop_weights,
)


def recipe(*parts, fee=0, scroll=None):
    result = {
        "scrollCost": fee,
        "components": [{"id": item, "quantity": count} for item, count in parts],
    }
    if scroll is not None:
        result["id"] = scroll
    return result


def item(cost, *recipes, offer=False, **properties):
    return {"cost": cost, "recipes": recipes, "requiresOffer": offer, **properties}


SHOP_RULES = {
    "upgrade": 12,
    "affordableAuto": 0.04,
    "affordableManual": 0.2,
    "seen": 0.5,
    "skipped": 0.05,
    "antique": 0.1,
    "antiqueUpgrade": 0.75,
    "recipe": 0,
    "craft": 8,
    "lowCost": 0.02,
    "lowCostPct": 20,
    "limitedDiscount": 20,
    "limitedGoldPct": 150,
    "lateRound": 4,
    "lateMin": 1200,
    "limitedSlotWeights": {"equipment": 65, "souvenir": 15, "shard": 15, "augment_tool": 5},
}


def data(items, *, normal=(), antique=(), limited=()):
    return {
        "items": items,
        "shopRules": SHOP_RULES,
        "heroes": {"hero": {"normal": normal, "antique": antique}},
        "stages": [{"shopMaxCost": cost} for cost in (1000, 2000, 3000, 3000)],
        "limited": limited,
    }


def test_trident_uses_alternate_recipe_and_held_scroll():
    catalog = data(
        {
            "item_dc_trident": item(
                7000,
                recipe(("kaya", 1), ("sange", 1), ("yasha", 1), fee=1000),
                recipe(("kaya_sange", 1), ("yasha", 1), fee=1000),
                recipe(("sange_yasha", 1), ("kaya", 1), fee=1000),
                recipe(("yasha_kaya", 1), ("sange", 1), fee=1000),
                offer=True,
            ),
            "kaya": item(2000),
            "sange": item(2000),
            "yasha": item(2000),
            "sange_yasha": item(4000),
        }
    )
    held = {"sange_yasha": 1, "item_recipe_dc_trident": 1}
    plan = purchase_plan(catalog, "item_dc_trident", held)

    assert plan.total_cost == 2000
    assert plan.purchases == {"kaya": 1}
    assert plan.used_inventory == held
    assert plan.scrolls == {}


def test_power_treads_chooses_the_held_attribute_component():
    catalog = data(
        {
            "item_power_treads": item(
                1400,
                recipe(("boots", 1), ("gloves", 1), ("belt", 1)),
                recipe(("boots", 1), ("gloves", 1), ("robe", 1)),
                recipe(("boots", 1), ("gloves", 1), ("band", 1)),
                offer=True,
            ),
            "boots": item(500),
            "gloves": item(450),
            "belt": item(450),
            "robe": item(450),
            "band": item(450),
        }
    )

    plan = purchase_plan(catalog, "item_power_treads", {"robe": 1})

    assert plan.total_cost == 950
    assert plan.purchases == {"boots": 1, "gloves": 1}
    assert plan.used_inventory == {"robe": 1}


def test_armlet_resolves_an_explicit_recipe_scroll():
    catalog = data(
        {
            "item_armlet": item(
                2500,
                recipe(("helm", 1), ("gloves", 1), ("blades", 1), fee=625, scroll="armlet_scroll"),
                offer=True,
            ),
            "helm": item(975),
            "gloves": item(450),
            "blades": item(450),
        }
    )

    without_scroll = purchase_plan(catalog, "item_armlet", {"helm": 1})
    with_scroll = purchase_plan(catalog, "item_armlet", {"helm": 1, "armlet_scroll": 1})

    assert without_scroll.total_cost == 1525
    assert without_scroll.scrolls == {"armlet_scroll": 1}
    assert with_scroll.total_cost == 900
    assert with_scroll.used_inventory == {"helm": 1, "armlet_scroll": 1}


def test_shared_inventory_is_allocated_across_branches():
    catalog = data(
        {
            "target": item(500, recipe(("left", 1), ("right", 1)), offer=True),
            "left": item(200, recipe(("shared", 1)), recipe(("backup", 1)), offer=True),
            "right": item(200, recipe(("shared", 2)), offer=True),
            "shared": item(100),
            "backup": item(30),
        }
    )
    held = {"shared": 2}

    plan = purchase_plan(catalog, "target", held)

    assert plan.total_cost == 30
    assert plan.purchases == {"backup": 1}
    assert plan.used_inventory == {"shared": 2}
    assert held == {"shared": 2}


def test_missing_descendant_requires_an_offer():
    catalog = data(
        {
            "target": item(500, recipe(("locked", 1), ("common", 1)), offer=True),
            "locked": item(150, offer=True),
            "common": item(50),
        }
    )

    blocked = purchase_plan(catalog, "target", {})
    offered = purchase_plan(catalog, "target", {}, available={"locked": 120})

    assert blocked.total_cost is None
    assert blocked.required_offers == blocked.missing == {"locked": 1}
    assert offered.total_cost == 170
    assert offered.required_offers == {"locked": 1}
    assert offered.missing == {}


def test_fixed_skipped_seen_and_unaffordable_weights():
    catalog = data(
        {
            "fixed": item(900),
            "skipped": item(300),
            "seen": item(500),
            "costly": item(900),
            "antique": item(900),
            "later": item(1200),
        },
        normal=("fixed", "skipped", "seen", "costly", "later"),
        antique=("antique",),
    )

    weights = shop_weights(
        catalog, "hero", 1, 500, seen=("skipped", "seen"), skipped=("skipped",), fixed=("fixed",)
    )

    assert weights == pytest.approx(
        {"fixed": 0, "skipped": 0.05, "seen": 0.5, "costly": 0.04, "antique": 0.004}
    )
    manual = shop_weights(catalog, "hero", 1, 500, manual=True)
    assert manual["costly"] == pytest.approx(0.2)
    odds = estimate_marginals(weights, fixed=("fixed",), trials=10_000, seed=7014)
    assert odds["fixed"] == 1
    assert sum(odds.values()) == pytest.approx(3)
    assert odds["seen"] > odds["skipped"] > odds["antique"]


def test_upgrade_recipe_and_low_cost_component_weights():
    catalog = data(
        {
            "standard": item(500, recipe(("small", 1), ("other", 1), fee=200)),
            "antique": item(
                500, recipe(("small", 1), ("other", 1), fee=200), excludedInCraftables=True
            ),
            "small": item(100),
            "other": item(200),
        },
        normal=("standard",),
        antique=("antique",),
    )

    partial = shop_weights(catalog, "hero", 1, 450, inventory={"small": 1})
    complete = shop_weights(catalog, "hero", 1, 500, inventory={"small": 1, "other": 1})
    upgraded = shop_weights(catalog, "hero", 1, 500, inventory={"standard": 1})

    assert partial["standard"] == pytest.approx(12)
    assert partial["antique"] == pytest.approx(0.1 * (1 + 11 * 0.75))
    assert complete["standard"] == 0
    assert complete["antique"] == pytest.approx(partial["antique"] * 8)
    assert upgraded["small"] == pytest.approx(0.02)


def test_stage_price_window_uses_the_cheapest_missing_recipe_component():
    catalog = data(
        {
            "upgrade": item(3400, recipe(("held", 1), ("small", 1), ("large", 1)), offer=True),
            "expensive": item(2800, recipe(("held", 1), ("large", 1)), offer=True),
            "held": item(1500),
            "small": item(600),
            "large": item(1300),
        },
        normal=("upgrade", "expensive"),
    )

    affordable = shop_weights(catalog, "hero", 1, 650, inventory={"held": 1})
    unaffordable = shop_weights(catalog, "hero", 1, 599, inventory={"held": 1})

    assert affordable["upgrade"] == pytest.approx(12)
    assert unaffordable["upgrade"] == pytest.approx(12 * SHOP_RULES["affordableAuto"])
    assert "expensive" not in affordable


def test_gumbel_top_k_marginal_probabilities():
    odds = estimate_marginals(
        {"one": 1, "two": 1, "three": 1, "zero": 0},
        fixed=("pinned",), trials=20_000, seed=7014,
    )

    assert odds == pytest.approx(
        {"pinned": 1, "one": 2 / 3, "two": 2 / 3, "three": 2 / 3, "zero": 0}, abs=0.015
    )


def test_limited_offers_filter_and_report_conditional_and_total_odds():
    prices = (400, 750, 850, 1100, 1200, 1400, 1450, 3050)
    items = {str(price): item(price) for price in prices}
    catalog = data(items, limited=tuple(items))

    early = limited_offers(catalog, 1, 500)
    late = limited_offers(catalog, 4, 950)
    empty = limited_offers(catalog, 4, 100)

    assert early.class_probabilities == {
        "equipment": 0.65, "souvenir": 0.15, "shard": 0.15, "augment_tool": 0.05,
    }
    assert early.equipment_probabilities == {"400": 0.5, "750": 0.5}
    assert early.discounted_prices == {"400": 320, "750": 600}
    assert late.equipment_probabilities == {"1200": 0.5, "1400": 0.5}
    assert late.equipment_slot_probabilities == {"1200": 0.325, "1400": 0.325}
    assert late.discounted_prices == {"1200": 960, "1400": 1120}
    assert empty.equipment_probabilities == empty.equipment_slot_probabilities == {}
    assert empty.class_probabilities == late.class_probabilities
