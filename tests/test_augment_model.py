from __future__ import annotations

import pytest

from midway_assistant.augment_model import AugmentContext, forecast_augments, watched_hit_probability


HERO = "test_hero"
ITEM_PREFIX = "item_dark_carnival_affix_"


def affix(affix_id, target=None, pool="standard", **fields):
    category = "hero" if pool in {"standard", "shard", "scepter", "scepter_only"} else pool
    return {
        "id": affix_id,
        "name": affix_id,
        "category": category,
        "hero": HERO if category == "hero" else "",
        "target": target or "",
        "targetKeys": [target] if target else [],
        "pool": pool,
        "tiers": [True, True, True, True],
        **fields,
    }


def item(name, **fields):
    return affix(ITEM_PREFIX + name, pool="item", **fields)


def dataset(*records):
    return {
        "augmentRules": {
            "baseLegendary": 0.01,
            "escalatingLegendary": 0.002,
            "rare": 0.08,
            "uncommon": 0.3,
            "scrollLevelWeights": [60, 25, 12.5, 2.5],
            "defaultGoldCosts": [250, 500, 800, 1200],
            "scrollPriceMultiplier": 2,
            "abilityWeight": 1,
            "shardScepterAbilityWeight": 1.25,
            "innateWeight": 0.5,
            "souvenirWeight": 1,
            "perAffixBonus": 0.25,
            "shardScepterAffixBonus": 0.6,
            "itemAffixChancePct": 10,
            "componentItemAffixWeights": [
                {"id": ITEM_PREFIX + name, "weight": weight, "requiresActiveItem": active}
                for name, weight, active in (
                    ("item_stat_bonus", 75, False),
                    ("support_adjacent", 30, False),
                    ("support_all", 5, False),
                    ("item_active_bonus", 75, True),
                    ("item_extra_charge", 75, True),
                )
            ],
            "eldritchStartAscension": 2,
        },
        "stages": [
            {"index": 1, "hasScrollVendor": True, "maxAffixLevelRoll": 1, "maxIncreasedWeightForAffix": 0},
            {"index": 2, "hasScrollVendor": True, "maxAffixLevelRoll": 4, "maxIncreasedWeightForAffix": 0},
            {"index": 4, "hasScrollVendor": True, "maxAffixLevelRoll": 4, "maxIncreasedWeightForAffix": 0.25},
            {"index": 6, "hasScrollVendor": False, "maxAffixLevelRoll": 4, "maxIncreasedWeightForAffix": 0.5},
        ],
        "heroes": {HERO: {"name": "Test Hero"}},
        "relics": {"relic_a": {"name": "Relic A"}, "relic_b": {"name": "Relic B"}},
        "affixes": list(records),
    }


def predict(data, next_stage=2, **context):
    return forecast_augments(data, AugmentContext(HERO, next_stage, **context))


def by_affix(forecast):
    return {row.id: row for row in forecast.affix_odds}


def by_group(forecast):
    return {row.key: row for row in forecast.group_odds}


def test_stage_cap_applies_to_shop_and_scroll_before_affix_selection():
    data = dataset(
        affix("common", "skill", tiers=[True, False, False, False]),
        affix("legendary", "skill", tiers=[False, False, False, True]),
    )
    context = AugmentContext.from_completed_stage(HERO, 0, luck=500, legendary_pity=100)
    forecast = forecast_augments(data, context)
    assert forecast.max_tier == 1
    assert forecast.shop_tier_probs == forecast.scroll_tier_probs == {1: 1, 2: 0, 3: 0, 4: 0}
    rows = by_affix(forecast)
    assert rows["common"].next_probability == 1
    assert rows["legendary"].per_tier[4].shop_probability == 0
    assert rows["legendary"].lock_reason == "tier_unavailable"


def test_shop_luck_and_pity_use_highest_tier_first_and_clip():
    data = dataset(affix("normal", "skill"))
    assert predict(data).shop_tier_probs == pytest.approx({1: 0.61, 2: 0.30, 3: 0.08, 4: 0.01})
    forecast = predict(data, luck=50, legendary_pity=5)
    assert forecast.shop_tier_probs == pytest.approx({1: 0.40, 2: 0.45, 3: 0.12, 4: 0.03})
    capped = predict(data, luck=900, legendary_pity=20)
    assert capped.shop_tier_probs == pytest.approx({1: 0, 2: 0, 3: 0.5, 4: 0.5})
    assert predict(data, legendary_pity=600).shop_tier_probs == {1: 0, 2: 0, 3: 0, 4: 1}


