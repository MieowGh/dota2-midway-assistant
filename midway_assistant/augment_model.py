"""Forecast the augment offers for one upcoming Midway shop."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from math import fsum, isfinite
from typing import Any


TIERS = (1, 2, 3, 4)
UPGRADE_POOLS = {"shard", "scepter", "scepter_only"}
SKILL_POOLS = {"standard", *UPGRADE_POOLS}
EXTERNAL_POOLS = {"eldritch", "event"}
FORECAST_POOLS = SKILL_POOLS | {"souvenir", "item"}
ITEM_GROUP_KEY = "item"
SUPPORT_ADJACENT_ID = "item_dark_carnival_affix_support_adjacent"


@dataclass(frozen=True)
class AugmentContext:
    hero_key: str
    next_stage: int
    luck: float = 0
    legendary_pity: int = 0
    ascension: int = 0
    has_shard: bool = False
    has_scepter: bool = False
    owned_souvenirs: Iterable[str] = ()
    ability_affix_stacks: Mapping[str, int] = field(default_factory=dict)
    shop_augment_rolls: int = 3
    include_scroll_vendor: bool | None = None
    has_active_item: bool = True
    scroll_affected_by_luck: bool = False

    def __post_init__(self) -> None:
        if not isfinite(self.luck) or self.luck < 0:
            raise ValueError("luck must be finite and non-negative")
        counts = {
            "next_stage": self.next_stage,
            "legendary_pity": self.legendary_pity,
            "ascension": self.ascension,
            "shop_augment_rolls": self.shop_augment_rolls,
            **{f"ability_affix_stacks[{key}]": count for key, count in self.ability_affix_stacks.items()},
        }
        for name, value in counts.items():
            if not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.next_stage == 0:
            raise ValueError("next_stage starts at 1")
        object.__setattr__(self, "owned_souvenirs", frozenset(self.owned_souvenirs))
        object.__setattr__(self, "ability_affix_stacks", dict(self.ability_affix_stacks))

    @classmethod
    def from_completed_stage(cls, hero_key: str, completed_stage: int, **kwargs: Any) -> AugmentContext:
        return cls(hero_key=hero_key, next_stage=completed_stage + 1, **kwargs)


@dataclass(frozen=True)
class TierFees:
    shop: float
    scroll: float


@dataclass(frozen=True)
class TierOdds:
    shop_probability: float
    scroll_probability: float
    next_probability: float
    shop_fee: float
    scroll_fee: float


@dataclass(frozen=True)
class GroupOdds:
    key: str
    label: str
    category: str
    weight: float
    locked: bool
    lock_reason: str
    stacks: int
    shop_probability: float
    scroll_probability: float
    next_probability: float


@dataclass(frozen=True)
class AffixOdds:
    id: str
    name: str
    group_key: str
    category: str
    pool: str
    target_keys: tuple[str, ...]
    availability: str
    description: str
    locked: bool
    lock_reason: str
    modeled: bool
    shop_probability: float
    scroll_probability: float
    next_probability: float
    per_tier: Mapping[int, TierOdds]
    fees: Mapping[int, TierFees]
    stats: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True)
class AugmentForecast:
    """Shop and scroll tier probabilities are keyed by tier number, 1 to 4."""

    shop_tier_probs: Mapping[int, float]
    scroll_tier_probs: Mapping[int, float]
    has_scroll_vendor: bool
    max_tier: int
    synergy_cap: float
    eldritch_active: bool
    group_odds: tuple[GroupOdds, ...]
    affix_odds: tuple[AffixOdds, ...]
    shop_augment_rolls: int

    def watched_hit_probability(self, affix_ids: Iterable[str]) -> float:
        """Combine mutually exclusive hits within each roll, then combine the rolls."""
        watched_ids = set(affix_ids)
        watched = [affix for affix in self.affix_odds if affix.id in watched_ids]
        return _at_least_once(
            fsum(affix.shop_probability for affix in watched),
            fsum(affix.scroll_probability for affix in watched),
            self.shop_augment_rolls,
        )


def watched_hit_probability(forecast: AugmentForecast, affix_ids: Iterable[str]) -> float:
    return forecast.watched_hit_probability(affix_ids)


@dataclass(frozen=True)
class _Candidate:
    record: Mapping[str, Any]
    group_key: str
    target_keys: tuple[str, ...]
    tiers: tuple[int, ...]
    lock_reason: str
    item_weight: float = 0

    @property
    def id(self) -> str:
        return self.record["id"]

    @property
    def pool(self) -> str:
        return self.record["pool"]


@dataclass(frozen=True)
class _Group:
    key: str
    label: str
    category: str
    candidates: tuple[_Candidate, ...]
    weight: float
    stacks: int
    lock_reason: str


def _shop_tier_probs(rules: Mapping[str, Any], max_tier: int, luck: float, pity: int) -> dict[int, float]:
    factor = 1 + luck / 100
    base = {
        4: rules["baseLegendary"] + rules["escalatingLegendary"] * pity,
        3: rules["rare"],
        2: rules["uncommon"],
    }
    probabilities = dict.fromkeys(TIERS, 0.0)
    remaining = 1.0
    for tier in range(max_tier, 1, -1):
        probabilities[tier] = min(remaining, base[tier] * factor)
        remaining -= probabilities[tier]
    probabilities[1] = remaining
    return probabilities


def _scroll_tier_probs(
    rules: Mapping[str, Any], max_tier: int, luck: float, has_vendor: bool
) -> dict[int, float]:
    weights = dict.fromkeys(TIERS, 0.0)
    if has_vendor:
        factor = 1 + luck / 100
        for tier in range(1, max_tier + 1):
            weights[tier] = rules["scrollLevelWeights"][tier - 1] * (factor if tier > 1 else 1)
    total = fsum(weights.values())
    return {tier: weight / total for tier, weight in weights.items()} if total else weights


def _at_least_once(shop_probability: float, scroll_probability: float, shop_rolls: int) -> float:
    shop_miss = (1 - min(1.0, shop_probability)) ** shop_rolls
    scroll_miss = 1 - min(1.0, scroll_probability)
    return 1 - shop_miss * scroll_miss


def _candidate_records(
    data: Mapping[str, Any], context: AugmentContext, max_tier: int
) -> Iterable[_Candidate]:
    item_weights = {entry["id"]: entry for entry in data["augmentRules"]["componentItemAffixWeights"]}
    for record in data["affixes"]:
        pool = record["pool"]
        hero = record.get("hero")
        if hero != context.hero_key and (hero or pool in SKILL_POOLS):
            continue
        if pool not in FORECAST_POOLS and pool not in EXTERNAL_POOLS:
            continue

        target_keys = tuple(record.get("targetKeys", ()))
        tiers = tuple(tier for tier, enabled in zip(TIERS, record["tiers"]) if enabled)
        item_weight = 0.0
        if pool == "item":
            group_key = ITEM_GROUP_KEY
            entry = item_weights.get(record["id"], {})
            item_weight = float(entry.get("weight", 0))
            if record["id"] == SUPPORT_ADJACENT_ID or not item_weight:
                reason = "not_in_item_pool"
            elif entry.get("requiresActiveItem", False) and not context.has_active_item:
                reason = "requires_active_item"
            else:
                reason = ""
        elif pool == "souvenir":
            relic_keys = tuple(key for key in target_keys if key in data["relics"])
            relic_keys = relic_keys or target_keys
            owned = next((key for key in relic_keys if key in context.owned_souvenirs), "")
            group_key = owned or (relic_keys[0] if relic_keys else record["id"])
            reason = "" if owned else "requires_souvenir"
        elif pool in SKILL_POOLS:
            group_key = target_keys[0] if target_keys else record["id"]
            reason = ""
            if pool == "shard" and not context.has_shard:
                reason = "requires_shard"
            if pool in {"scepter", "scepter_only"} and not context.has_scepter:
                reason = "requires_scepter"
        else:
            group_key = pool
            reason = "separate_source"

        if record.get("dropDisabled"):
            reason = "drop_disabled"
        if not reason and not any(tier <= max_tier for tier in tiers):
            reason = "tier_unavailable"
        yield _Candidate(record, group_key, target_keys, tiers, reason, item_weight)


def _make_groups(
    candidates: Iterable[_Candidate], rules: Mapping[str, Any], context: AugmentContext, synergy_cap: float
) -> tuple[_Group, ...]:
    grouped: dict[str, list[_Candidate]] = defaultdict(list)
    for candidate in candidates:
        if candidate.pool in FORECAST_POOLS:
            grouped[candidate.group_key].append(candidate)

    groups = []
    for key, members in grouped.items():
        representative = members[0].record
        pools = {candidate.pool for candidate in members if not candidate.record.get("dropDisabled")}
        eligible = [candidate for candidate in members if not candidate.lock_reason]
        category = "hero"
        stacks = 0
        if key == ITEM_GROUP_KEY:
            label = "通用物品"
            category = "item"
            weight = fsum(candidate.item_weight for candidate in eligible)
        elif representative["pool"] == "souvenir":
            label = representative.get("target") or key
            category = "souvenir"
            weight = rules["souvenirWeight"]
        else:
            label = representative.get("target") or key
            stacks = context.ability_affix_stacks.get(key, 0)
            if any(candidate.record.get("isInnate") for candidate in members):
                weight = rules["innateWeight"]
            elif pools and pools <= UPGRADE_POOLS:
                weight = rules["shardScepterAbilityWeight"]
            else:
                weight = rules["abilityWeight"]
            weight += min(synergy_cap, stacks * rules["perAffixBonus"])

        reasons = {candidate.lock_reason for candidate in members}
        lock_reason = ""
        if not eligible:
            weight = 0.0
            lock_reason = reasons.pop() if len(reasons) == 1 else "no_eligible_affix"
        groups.append(_Group(key, label, category, tuple(members), weight, stacks, lock_reason))
    return tuple(groups)


def _conditional_affix_probs(
    groups: Iterable[_Group], tier: int, rules: Mapping[str, Any]
) -> tuple[dict[str, float], dict[str, float]]:
    item_candidates: dict[str, float] = {}
    skill_groups: list[tuple[float, dict[str, float]]] = []
    for group in groups:
        if not group.weight:
            continue
        eligible = [candidate for candidate in group.candidates if not candidate.lock_reason and tier in candidate.tiers]
        if group.category == "item":
            item_candidates.update({candidate.id: candidate.item_weight for candidate in eligible})
        elif eligible:
            mixed_skill = group.category == "hero" and any(
                candidate.pool == "standard" and not candidate.record.get("dropDisabled")
                for candidate in group.candidates
            )
            weights = {
                candidate.id: 1 + rules["shardScepterAffixBonus"]
                if mixed_skill and candidate.pool in UPGRADE_POOLS else 1.0
                for candidate in eligible
            }
            skill_groups.append((group.weight, weights))

    item_branch = rules["itemAffixChancePct"] / 100 if item_candidates else 0.0
    total_item_weight = fsum(item_candidates.values())
    shop = {affix_id: item_branch * weight / total_item_weight for affix_id, weight in item_candidates.items()}
    scroll = {}
    total_group_weight = fsum(weight for weight, _ in skill_groups)
    for group_weight, affix_weights in skill_groups:
        total_affix_weight = fsum(affix_weights.values())
        for affix_id, weight in affix_weights.items():
            probability = (group_weight / total_group_weight) * (weight / total_affix_weight)
            scroll[affix_id] = probability
            shop[affix_id] = (1 - item_branch) * probability
    return shop, scroll


def forecast_augments(data: Mapping[str, Any], context: AugmentContext) -> AugmentForecast:
    """Return single-offer and next-shop odds for the supplied run state."""
    stage = next((stage for stage in data["stages"] if stage["index"] == context.next_stage), None)
    if stage is None:
        raise ValueError(f"Unknown next stage {context.next_stage}")
    rules = data["augmentRules"]
    max_tier = stage["maxAffixLevelRoll"]
    has_vendor = stage["hasScrollVendor"] if context.include_scroll_vendor is None else context.include_scroll_vendor
    synergy_cap = stage["maxIncreasedWeightForAffix"]
    shop_tiers = _shop_tier_probs(rules, max_tier, context.luck, context.legendary_pity)
    scroll_luck = context.luck if context.scroll_affected_by_luck else 0
    scroll_tiers = _scroll_tier_probs(rules, max_tier, scroll_luck, has_vendor)
    candidates = tuple(_candidate_records(data, context, max_tier))
    groups = _make_groups(candidates, rules, context, synergy_cap)
    by_tier = {tier: _conditional_affix_probs(groups, tier, rules) for tier in range(1, max_tier + 1)}
    fees = {
        tier: TierFees(cost, cost * rules["scrollPriceMultiplier"])
        for tier, cost in zip(TIERS, rules["defaultGoldCosts"])
    }
    affix_odds = []
    odds_by_group: dict[str, list[AffixOdds]] = defaultdict(list)
    for candidate in candidates:
        record = candidate.record
        per_tier = {}
        for tier in candidate.tiers:
            shop, scroll = by_tier.get(tier, ({}, {}))
            shop_probability = shop_tiers[tier] * shop.get(candidate.id, 0.0)
            scroll_probability = scroll_tiers[tier] * scroll.get(candidate.id, 0.0)
            per_tier[tier] = TierOdds(
                shop_probability=shop_probability,
                scroll_probability=scroll_probability,
                next_probability=_at_least_once(shop_probability, scroll_probability, context.shop_augment_rolls),
                shop_fee=fees[tier].shop,
                scroll_fee=fees[tier].scroll,
            )
        shop_probability = fsum(odds.shop_probability for odds in per_tier.values())
        scroll_probability = fsum(odds.scroll_probability for odds in per_tier.values())
        odds = AffixOdds(
            id=candidate.id,
            name=record["name"],
            group_key=candidate.group_key,
            category=record["category"],
            pool=candidate.pool,
            target_keys=candidate.target_keys,
            availability=record.get("availability", ""),
            description=record.get("description", ""),
            locked=bool(candidate.lock_reason),
            lock_reason=candidate.lock_reason,
            modeled=candidate.pool in FORECAST_POOLS,
            shop_probability=shop_probability,
            scroll_probability=scroll_probability,
            next_probability=_at_least_once(shop_probability, scroll_probability, context.shop_augment_rolls),
            per_tier=per_tier,
            fees={tier: fees[tier] for tier in candidate.tiers},
            stats=tuple(record.get("stats", ())),
        )
        affix_odds.append(odds)
        odds_by_group[candidate.group_key].append(odds)

    group_odds = []
    for group in groups:
        members = odds_by_group[group.key]
        shop_probability = fsum(odds.shop_probability for odds in members)
        scroll_probability = fsum(odds.scroll_probability for odds in members)
        group_odds.append(GroupOdds(
            key=group.key,
            label=group.label,
            category=group.category,
            weight=group.weight,
            locked=bool(group.lock_reason),
            lock_reason=group.lock_reason,
            stacks=group.stacks,
            shop_probability=shop_probability,
            scroll_probability=scroll_probability,
            next_probability=_at_least_once(shop_probability, scroll_probability, context.shop_augment_rolls),
        ))
    return AugmentForecast(
        shop_tier_probs=shop_tiers,
        scroll_tier_probs=scroll_tiers,
        has_scroll_vendor=has_vendor,
        max_tier=max_tier,
        synergy_cap=synergy_cap,
        eldritch_active=context.ascension >= rules["eldritchStartAscension"],
        group_odds=tuple(group_odds),
        affix_odds=tuple(affix_odds),
        shop_augment_rolls=context.shop_augment_rolls,
    )
