"""Build the assistant's offline data from the client sources and companion catalog."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "sources"
ASSET_DIRS = ("heroes", "items", "antique-items", "relics")

# Client 7022 scripts/npc/heroes: DOTA_ATTRIBUTE_ALL is universal.
HERO_ATTRIBUTES = {
    "strength": (
        "axe", "dawnbreaker", "kunkka", "largo", "legion_commander", "mars", "shredder",
        "spirit_breaker",
    ),
    "agility": (
        "gyrocopter", "hoodwink", "kez", "mirana", "sniper", "troll_warlord",
        "ursa",
    ),
    "intelligence": (
        "bex", "crystal_maiden", "dark_seer", "invoker", "keeper_of_the_light", "lina",
        "muerta", "oracle",
    ),
    "universal": (
        "arc_warden", "dazzle", "marci", "snapfire", "techies", "venomancer",
        "void_spirit", "windrunner",
    ),
}

# Client 7014 resource/localization/dark_carnival_game_mode_schinese.txt.
ROUND_NAMES = {
    "Stage1_1": "关卡 1-1", "Stage1_2": "关卡 1-2", "Stage1_3": "关卡 1-3",
    "Stage1_Finale": "第 1 关：终章", "Sideshow1": "杂耍表演 1",
    "Stage2_1": "关卡 2-1", "Stage2_2": "关卡 2-2", "Stage2_3": "关卡 2-3",
    "Stage2_Finale": "第 2 关：终章", "Sideshow2": "杂耍表演 2",
    "Stage3_1": "关卡 3-1", "Stage3_2": "关卡 3-2", "Stage3_3": "关卡 3-3",
    "GrandFinale": "盛大终场",
}

SHOP_FIELDS = {
    "upgrade": "m_flShopUpgradeItemWeightMultiplier",
    "affordableAuto": "m_flNotAffordableWeightMultiplier",
    "affordableManual": "m_flNotAffordableRerollWeightMultiplier",
    "seen": "m_flAlreadySeenNotBoughtWeightMultiplier",
    "skipped": "m_flSkippedAffordableItemsWeightMultiplier",
    "antique": "m_flAntiqueWeightMultiplier",
    "antiqueUpgrade": "m_flAntiqueUpgradeItemWeightEffectiveness",
    "recipe": "m_flCompletableRecipeWeightMultiplier",
    "craft": "m_flExcludedInCraftablesCompletableRecipeWeightMultiplier",
    "lowCost": "m_flLowCostUpgradedItemWeightMultiplier",
    "lowCostPct": "m_flLowCostThresholdPercentage",
    "discount": "m_flPriceDiscount",
    "limitedDiscount": "m_flLimitedTimeOfferPriceDiscount",
    "limitedGoldPct": "m_flLimitedTimeOfferMaxCostPercentOfGold",
    "limitedSouvenirChancePct": "m_flLimitedTimeOfferSouvenirChance",
    "limitedShardChancePct": "m_flLimitedTimeOfferShardChance",
    "lateRound": "m_nLimitedTimeOfferLateRoundStart",
    "lateMin": "m_nLimitedTimeOfferLateRoundMinItemCost",
    "slots": "m_nShopMaxItems",
    "discountedSlots": "m_nNumDiscountedItems",
    "scrollSlots": "m_nNumEnchantmentScrolls",
    "limitedSlots": "m_nNumLimitedTimeOffers",
}
AUGMENT_FIELDS = {
    "baseLegendary": "m_flBaseLegendaryAffixChance",
    "escalatingLegendary": "m_flEscalatingLegendaryAffixChance",
    "rare": "m_flRareAffixChance",
    "uncommon": "m_flUncommonAffixChance",
    "scrollLevelWeights": "m_vecEnchantmentScrollLevelWeights",
    "defaultGoldCosts": "m_vecDefaultAffixGoldCosts",
    "scrollPriceMultiplier": "m_flAffixEnchantmentScrollPriceMultiplier",
    "abilityWeight": "m_flAffixAbilityRollWeight",
    "shardScepterAbilityWeight": "m_flAffixShardScepterAbilityRollWeight",
    "innateWeight": "m_flAffixInnateRollWeight",
    "souvenirWeight": "m_flAffixSouvenirRollWeight",
    "perAffixBonus": "m_flIncreasedWeightForAbilityAffixPerAffix",
    "shardScepterAffixBonus": "m_flIncreasedWeightForShardScepterAffixes",
    "itemAffixChancePct": "m_flItemAffixChanceInAugmentSlot",
    "componentNonAbilityChancePct": "m_flNonAbilityAffixChanceForComponents",
    "eldritchStartAscension": "m_nAugmentEldritchStartingAscension",
}
HERO_POOL_FIELDS = {
    "normal": "m_Items",
    "antique": "m_Antiques",
    "relic": "m_Souvenirs",
    "flex": "m_FlexSouvenirPool",
}
AFFIX_POOLS = {
    "hero": "standard", "souvenir": "souvenir", "item": "item",
    "eldritch": "eldritch", "event": "event",
}
HERO_AFFIX_POOLS = {
    "魔晶强化池": "shard",
    "神杖强化池": "scepter",
    "仅阿哈利姆神杖池": "scepter_only",
}

# Limited offers retain the standard-game IDs that appear in the client
# vdata. The companion graph otherwise covers the hero pools and recipes.
SUPPLEMENTAL_ITEMS = {
    "item_boots_of_bearing": {
        "title": "宽容之靴", "english": "Boots of Bearing", "price": 4225,
        "icon": "art/items/boots_of_bearing.png",
        "recipes": [{
            "id": "item_recipe_boots_of_bearing",
            "scrollCost": 0,
            "components": [
                {"id": "item_tranquil_boots", "quantity": 1},
                {"id": "item_ancient_janggo", "quantity": 1},
                {"id": "item_ring_of_tarrasque", "quantity": 1},
            ],
        }],
    },
    "item_tranquil_boots": {
        "title": "静谧之鞋", "english": "Tranquil Boots", "price": 900,
        "icon": "art/items/tranquil_boots.png",
        "recipes": [{
            "id": "item_recipe_tranquil_boots",
            "scrollCost": 0,
            "components": [
                {"id": "item_boots", "quantity": 1},
                {"id": "item_wind_lace", "quantity": 1},
                {"id": "item_ring_of_regen", "quantity": 1},
            ],
        }],
    },
    "item_soul_ring": {
        "title": "灵魂之戒", "english": "Soul Ring", "price": 805,
        "icon": "art/items/soul_ring.png",
        "recipes": [{
            "id": "item_recipe_soul_ring",
            "scrollCost": 350,
            "components": [
                {"id": "item_ring_of_protection", "quantity": 1},
                {"id": "item_gauntlets", "quantity": 2},
            ],
        }],
    },
}

KV3_TOKEN = re.compile(
    r'\s*(<!--.*?-->|//[^\n]*|[A-Za-z_][A-Za-z0-9_]*:"(?:[^"\\]|\\.)*"|"(?:[^"\\]|\\.)*"|[{}\[\]=,]|[^\s{}\[\]=,]+)',
    re.DOTALL,
)


def read_kv3(path: Path) -> dict:
    tokens = [
        token for token in KV3_TOKEN.findall(path.read_text(encoding="utf-8-sig"))
        if not token.startswith(("<!--", "//"))
    ]
    position = 0

    def pop(expected: str | None = None) -> str:
        nonlocal position
        if position == len(tokens):
            raise ValueError(f"{path.name}: unexpected end of KV3")
        token = tokens[position]
        position += 1
        if expected is not None and token != expected:
            raise ValueError(f"{path.name}: expected {expected!r}, got {token!r}")
        return token

    def value():
        token = pop()
        if token == "{":
            fields = {}
            while tokens[position] != "}":
                key = pop()
                pop("=")
                fields[json.loads(key) if key.startswith('"') else key] = value()
            pop("}")
            return fields
        if token == "[":
            entries = []
            while tokens[position] != "]":
                entries.append(value())
                if tokens[position] == ",":
                    pop(",")
            pop("]")
            return entries
        if not token.startswith('"') and ':"' in token and token.endswith('"'):
            return json.loads(token.split(":", 1)[1])
        try:
            return json.loads(token)
        except json.JSONDecodeError:
            return token

    result = value()
    if not isinstance(result, dict) or position != len(tokens):
        raise ValueError(f"{path.name}: expected one KV3 object")
    return result


def read_js_data(path: Path) -> dict:
    _, _, raw_json = path.read_text(encoding="utf-8-sig").partition("=")
    return json.loads(raw_json.strip().removesuffix(";"))


def asset_path(relative: str) -> str:
    return f"assets/{relative.removeprefix('art/')}" if relative else ""


def stage_data(mode: dict) -> list[dict]:
    # Rounds begin with the starting room and end with the encore phase.
    shop_rounds = [round_ for round_ in mode["m_vecRounds"] if "m_nShopMaxItemCost" in round_]
    bonuses = mode["m_vecMaxIncreasedWeightForAffix"]
    localizations = mode["m_vecRoundNameLocTokens"][:-1]
    return [
        {
            "name": ROUND_NAMES[token.removeprefix("DarkCarnival_RoundName_")],
            "index": index,
            "shopMaxCost": round_["m_nShopMaxItemCost"],
            "hasScrollVendor": round_.get("m_bEnchantmentScrollVendor", False),
            "maxAffixLevelRoll": round_.get("m_nMaxAffixLevelRoll", 4),
            "affixRollsFactor": round_["m_flAffixRollsFactor"],
            "maxIncreasedWeightForAffix": bonus,
        }
        for index, (round_, bonus, token) in enumerate(
            zip(shop_rounds, bonuses, localizations, strict=True), start=1
        )
    ]


def recipe_data(recipes: list[dict]) -> list[dict]:
    output = []
    for recipe in recipes:
        if recipe.get("obsolete"):
            continue
        row = {
            "scrollCost": recipe["scrollCost"],
            "components": [
                {"id": component["id"], "quantity": component["quantity"]}
                for component in recipe["components"]
            ],
        }
        if recipe.get("id"):
            row["id"] = recipe["id"]
        output.append(row)
    return output


def affix_data(records: list[dict], heroes: dict) -> list[dict]:
    output = []
    for record in records:
        category = record["category"]
        if category not in AFFIX_POOLS:
            continue
        hero = record.get("hero", "")
        target_keys = record.get("targetKeys", [])
        availability = record.get("availability") or ""
        stats = record["stats"]
        # A zero at a configured tier is an absent roll. Eldritch effects
        # carry a per-rarity value, while event effects have a fixed value.
        tiers = [
            any(
                (len(stat["values"]) == 4 and stat["values"][tier] != 0)
                or bool(stat.get("perRarity"))
                for stat in stats
            )
            for tier in range(4)
        ]
        row = {
            "id": record["id"],
            "name": record["title"],
            "category": category,
            "hero": hero,
            "target": record.get("target", ""),
            "targetKeys": target_keys,
            "targetEnglish": record.get("targetEnglish", ""),
            "availability": availability,
            "pool": HERO_AFFIX_POOLS.get(availability, AFFIX_POOLS[category]),
            "dropDisabled": "禁用随机掉落" in availability,
            "isInnate": bool(hero and set(target_keys).intersection(heroes[hero]["innates"])),
            "tiers": tiers,
            "stats": stats,
            "description": record.get("description", ""),
        }
        for key in ("targets", "relatedSkill", "eventNpc"):
            if key in record:
                row[key] = record[key]
        output.append(row)
    return output


def item_data(
    graph: dict, equipment: dict, records: list[dict], art: dict,
    heroes: dict, limited: list[str],
) -> dict:
    antiques = {record["id"]: record for record in records if record["category"] == "antique"}
    options = set(limited)
    options.update(item for hero in heroes.values() for item in hero["normal"])
    items = {**SUPPLEMENTAL_ITEMS, **equipment, **graph, **antiques}
    output = {}
    for item_id, record in sorted(items.items()):
        antique = item_id in antiques
        recipes = recipe_data(record["recipes"])
        output[item_id] = {
            "name": record["title"],
            "english": record["english"],
            "cost": record["price"],
            "antique": antique,
            # A model convention for direct buys. The client pool files do
            # not supply a per-item direct-purchase flag.
            "requiresOffer": antique or item_id in options or bool(recipes),
            "icon": asset_path(record.get("icon") or art.get(item_id, "")),
            "recipes": recipes,
        }
    return output


def build(companion: Path) -> dict:
    mode = read_kv3(SOURCE / "dark_carnival_game_mode.vdata")["dark_carnival_act2"]
    pools = read_kv3(SOURCE / "dark_carnival_game_mode_item_pool.vdata")
    innates = json.loads((SOURCE / "hero_innates.json").read_text(encoding="utf-8-sig"))["innates"]
    catalog = json.loads((companion / "catalog.json").read_text(encoding="utf-8-sig"))
    equipment = read_js_data(companion / "equipment-pool.js")
    graph = read_js_data(companion / "crafting-graph.js")
    art = read_js_data(companion / "art.js")
    records = catalog["records"]
    if equipment["version"] != catalog["version"] or graph["version"] != catalog["version"]:
        raise ValueError("The companion catalog and equipment snapshots have different client versions")

    hero_names = {record["hero"]: record["heroName"] for record in records if record.get("hero")}
    attributes = {hero: attribute for attribute, keys in HERO_ATTRIBUTES.items() for hero in keys}
    heroes = {
        key: {
            "name": hero_names[key],
            "attribute": attributes[key],
            "icon": asset_path(art["heroes"][key]),
            **{
                name: definition[field]["m_vecItemNames"]
                for name, field in HERO_POOL_FIELDS.items()
            },
            "innates": innates[key],
        }
        for key, definition in pools.items()
        if key != "generic_data_type"
    }
    relics = {
        record["id"]: {
            "name": record["title"],
            "english": record["english"],
            "icon": asset_path(art["relics"][record["id"]]),
            "description": record["description"],
        }
        for record in records
        if record["category"] == "relic"
    }
    raw_slot_weights = mode["m_mapLimitedTimeSlotTypeToWeight"]
    augment_tool_weight = (
        raw_slot_weights.get("EDarkCarnivalLimitedTimeSlotType_AugmentTool", 0)
        + raw_slot_weights.get("EDarkCarnivalLimitedTimeSlotType_AugmentUpgrader", 0)
        + raw_slot_weights.get("EDarkCarnivalLimitedTimeSlotType_AugmentCleanser", 0)
    )
    limited_augment_tools = [
        *mode.get("m_LimitedTimeOfferAugmentTools", {}).get("m_vecItemNames", []),
        *mode.get("m_LimitedTimeOfferAugmentUpgraders", {}).get("m_vecItemNames", []),
        *mode.get("m_LimitedTimeOfferAugmentCleansers", {}).get("m_vecItemNames", []),
    ]
    shop_rules = {
        **{key: mode[field] for key, field in SHOP_FIELDS.items()},
        "limitedSlotWeights": {
            "equipment": raw_slot_weights["EDarkCarnivalLimitedTimeSlotType_Item"],
            "souvenir": raw_slot_weights["EDarkCarnivalLimitedTimeSlotType_Souvenir"],
            "shard": raw_slot_weights["EDarkCarnivalLimitedTimeSlotType_Shard"],
            "augment_tool": augment_tool_weight,
        },
        "limitedAugmentTools": limited_augment_tools,
    }
    augment_rules = {
        **{key: mode[field] for key, field in AUGMENT_FIELDS.items()},
        "componentItemAffixWeights": [
            {
                "id": entry["m_sAffixName"],
                "weight": entry["m_flWeight"],
                "requiresActiveItem": entry.get("m_bRequiresActiveItem", False),
            }
            for entry in mode["m_vecComponentItemAffixWeights"]
        ],
    }
    limited = mode["m_LimitedTimeOfferItems"]["m_vecItemNames"]
    items = item_data(graph["items"], equipment["items"], records, art["antiqueItems"], heroes, limited)
    return {
        "meta": {
            "client": catalog["version"],
            "build": catalog["build"],
            "date": catalog["date"],
            "recipeIcon": asset_path(graph["recipeIcon"]),
        },
        "stages": stage_data(mode),
        "shopRules": shop_rules,
        "augmentRules": augment_rules,
        "heroes": heroes,
        "items": items,
        "limited": limited,
        "relics": relics,
        "affixes": affix_data(records, heroes),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--companion", type=Path, default=ROOT.with_name("dota2-midway-augments"))
    companion = parser.parse_args().companion.resolve()
    data = build(companion)
    for directory in ASSET_DIRS:
        shutil.copytree(companion / "art" / directory, ROOT / "assets" / directory, dirs_exist_ok=True)
    (ROOT / "data" / "midway_data.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f'Synced client {data["meta"]["client"]}: {len(data["stages"])} stages, '
        f'{len(data["heroes"])} heroes, {len(data["items"])} items, '
        f'{len(data["relics"])} souvenirs, {len(data["affixes"])} affixes.'
    )


if __name__ == "__main__":
    main()