def test_scroll_luck_and_vendor_overrides():
    data = dataset(affix("normal", "skill"))
    unboosted = predict(data, luck=100)
    assert unboosted.scroll_tier_probs == pytest.approx({1: 0.6, 2: 0.25, 3: 0.125, 4: 0.025})
    boosted = predict(data, luck=100, scroll_affected_by_luck=True)
    assert boosted.scroll_tier_probs == pytest.approx({1: 60 / 140, 2: 50 / 140, 3: 25 / 140, 4: 5 / 140})
    absent = predict(data, next_stage=6)
    assert not absent.has_scroll_vendor
    assert sum(absent.scroll_tier_probs.values()) == 0
    assert predict(data, next_stage=6, include_scroll_vendor=True).has_scroll_vendor
    assert not predict(data, include_scroll_vendor=False).has_scroll_vendor


def test_shard_scepter_locks_and_mixed_skill_affix_bonus():
    data = dataset(
        affix("normal", "mixed_skill"),
        affix("shard", "mixed_skill", "shard"),
        affix("scepter", "scepter_skill", "scepter"),
        affix("scepter_only", "scepter_skill", "scepter_only"),
        affix("other_hero", "other_skill", hero="other_hero"),
    )
    no_upgrades = predict(data)
    assert by_affix(no_upgrades)["normal"].shop_probability == pytest.approx(1)
    assert by_affix(no_upgrades)["shard"].lock_reason == "requires_shard"
    assert by_group(no_upgrades)["scepter_skill"].locked
    assert "other_hero" not in by_affix(no_upgrades)

    with_shard = predict(data, has_shard=True)
    shard_odds = by_affix(with_shard)
    assert shard_odds["shard"].shop_probability == pytest.approx(1.6 / 2.6)
    assert shard_odds["scepter_only"].shop_probability == 0

    with_upgrades = predict(data, has_shard=True, has_scepter=True)
    groups = by_group(with_upgrades)
    assert groups["mixed_skill"].weight == pytest.approx(1)
    assert groups["scepter_skill"].weight == pytest.approx(1.25)
    assert groups["scepter_skill"].shop_probability == pytest.approx(1.25 / 2.25)
    assert by_affix(with_upgrades)["scepter_only"].shop_probability == pytest.approx(1.25 / 2.25 / 2)


def test_innate_weight_and_tier_specific_group_normalization():
    data = dataset(
        affix("normal", "skill"),
        affix("innate", "innate_skill", isInnate=True, tiers=[True, False, False, False]),
    )
    forecast = predict(data)
    groups = by_group(forecast)
    assert groups["innate_skill"].weight == pytest.approx(0.5)
    rows = by_affix(forecast)
    assert rows["innate"].shop_probability == pytest.approx(0.61 / 3)
    assert rows["normal"].per_tier[4].shop_probability == pytest.approx(0.01)
    assert sum(row.shop_probability for row in forecast.affix_odds) == pytest.approx(1)


def test_synergy_bonus_is_additive_and_capped_by_stage():
    data = dataset(affix("normal", "skill"), affix("innate", "innate_skill", isInnate=True))
    stacks = {"skill": 1, "innate_skill": 8}
    early = by_group(predict(data, ability_affix_stacks=stacks))
    later = by_group(predict(data, next_stage=6, ability_affix_stacks=stacks))
    assert {key: group.weight for key, group in early.items()} == {"skill": 1, "innate_skill": 0.5}
    assert {key: group.weight for key, group in later.items()} == {"skill": 1.25, "innate_skill": 1}
    assert later["innate_skill"].stacks == 8
    assert later["innate_skill"].shop_probability == pytest.approx(1 / 2.25)


