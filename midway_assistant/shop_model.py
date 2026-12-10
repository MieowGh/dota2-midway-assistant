"""Purchase planning and 7014 midway shop probability estimates."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from math import isfinite
from typing import Any, NamedTuple

import numpy as np


MAX_PREORDER_ITEMS = 6
CORE_PREORDER_COUNT = 3


@dataclass(frozen=True)
class PurchasePlan:
    total_cost: int | None
    purchases: dict[str, int]
    used_inventory: dict[str, int]
    scrolls: dict[str, int]
    required_offers: dict[str, int]
    steps: list[tuple[str, str]]
    missing: dict[str, int]


@dataclass(frozen=True)
class PreorderEntry:
    item: str
    rank: int
    completed: bool
    missing_parts: tuple[str, ...]
    plan: PurchasePlan


@dataclass(frozen=True)
class ShopPurchaseRecommendation:
    item: str
    rank: int
    action: str
    reason: str
    primary_odds_delta: float
    price: int | None
    affordable: bool


@dataclass(frozen=True)
class LimitedOffers:
    class_probabilities: dict[str, float]
    equipment_probabilities: dict[str, float]
    equipment_slot_probabilities: dict[str, float]
    discounted_prices: dict[str, int]


class _Requirement(NamedTuple):
    item: str
    action: str = "item"
    cost: int | None = None
    ancestors: frozenset[str] = frozenset()


class _Step(NamedTuple):
    item: str
    action: str
    cost: int = 0
    blocked: bool = False


class _Plan(NamedTuple):
    cost: int
    blocked: int
    steps: tuple[_Step, ...]

    def prepend(self, step: _Step) -> _Plan:
        return _Plan(self.cost + step.cost, self.blocked + step.blocked, (step, *self.steps))


def _components(recipe: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(
        part["id"] for part in recipe["components"] for _ in range(part["quantity"])
    )


def recipe_scroll_id(item: str, recipe: Mapping[str, Any]) -> str:
    """Return the inventory ID for a recipe's scroll."""
    short_name = item.removeprefix("item_")
    base_name, _, level = short_name.rpartition("_")
    if level.isdigit() and base_name in {"dagon", "necronomicon"}:
        short_name = base_name
    return recipe.get("scrollId") or recipe.get("id") or f"item_recipe_{short_name}"


def purchase_plan(
    data: Mapping[str, Any],
    target: str,
    inventory: Mapping[str, int],
    *,
    available: Iterable[str] | Mapping[str, int] | None = None,
) -> PurchasePlan:
    """Minimize new purchases for one target, with one shared inventory.

    ``available`` identifies current offers and can also specify their prices.
    A plan with unavailable offers or unknown prices reports its blocking items.
    """
    items = data["items"]
    offered_items = set(available) if available is not None else set()
    offer_prices = available if isinstance(available, Mapping) else {}
    owned_ids = tuple(item for item, count in inventory.items() if count > 0)
    owned_indices = {item: index for index, item in enumerate(owned_ids)}
    owned_quantity = tuple(inventory[item] for item in owned_ids)

    @cache
    def solve(requirements: tuple[_Requirement, ...], owned: tuple[int, ...]) -> _Plan:
        if not requirements:
            return _Plan(0, 0, ())

        current, *later = requirements
        rest = tuple(later)
        item = current.item
        if current.action == "craft":
            return solve(rest, owned).prepend(_Step(item, "craft"))

        index = owned_indices.get(item)
        if index is not None and owned[index]:
            remaining = (*owned[:index], owned[index] - 1, *owned[index + 1 :])
            return solve(rest, remaining).prepend(_Step(item, "use"))

        if current.action == "scroll":
            return solve(rest, owned).prepend(
                _Step(item, "scroll", current.cost or 0, blocked=current.cost is None)
            )

        definition = items.get(item, {})
        price = offer_prices.get(item, definition.get("cost"))
        needs_offer = definition.get("requiresOffer", False)
        buy = _Step(
            item,
            "offer" if needs_offer else "buy",
            price or 0,
            blocked=price is None or (needs_offer and item not in offered_items),
        )
        alternatives = [solve(rest, owned).prepend(buy)]
        if item not in current.ancestors:
            ancestors = current.ancestors | {item}
            for recipe in definition.get("recipes", ()):
                parts = _components(recipe)
                if not parts:
                    continue
                expanded = tuple(_Requirement(part, ancestors=ancestors) for part in parts)
                scroll_cost = recipe.get("scrollCost")
                if scroll_cost != 0:
                    scroll = recipe_scroll_id(item, recipe)
                    expanded += (_Requirement(scroll, "scroll", scroll_cost),)
                finish = _Requirement(item, "craft")
                alternatives.append(solve((*expanded, finish, *rest), owned))

        return min(alternatives, key=lambda plan: (plan.blocked, plan.cost, len(plan.steps)))

    plan = solve((_Requirement(target),), owned_quantity)
    purchases = Counter(step.item for step in plan.steps if step.action in {"buy", "offer"})
    used = Counter(step.item for step in plan.steps if step.action == "use")
    scrolls = Counter(step.item for step in plan.steps if step.action == "scroll")
    offers = Counter(step.item for step in plan.steps if step.action == "offer")
    missing = Counter(step.item for step in plan.steps if step.blocked)
    return PurchasePlan(
        total_cost=None if plan.blocked else plan.cost,
        purchases=dict(purchases),
        used_inventory=dict(used),
        scrolls=dict(scrolls),
        required_offers=dict(offers),
        steps=[(step.item, step.action) for step in plan.steps],
        missing=dict(missing),
    )


