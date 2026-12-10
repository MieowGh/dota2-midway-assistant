import json
from pathlib import Path

import pytest

from midway_assistant import shop_model
from midway_assistant.shop_model import (
    estimate_marginals,
    limited_offers,
    plan_preorder_queue,
    purchase_plan,
    recommend_shop_purchases,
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


def test_preorder_queue_reserves_shared_inventory_and_lists_net_missing_parts():
    catalog = data({
        "first": item(1000, recipe(("shared", 1), ("middle", 1)), offer=True),
        "second": item(700, recipe(("shared", 1), ("tip", 1)), offer=True),
        "middle": item(500, recipe(("leaf", 2), fee=25, scroll="middle_scroll"), offer=True),
        "tip": item(150), "shared": item(300), "leaf": item(100), "done": item(175),
        **{f"extra{index}": item(200) for index in range(1, 5)},
    })
    held = {"shared": 1, "leaf": 1, "done": 1}

    entries = plan_preorder_queue(
        catalog, ("first", "first", "second", "done", "extra1", "extra2", "extra3", "extra4"), held,
    )

    assert [entry.item for entry in entries] == ["first", "second", "done", "extra1", "extra2", "extra3"]
    assert [entry.rank for entry in entries] == list(range(1, 7))
    first, second, done = entries[:3]
    assert first.plan.used_inventory == {"shared": 1, "leaf": 1}
    assert first.plan.purchases == {"leaf": 1}
    assert first.missing_parts == ("leaf", "middle_scroll", "middle")
    assert second.plan.used_inventory == {}
    assert second.missing_parts == ("shared", "tip")
    assert done.completed and done.plan.used_inventory == {"done": 1}
    assert done.missing_parts == ()
    assert held == {"shared": 1, "leaf": 1, "done": 1}


def test_preorder_queue_keeps_mage_slayer_components_when_finished_item_is_offered():
    catalog_path = Path(__file__).resolve().parents[1] / "data" / "midway_data.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    held = {"item_ring_of_health": 1, "item_cloak": 1}
    (entry,) = plan_preorder_queue(
        catalog, ("item_mage_slayer",), held, available={"item_mage_slayer": 1},
    )

    assert not entry.completed
    assert entry.plan.purchases == {"item_mage_slayer": 1}
    assert entry.plan.total_cost == 1
    assert set(entry.missing_parts) == {
        "item_void_stone", "item_pers", "item_blades_of_attack", "item_orb_of_venom",
    }


def test_visible_preorder_recommendations_rank_finishes_safe_parts_and_pollution(monkeypatch):
    catalog = data({
        "core1": item(700, recipe(("shared", 1), ("other", 1)), offer=True),
        "core2": item(650),
        "core3": item(800, recipe(("core3_part", 1)), offer=True),
        "low1": item(900, recipe(
            ("shared", 1), ("cheap", 1), ("borderline", 1), ("costly", 1), ("polluting_part", 1),
            ("polluting_finish", 1),
        ), offer=True),
        "low2": item(200),
        "owned": item(20), "polluting_finish": item(200),
        "cheap": item(40), "costly": item(200), "borderline": item(60), "polluting_part": item(30),
        "shared": item(50), "other": item(120), "core3_part": item(20), "unrelated": item(10),
    })
    held = {"owned": 1}
    # Combined core odds across core1 + core2 + core3; baseline is 0.20 + 0.10 + 0.10 = 0.40
    odds = {
        "core1": (0.25, 0.10, 0.10),
        "core2": (0.20, 0.12, 0.10),
        "core3_part": (0.18, 0.08, 0.10),  # even if delta is negative, core3 part is never marked pollute
        "shared": (0.31, 0.10, 0.10),
        "cheap": (0.23, 0.10, 0.10),
        "borderline": (0.195, 0.10, 0.10),
        "costly": (0.35, 0.10, 0.10),
        "polluting_part": (0.17, 0.10, 0.10),
        "polluting_finish": (0.18, 0.10, 0.10),
    }
    modeled_items = []

    def weights(model, hero, stage, gold, *, inventory, seen, skipped, fixed, manual):
        assert (model, hero, stage, gold) == (catalog, "hero", 2, 100)
        assert (seen, skipped, fixed, manual) == (("seen",), ("skipped",), ("fixed",), True)
        assert inventory["owned"] == 1
        new_items = inventory.keys() - held.keys()
        if not new_items:
            modeled_items.append(None)
            return {"core1": 0.2, "core2": 0.1, "core3": 0.1}
        (candidate,) = new_items
        assert inventory[candidate] == 1
        modeled_items.append(candidate)
        c1, c2, c3 = odds[candidate]
        return {"core1": c1, "core2": c2, "core3": c3}

    def marginals(weights, *, slots, fixed, trials, seed):
        assert (slots, fixed, trials, seed) == (4, ("fixed",), 3000, 0)
        return weights

    monkeypatch.setattr(shop_model, "shop_weights", weights)
    monkeypatch.setattr(shop_model, "estimate_marginals", marginals)
    recommendations = recommend_shop_purchases(
        catalog, "hero", 2, 100, ("owned", "core1", "core2", "core3", "low1", "polluting_finish"), held,
        visible_shop_items=("unrelated", *reversed(odds), "core2"), shop_slots=4,
        seen=iter(("seen",)), skipped=iter(("skipped",)), fixed=iter(("fixed",)), manual=True,
        limited_prices={"core2": 90},
    )

    assert [(rec.item, rec.rank, rec.action) for rec in recommendations] == [
        ("core2", 3, "primary_finish"),
        ("core1", 2, "primary_finish"),
        ("shared", 2, "primary_seed"),
        ("core3_part", 4, "primary_seed"),
        ("cheap", 5, "secondary_part_safe"),
        ("borderline", 5, "secondary_part_safe"),
        ("costly", 5, "secondary_part_safe"),
        ("polluting_part", 5, "secondary_part_pollutes"),
        ("polluting_finish", 5, "secondary_part_pollutes"),
    ]
    by_item = {rec.item: rec for rec in recommendations}
    assert "兼顾 #5" in by_item["shared"].reason
    assert "+11.0%" in by_item["shared"].reason
    assert by_item["borderline"].primary_odds_delta == pytest.approx(-0.005)
    assert "-0.5%" in by_item["borderline"].reason
    assert (by_item["core2"].price, by_item["core2"].affordable) == (90, True)
    assert (by_item["costly"].price, by_item["costly"].affordable) == (200, False)
    assert "#6 低优成品" in by_item["polluting_finish"].reason
    assert "兼顾 #5" in by_item["polluting_finish"].reason
    assert "慎买" in by_item["polluting_finish"].reason
    assert "慎买" not in by_item["core3_part"].reason
    assert modeled_items == [None, *reversed(odds)]
    assert held == {"owned": 1}


def test_hidden_shop_limits_recommendations_to_core_tier_and_next_finish(monkeypatch):
    seeds = ("a", "b", "c", "d")
    catalog = data({
        "core1": item(1000, recipe(*((seed, 1) for seed in seeds)), offer=True),
        "core2": item(300),
        "core3": item(400),
        "low1": item(100, recipe(("low_part", 1)), offer=True),
        "low2": item(100), "low_part": item(50),
        **{seed: item(100) for seed in seeds},
    })
    seed_odds = {"a": 0.2, "b": 0.4, "c": 0.3, "d": 0.1}
    monkeypatch.setattr(shop_model, "shop_weights", lambda *args, inventory, **kwargs: inventory)
    monkeypatch.setattr(
        shop_model, "estimate_marginals",
        lambda inventory, **kwargs: {"core1": seed_odds.get(next(iter(inventory), ""), 0.1)},
    )

    recommendations = recommend_shop_purchases(
        catalog, "hero", 1, 500, ("core1", "core2", "core3", "low1", "low2"), {},
    )

    assert [rec.item for rec in recommendations] == ["core1", "core2", "core3", "b", "c", "a", "low1"]
    assert [rec.action for rec in recommendations] == [
        "primary_finish", "primary_finish", "primary_finish",
        *(["primary_seed"] * 3),
        "secondary_finish",
    ]
    assert (recommendations[0].price, recommendations[-1].price) == (400, 50)
    assert all(rec.reason.startswith("若刷到") for rec in recommendations)


def test_preorder_matches_explicit_and_generic_recipe_scrolls():
    catalog = data({
        "main": item(500, recipe(("held", 1), fee=150, scroll="main_scroll"), offer=True),
        "other": item(600, recipe(("held", 1), fee=200, scroll="other_scroll"), offer=True),
        "held": item(60),
    }, normal=("main", "other"))

    (exact,) = recommend_shop_purchases(
        catalog, "hero", 1, 150, ("main",), {"held": 1}, visible_shop_items=("main_scroll",),
    )
    (generic,) = recommend_shop_purchases(
        catalog, "hero", 1, 150, ("main",), {"held": 1}, visible_shop_items=("recipe_scroll",),
    )
    ambiguous = recommend_shop_purchases(
        catalog, "hero", 1, 150, ("main", "other"), {}, visible_shop_items=("recipe_scroll",),
    )

    assert (exact.action, exact.price, exact.affordable) == ("primary_seed", 150, True)
    assert (generic.action, generic.price, generic.affordable) == ("primary_seed", 150, True)
    assert "需确认图纸归属" in generic.reason
    assert generic.primary_odds_delta == exact.primary_odds_delta
    assert ambiguous == ()