def test_only_owned_souvenir_groups_receive_weight():
    shared_affix = affix("a", "relic_a", "souvenir", targetKeys=["skill", "relic_a"])
    data = dataset(affix("normal", "skill"), shared_affix, affix("b", "relic_b", "souvenir"))
    no_souvenirs = by_affix(predict(data))
    assert no_souvenirs["a"].next_probability == 0
    assert no_souvenirs["a"].lock_reason == "requires_souvenir"
    with_souvenir = predict(data, owned_souvenirs={"relic_a"})
    assert by_group(with_souvenir)["relic_a"].weight == pytest.approx(1)
    assert by_affix(with_souvenir)["a"].shop_probability == pytest.approx(0.5)
    assert by_affix(with_souvenir)["b"].scroll_probability == 0


def test_item_branch_weighting_excludes_disabled_and_requires_active_item():
    data = dataset(
        affix("normal", "skill"),
        item("item_stat_bonus"),
        item("support_adjacent"),
        item("support_all"),
        item("item_active_bonus"),
        item("item_extra_charge", dropDisabled=True),
    )
    active = predict(data)
    rows = by_affix(active)
    assert by_group(active)["item"].shop_probability == pytest.approx(0.1)
    assert rows["normal"].shop_probability == pytest.approx(0.9)
    assert rows["normal"].scroll_probability == pytest.approx(1)
    assert rows[ITEM_PREFIX + "item_stat_bonus"].shop_probability == pytest.approx(0.1 * 75 / 155)
    assert rows[ITEM_PREFIX + "support_all"].shop_probability == pytest.approx(0.1 * 5 / 155)
    assert rows[ITEM_PREFIX + "item_active_bonus"].scroll_probability == 0
    assert rows[ITEM_PREFIX + "support_adjacent"].shop_probability == 0
    assert rows[ITEM_PREFIX + "item_extra_charge"].lock_reason == "drop_disabled"

    no_active = by_affix(predict(data, has_active_item=False))
    assert no_active[ITEM_PREFIX + "item_active_bonus"].lock_reason == "requires_active_item"
    assert no_active[ITEM_PREFIX + "item_stat_bonus"].shop_probability == pytest.approx(0.1 * 75 / 80)


def test_empty_item_branch_falls_back_per_tier():
    data = dataset(affix("normal", "skill"), item("item_active_bonus", tiers=[False, False, False, True]))
    with_active = by_affix(predict(data))
    assert with_active["normal"].per_tier[1].shop_probability == pytest.approx(0.61)
    assert with_active["normal"].per_tier[4].shop_probability == pytest.approx(0.009)
    empty = by_affix(predict(data, has_active_item=False))
    assert empty["normal"].shop_probability == pytest.approx(1)


def test_watched_union_combines_exclusive_hits_within_each_roll():
    data = dataset(affix("a", "skill"), affix("b", "skill"), affix("c", "skill"), item("item_stat_bonus"))
    forecast = predict(data, shop_augment_rolls=3)
    expected = 1 - (1 - 0.9 * 2 / 3) ** 3 * (1 - 2 / 3)
    assert watched_hit_probability(forecast, ["a", "b", "a", "unknown"]) == pytest.approx(expected)
    assert forecast.watched_hit_probability(["c"]) == pytest.approx(by_affix(forecast)["c"].next_probability)
    assert forecast.watched_hit_probability([]) == 0
    assert predict(data, shop_augment_rolls=0, include_scroll_vendor=False).watched_hit_probability(["a"]) == 0


def test_fees_stats_and_eldritch_status_have_separate_roles():
    stats = [{"key": "damage", "label": "Damage", "values": [10, 20, 30, 40]}]
    data = dataset(affix("normal", "skill", stats=stats), affix("event", pool="event"), affix("curse", pool="eldritch"))
    early = predict(data, ascension=1)
    forecast = predict(data, ascension=2)
    assert not early.eldritch_active
    assert forecast.eldritch_active
    rows = by_affix(forecast)
    assert rows["normal"].fees[4].shop == 1200
    assert rows["normal"].per_tier[4].scroll_fee == 2400
    assert rows["normal"].stats == tuple(stats)
    assert not rows["curse"].modeled
    assert rows["event"].next_probability == rows["curse"].next_probability == 0