def plan_preorder_queue(
    data: Mapping[str, Any],
    queue: Iterable[str],
    inventory: Mapping[str, int],
    *,
    available: Iterable[str] | Mapping[str, int] | None = None,
) -> tuple[PreorderEntry, ...]:
    """Reserve inventory for each target in preorder order."""
    if available is not None and not isinstance(available, Mapping):
        available = tuple(available)
    remaining = Counter(inventory)
    entries = []
    queued = set()
    items = data["items"]
    for item in queue:
        if item in queued:
            continue
        queued.add(item)
        completed = remaining[item] > 0
        parts: dict[str, None] = {}
        if completed:
            remaining[item] -= 1
            plan = PurchasePlan(
                total_cost=0, purchases={}, used_inventory={item: 1}, scrolls={},
                required_offers={}, steps=[(item, "use")], missing={},
            )
        else:
            plan = purchase_plan(data, item, remaining, available=available)
            parts.update((part, None) for part, action in plan.steps if part != item and action != "use")
            if available and any(
                part in available and items.get(part, {}).get("recipes") for part in plan.purchases
            ):
                # A ready-made offer can hide the route whose parts also appear in the shop.
                expanded = purchase_plan(data, item, remaining)
                parts.update((part, None) for part, action in expanded.steps if part != item and action != "use")
            remaining.subtract(plan.used_inventory)
        entries.append(PreorderEntry(item, len(entries) + 1, completed, tuple(parts), plan))
        if len(entries) == MAX_PREORDER_ITEMS:
            break
    return tuple(entries)


def _shop_stage(data: Mapping[str, Any], stage: int) -> Mapping[str, Any]:
    if not 1 <= stage <= len(data["stages"]):
        raise ValueError(f"Unknown shop stage: {stage}")
    return data["stages"][stage - 1]


def _in_stage(cost: int | None, stage: Mapping[str, Any]) -> bool:
    return cost is not None and stage.get("shopMinCost", 0) <= cost <= stage["shopMaxCost"]


def _component_pool(items: Mapping[str, Any], roots: Iterable[str]) -> dict[str, None]:
    all_items = dict.fromkeys(roots)
    pending = list(all_items)
    for parent in pending:
        for recipe in items.get(parent, {}).get("recipes", ()):
            for part in _components(recipe):
                if part not in all_items:
                    all_items[part] = None
                    pending.append(part)
    return all_items


def _min_offer_price(
    data: Mapping[str, Any],
    item: str,
    plan: PurchasePlan,
    fallback_cost: int | None,
) -> int | None:
    items = data["items"]
    prices: list[int] = []
    for part in (*plan.purchases, *plan.required_offers, *plan.missing):
        cost = items.get(part, {}).get("cost")
        if isinstance(cost, int) and cost > 0:
            prices.append(cost)
    for recipe in items.get(item, {}).get("recipes", ()):
        scroll_cost = recipe.get("scrollCost")
        if isinstance(scroll_cost, int) and scroll_cost > 0 and recipe_scroll_id(item, recipe) in plan.scrolls:
            prices.append(scroll_cost)
    if prices:
        return min(prices)
    if plan.total_cost is not None and plan.total_cost > 0:
        return plan.total_cost
    return fallback_cost


def shop_weights(
    data: Mapping[str, Any],
    hero: str,
    stage: int,
    gold: int,
    *,
    inventory: Mapping[str, int] | None = None,
    seen: Iterable[str] = (),
    skipped: Iterable[str] = (),
    fixed: Iterable[str] = (),
    manual: bool = False,
) -> dict[str, float]:
    """Compute relative weights for one roll of the ordinary equipment slots."""
    items = data["items"]
    rules = data["shopRules"]
    stage_rules = _shop_stage(data, stage)
    hero_items = data["heroes"][hero]
    antiques = set(hero_items["antique"])
    candidates = _component_pool(items, (*hero_items["normal"], *hero_items["antique"]))
    inventory = {item: count for item, count in (inventory or {}).items() if count > 0}
    upgraded_components = _component_pool(items, inventory).keys() - inventory.keys()
    seen, skipped, fixed = set(seen), set(skipped), tuple(dict.fromkeys(fixed))

    weights = dict.fromkeys(fixed, 0.0)
    for item in candidates:
        definition = items.get(item, {})
        raw_cost = definition.get("cost")
        if item in weights:
            continue

        usable = {key: count for key, count in inventory.items() if key != item}
        plan = purchase_plan(data, item, usable, available=())
        # An item enters the stage price window when its cheapest missing component fits.
        min_price = _min_offer_price(data, item, plan, raw_cost)
        if not _in_stage(min_price, stage_rules):
            continue

        is_antique = item in antiques
        weight = rules["antique"] if is_antique else 1.0
        recipes = [Counter(_components(recipe)) for recipe in definition.get("recipes", ())]
        has_component = any(parts.keys() & inventory.keys() for parts in recipes) or bool(plan.used_inventory)
        complete = any(
            parts and all(inventory.get(part, 0) >= count for part, count in parts.items())
            for parts in recipes
        )
        price = min_price if min_price is not None else raw_cost
        if has_component:
            upgrade_weight = rules["upgrade"]
            if is_antique:
                upgrade_weight = 1 + (upgrade_weight - 1) * rules["antiqueUpgrade"]
            weight *= upgrade_weight
            if complete:
                excluded = definition.get("excludedInCraftables", False)
                weight *= rules["craft"] if excluded else rules["recipe"]

            direct_plan = purchase_plan(data, item, usable, available=(item,))
            if direct_plan.total_cost is not None:
                price = min(price, direct_plan.total_cost) if price is not None else direct_plan.total_cost

        if price is not None and price > gold:
            weight *= rules["affordableManual"] if manual else rules["affordableAuto"]
        if item in skipped:
            weight *= rules["skipped"]
        elif item in seen:
            weight *= rules["seen"]
        if (
            (item in upgraded_components or (has_component and raw_cost is not None))
            and raw_cost is not None
            and raw_cost * 100 <= gold * rules["lowCostPct"]
        ):
            weight *= rules["lowCost"]
        weights[item] = weight
    return weights


def estimate_marginals(
    weights: Mapping[str, float],
    slots: int = 3,
    *,
    fixed: Iterable[str] = (),
    trials: int = 20_000,
    seed: int | None = 0,
) -> dict[str, float]:
    """Estimate at-least-once probabilities by weighted draws without replacement."""
    fixed = tuple(dict.fromkeys(fixed))
    if slots < len(fixed) or trials < 1:
        raise ValueError("The fixed offers must fit the shop and trials must be positive.")
    if any(not isfinite(weight) or weight < 0 for weight in weights.values()):
        raise ValueError("Shop weights must be finite and nonnegative.")

    probabilities = dict.fromkeys(weights, 0.0)
    probabilities.update(dict.fromkeys(fixed, 1.0))
    candidates = [item for item, weight in weights.items() if weight > 0 and item not in fixed]
    draw_count = min(slots - len(fixed), len(candidates))
    if not draw_count:
        return probabilities
    if draw_count == len(candidates):
        probabilities.update(dict.fromkeys(candidates, 1.0))
        return probabilities

    log_weights = np.log([weights[item] for item in candidates])
    counts = np.zeros(len(candidates), dtype=np.int64)
    generator = np.random.default_rng(seed)
    cutoff = len(candidates) - draw_count
    batch_size = max(1, 1_000_000 // len(candidates))
    for start in range(0, trials, batch_size):
        scores = generator.gumbel(size=(min(batch_size, trials - start), len(candidates)))
        scores += log_weights
        selected = np.argpartition(scores, cutoff, axis=1)[:, cutoff:]
        counts += np.bincount(selected.ravel(), minlength=len(candidates))
    probabilities.update(zip(candidates, (counts / trials).tolist()))
    return probabilities


def limited_offers(data: Mapping[str, Any], stage: int, gold: int) -> LimitedOffers:
    """Compute slot class odds and uniform equipment odds within that class."""
    rules = data["shopRules"]
    stage_rules = _shop_stage(data, stage)
    slot_weights = rules["limitedSlotWeights"]
    total = sum(slot_weights.values())
    classes = {key: weight / total for key, weight in slot_weights.items()}
    minimum = rules["lateMin"] if stage >= rules["lateRound"] else 0
    gold_limit = gold * rules["limitedGoldPct"] / 100
    prices = {}
    for item in data["limited"]:
        cost = data["items"].get(item, {}).get("cost")
        if _in_stage(cost, stage_rules) and minimum <= cost <= gold_limit:
            prices[item] = int(cost * (100 - rules["limitedDiscount"]) / 100)
    conditional = dict.fromkeys(prices, 1 / len(prices)) if prices else {}
    unconditional = {item: odds * classes["equipment"] for item, odds in conditional.items()}
    return LimitedOffers(classes, conditional, unconditional, prices)


_RECOMMENDATION_ACTIONS = (
    "primary_finish", "primary_seed", "secondary_finish", "secondary_part_safe", "secondary_part_pollutes",
)


def _missing_scroll_prices(
    items: Mapping[str, Any], entries: Iterable[PreorderEntry], missing_parts: Mapping[str, Any],
) -> dict[str, int | None]:
    prices: dict[str, set[int | None]] = {}
    for item in _component_pool(items, (entry.item for entry in entries)):
        for recipe in items.get(item, {}).get("recipes", ()):
            fee = recipe.get("scrollCost")
            scroll = recipe_scroll_id(item, recipe)
            if fee != 0 and scroll in missing_parts:
                prices.setdefault(scroll, set()).add(fee)
    return {scroll: next(iter(fees)) if len(fees) == 1 else None for scroll, fees in prices.items()}


def recommend_shop_purchases(
    data: Mapping[str, Any],
    hero: str,
    stage: int,
    gold: int,
    queue: Iterable[str],
    inventory: Mapping[str, int],
    *,
    visible_shop_items: Iterable[str] = (),
    shop_slots: int = 3,
    seen: Iterable[str] = (),
    skipped: Iterable[str] = (),
    fixed: Iterable[str] = (),
    manual: bool = False,
    limited_prices: Mapping[str, int] | None = None,
) -> tuple[ShopPurchaseRecommendation, ...]:
    """Prioritize offers against the equal core tier (#1-#3 unfinished) and estimate their effects."""
    items = data["items"]
    visible = tuple(dict.fromkeys(visible_shop_items))
    discounts = limited_prices or {}
    offer_prices = {}
    for item in visible:
        price = discounts.get(item, items.get(item, {}).get("cost"))
        if price is not None:
            offer_prices[item] = price
    entries = plan_preorder_queue(data, queue, inventory, available=offer_prices)
    unfinished = [entry for entry in entries if not entry.completed]
    if not unfinished:
        return ()
    core = unfinished[:CORE_PREORDER_COUNT]
    secondary = unfinished[CORE_PREORDER_COUNT:]
    core_ranks = {entry.rank for entry in core}
    core_items = tuple(entry.item for entry in core)
    targets = {entry.item: entry for entry in unfinished}
    parts: dict[str, list[int]] = {}
    for entry in unfinished:
        for part in entry.missing_parts:
            parts.setdefault(part, []).append(entry.rank)
    scroll_prices = _missing_scroll_prices(items, unfinished, parts)
    next_target = secondary[0].item if secondary else None
    finishes = (*core_items, next_target) if next_target is not None else core_items
    seed_parts = (
        part for entry in core for part in entry.missing_parts
        if not part.startswith(("item_recipe_", "recipe_scroll"))
    )
    candidates = visible or tuple(dict.fromkeys((*finishes, *seed_parts)))
    seen, skipped, fixed = tuple(seen), tuple(skipped), tuple(fixed)

    def core_odds(held: Mapping[str, int]) -> float:
        weights = shop_weights(
            data, hero, stage, gold, inventory=held, seen=seen, skipped=skipped, fixed=fixed, manual=manual,
        )
        marginals = estimate_marginals(weights, slots=shop_slots, fixed=fixed, trials=3000, seed=0)
        return sum(marginals.get(item, 0.0) for item in core_items)

    recommendations = []
    baseline = None
    for item in candidates:
        simulated_item = item
        if item == "recipe_scroll" and item not in parts and len(scroll_prices) == 1:
            simulated_item = next(iter(scroll_prices))
        target = targets.get(simulated_item)
        part_ranks = parts.get(simulated_item, [])
        if target is None and not part_ranks:
            continue
        if baseline is None:
            baseline = core_odds(inventory)
        held = Counter(inventory)
        held[simulated_item] += 1
        delta = round(core_odds(held) - baseline, 12)
        safe = delta >= -0.005

        price = discounts.get(item, items.get(item, {}).get("cost"))
        if item not in discounts and price is None:
            price = scroll_prices.get(simulated_item)
        if not visible and target is not None and item not in discounts and target.plan.total_cost is not None:
            price = target.plan.total_cost
        affordable = price is not None and price <= gold

        ranks = set(part_ranks)
        if target is not None:
            ranks.add(target.rank)
        rank = min(ranks)
        core_part_ranks = [r for r in part_ranks if r in core_ranks]
        if target is not None and target.rank in core_ranks:
            action = "primary_finish"
            focus_rank = target.rank
            reason = f"#{focus_rank} 核心成品"
        elif core_part_ranks and (visible or item != next_target):
            action = "primary_seed"
            focus_rank = min(core_part_ranks)
            reason = f"#{focus_rank} 核心缺件"
        elif target is not None:
            action = "secondary_finish" if safe else "secondary_part_pollutes"
            focus_rank = target.rank
            reason = f"#{focus_rank} 低优成品"
        else:
            action = "secondary_part_safe" if safe else "secondary_part_pollutes"
            focus_rank = rank
            reason = f"#{focus_rank} {'可顺手补的低优缺件' if safe else '低优缺件'}"
        if target is not None and action != "primary_seed":
            if price is None:
                reason += " · 待报价"
            elif not affordable:
                reason += f" · 差 {price - gold:,} 金"
            elif visible:
                reason += " · 可直接买"
        if not visible:
            reason = f"若刷到 · {reason}"
        if simulated_item != item:
            reason = f"需确认图纸归属 · {reason}"
        ranks.discard(focus_rank)
        if ranks:
            reason += "，兼顾 " + "、".join(f"#{other}" for other in sorted(ranks))
        change = f"{delta:+.1%}"
        if action == "secondary_part_pollutes":
            reason += f" · ⚠ 稀释核心刷出率 {change}，慎买"
        elif action != "primary_finish":
            if delta >= 0.002:
                reason += f" · 拉高核心刷出率 {change}"
            elif delta <= -0.002:
                reason += f" · 核心刷出率 {change}"
            elif action in ("secondary_finish", "secondary_part_safe"):
                reason += " · 不稀释核心"
        recommendations.append(ShopPurchaseRecommendation(item, rank, action, reason, delta, price, affordable))

    if not visible:
        seeds = sorted(
            (rec for rec in recommendations if rec.action == "primary_seed"),
            key=lambda rec: (-rec.primary_odds_delta, rec.rank, rec.item),
        )
        selected = {*finishes, *(rec.item for rec in seeds[:3])}
        recommendations = [rec for rec in recommendations if rec.item in selected]
    return tuple(sorted(recommendations, key=lambda rec: (
        _RECOMMENDATION_ACTIONS.index(rec.action),
        bool(visible) and not rec.affordable,
        0 if rec.rank in core_ranks else rec.rank,
        -rec.primary_odds_delta,
        rec.rank,
        rec.item,
    )))
