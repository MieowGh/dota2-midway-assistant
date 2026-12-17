"""Qt application controller, live game inputs and background screen recognition."""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import re
import secrets
import sys
import time

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox
from PIL import Image

from .augment_model import AugmentContext, forecast_augments
from .collection import hero_targets, read_collection
from .gsi import GSIServer, install_gsi_config, read_installed_gsi_token
from .qt_overlay import _OUTLINES, QtClickThroughOverlay, QtCompactHud, blocked_rect
from .round_ocr import (
    DEFAULT_HEADER_SUBTITLE, DEFAULT_HEADER_TITLE, SHOP_OCR_REGION, RoundOcr,
    match_limited_relics, match_watched_affixes,
)
from .screen import ClientArea, NormalizedRect, capture_client, get_dota_client_area
from .shop_highlight import DetectedShopIcon, IconTemplate, SOUVENIR_ROI, ShopHighlighter, enrich_part_cards
from .shop_model import (
    MAX_PREORDER_ITEMS, PreorderEntry, ShopPurchaseRecommendation, estimate_marginals,
    limited_offers, plan_preorder_queue, purchase_plan, recommend_shop_purchases, shop_weights,
)
from .ui import AssistantUI, CalibrationDialog, SettingsDialog
from .onboarding import SetupGuide

ROOT = Path(sys._MEIPASS) if getattr(sys, "_MEIPASS", None) else Path(__file__).resolve().parent.parent
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
SETTINGS = APP_DIR / "settings.json"
DATA = ROOT / "data" / "midway_data.json"
GSI_TIMEOUT = 10
SCAN_INTERVAL = 0.55
ACTIVE_SCAN_INTERVAL = 0.25
SOUVENIR_SCAN_INTERVAL = 1.8
OCR_SCAN_INTERVAL = 1.2
SLOT_LABELS = {"product": "常规", "part": "配件", "limited": "特惠", "limited_relic": "特惠纪念品", "recipe": "图纸"}
COMMON_HERO_KEY = "__all__"
PREFERENCE_KEYS = {
    "highlight_enabled": "highlight",
    "auto_scan": "autoScan",
    "topmost": "topmost",
    "slot_override": "shopSlots",
}


def read_settings(path: Path | None = None):
    target = SETTINGS if path is None else path
    try:
        settings = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    if not settings.get("token"):
        settings.setdefault("guidePending", True)
        settings["token"] = read_installed_gsi_token() or secrets.token_urlsafe(24)
    return settings


def save_settings(settings, path: Path | None = None):
    target = SETTINGS if path is None else path
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(target)


def _overlaps(rect: NormalizedRect, blocked: NormalizedRect | None) -> bool:
    return blocked is not None and (
        rect.x < blocked.x + blocked.width and blocked.x < rect.x + rect.width
        and rect.y < blocked.y + blocked.height and blocked.y < rect.y + rect.height
    )


@dataclass
class HeroWatches:
    relics: set[str] = field(default_factory=set)
    affixes: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class ScanRequest:
    area: ClientArea
    generation: int
    manual: bool
    regions: dict[str, NormalizedRect]
    blocked: NormalizedRect | None
    products: tuple[str, ...]
    relics: frozenset[str]
    missing: frozenset[str]
    watched_relics: frozenset[str]
    watched_affix_records: tuple[dict, ...]
    slot_override: int
    scan_souvenirs: bool = True
    hero_pool: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ScreenReading:
    image: Image.Image
    icons: tuple[DetectedShopIcon, ...]
    souvenirs: tuple[DetectedShopIcon, ...]
    slots: int | None
    souvenirs_scanned: bool = False


class AssistantApp:
    COMMON_HERO_KEY = COMMON_HERO_KEY

    def __init__(self, data, settings, demo=False, *, settings_path: Path | None = None):
        self.data, self.settings = data, settings
        self._settings_path = settings_path
        self.collection_path = (settings_path or SETTINGS).with_name("collection.json")
        self.collection_missing, self.collection_enabled = read_collection(self.collection_path, data["relics"])
        self.collection_recent = []
        self._manual_collection_hero = None
        self._collection_restored = set()
        self.stage_names = {row["index"]: row["name"] for row in data["stages"]}
        self.hero_key = "lina" if demo and "lina" in data["heroes"] else next(iter(data["heroes"]))
        self.current_stage, self.next_override, self.phase = 0, None, "unknown"
        self.gold, self.luck, self.ascension, self.pity, self.rolls = 0, 0.0, 0, 0, 3
        self.shard = self.scepter = self.scroll_luck = self.manual_refresh = False
        self.active_item, self.vendor = True, None
        self.highlight_enabled = bool(settings.get("highlight", True))
        self.auto_scan = bool(settings.get("autoScan", True))
        self.topmost = bool(settings.get("topmost", False))
        self.slot_override = settings.get("shopSlots", 0)
        if self.slot_override not in (3, 4):
            self.slot_override = 0

        self.preorder_items: list[str] = []
        self.preorder_entries: tuple[PreorderEntry, ...] = ()
        self.purchase_recommendations: tuple[ShopPurchaseRecommendation, ...] = ()
        self._preorder_context = None
        self._affix_by_id = {row["id"]: row for row in data["affixes"]}
        self._positive_labels = {
            label for row in data["affixes"] if row.get("category") != "eldritch"
            for label in (row.get("name"), *(stat.get("label") for stat in row.get("stats", ())))
            if label and len(label) >= 2
        }
        common = settings.get("commonWatches")
        common = common if isinstance(common, dict) else {}
        self._common_watches = HeroWatches(set(common.get("watchedRelics") or ()),
                                           set(common.get("watchedAffixes") or ()))
        hero_settings = settings.get("heroSettings")
        self._hero_watches = {}
        if isinstance(hero_settings, dict):
            self._hero_watches = {
                hero: HeroWatches(set(watches.get("watchedRelics") or ()), set(watches.get("watchedAffixes") or ()))
                for hero, watches in hero_settings.items() if isinstance(watches, dict)
            }
        if "heroSettings" not in settings:
            self._migrate_legacy_watches()
        self.affix_matches = ()
        self.limited_relic_matches = ()
        self._part_ocr = {}
        self._shop_revision = 0
        self._previous_souvenirs = set()
        self._souvenir_misses = {}
        self.inventory = Counter()
        self.manual_relics, self._screen_relics, self.gsi_relics, self._relic_exclusions = (
            set(), set(), set(), set()
        )
        self.stacks = {}
        self.history = []
        self.fixed, self.skipped, self.seen = set(), set(), set()
        self.matches = ()
        self.last_signature = ()
        self.detected_slots = None
        self.scan_area = None
        self.plans = {}
        self.forecast = None
        self._forecast_context = None
        self._shop_context = None

        self.gsi = None
        self.gsi_last = None
        self.gsi_hero = None
        self.gsi_has_shard = self.gsi_has_scepter = None
        self.connection = "等待 GSI"
        self.gsi_connected = False
        self.inbox = SimpleQueue()
        self.work = ThreadPoolExecutor(max_workers=1, thread_name_prefix="midway-scan")
        self.ocr_work = ThreadPoolExecutor(max_workers=1, thread_name_prefix="midway-header")
        self.ocr = RoundOcr(stage_names=self.stage_names)
        self.matcher = None
        self.rectangles = {}
        for key, rect in settings.get("regions", {}).items():
            try:
                self.rectangles[key] = NormalizedRect.from_value(rect)
            except (ValueError, TypeError):
                continue

        self.scan_task = self.scan_request = None
        self.ocr_task = self.ocr_request = None
        self.scan_generation = 0
        self.last_scan = 0.0
        self.last_souvenir_scan = 0.0
        self.last_ocr_scan = 0.0
        self.manual_until = 0.0
        self._ocr_error = ""
        self._hud_state = None
        self.settings_window = self.calibration_dialog = None
        self.hud_mode = self.demo = self.calibrating = self._closing = False
        self.overlay = QtClickThroughOverlay()
        self.hud = QtCompactHud()
        self.ui = AssistantUI(self, ROOT)
        self.ui.set_topmost(self.topmost)
        self.refresh_timer = QTimer(self.ui, singleShot=True, interval=80)
        self.refresh_timer.timeout.connect(self.refresh)
        self.tick_timer = QTimer(self.ui, interval=80)
        self.tick_timer.timeout.connect(self._tick)

        if demo:
            self.load_demo()
        else:
            self._start_gsi()
        self.refresh()
        self.tick_timer.start()

    @property
    def next_stage(self):
        return self.next_override if self.next_override is not None else self.current_stage + 1

    @property
    def shop_slots(self):
        return self.slot_override or self.detected_slots or self.data["shopRules"]["slots"]

    @property
    def auto_relics(self):
        return (self._screen_relics | self.gsi_relics) - self._relic_exclusions

    @property
    def relics(self):
        return self.manual_relics | self.auto_relics

    def _migrate_legacy_watches(self):
        initial = self._hero_watches.setdefault(self.hero_key, HeroWatches())
        initial.relics.update(self.settings.get("watchedRelics", ()))
        for key in self.settings.get("watchedAffixes", ()):
            hero = self._affix_by_id.get(key, {}).get("hero") or self.hero_key
            self._hero_watches.setdefault(hero, HeroWatches()).affixes.add(key)

    def common_watched_relics(self):
        return self._common_watches.relics

    def common_watched_affixes(self):
        return self._common_watches.affixes

    def watched_relics_for(self, hero_key, include_common=False):
        if hero_key == COMMON_HERO_KEY:
            return self.common_watched_relics()
        watches = self._hero_watches.get(hero_key)
        specific = watches.relics if watches else set()
        return specific | self.common_watched_relics() if include_common else specific

    def watched_affixes_for(self, hero_key, include_common=False):
        if hero_key == COMMON_HERO_KEY:
            return self.common_watched_affixes()
        watches = self._hero_watches.get(hero_key)
        specific = watches.affixes if watches else set()
        return specific | self.common_watched_affixes() if include_common else specific

    def missing_for(self, hero):
        return hero_targets(self.data, hero, self.collection_missing)

    @property
    def collection_targets(self):
        return self.missing_for(self.hero_key) - self.relics if self.collection_enabled else set()

    def save_collection(self, missing, enabled):
        missing = set(missing) & self.data["relics"].keys()
        save_settings({"missing": sorted(missing), "enabled": enabled}, self.collection_path)
        restored = missing - self.collection_missing
        self._collection_restored.update(restored & (self.auto_relics | set(self.collection_recent)))
        self.collection_recent = [key for key in self.collection_recent if key not in restored]
        self.collection_missing, self.collection_enabled = missing, enabled
        self._invalidate_scan()
        self.schedule_refresh()

    def _record_acquired(self, confirmed):
        if self.demo:
            return
        # Startup defaults and a mismatched or stale GSI hero are not evidence
        # of ownership. Keep manual hero selection available without GSI.
        hero = self.gsi_hero if self.gsi_connected and self.gsi_hero else self._manual_collection_hero
        if hero != self.hero_key:
            return
        acquired = (self.missing_for(hero) & confirmed) - self._collection_restored - self._relic_exclusions
        if not acquired:
            return
        try:
            self.save_collection(self.collection_missing - acquired, self.collection_enabled)
        except OSError as exc:
            self.ui.set_status(f"收集进度未保存，将在下次识别时重试　{exc}")
            return
        self.collection_recent.extend(sorted(acquired))
        self.ui.set_status("已收集　" + "、".join(map(self.item_name, sorted(acquired))))

    def restore_collection(self, key):
        try:
            self.save_collection(self.collection_missing | {key}, self.collection_enabled)
        except OSError as exc:
            self.ui.set_status(f"无法恢复收集提醒　{exc}")

    @property
    def relics_watched(self):
        return self.watched_relics_for(self.hero_key, include_common=True) | self.collection_targets

    @property
    def affixes_watched(self):
        return self.watched_affixes_for(self.hero_key, include_common=True)

    @property
    def visible_items(self):
        return {icon.item for icon in self.matches} | self.fixed

    @property
    def preorder_buyable_items(self):
        return frozenset(icon.item for icon in self.matches if icon.kind in ("part", "limited"))

    @property
    def preorder_buyable_recipes(self):
        items = set()
        for icon in self.matches:
            if icon.kind != "recipe":
                continue
            items.add(icon.item)
            items.add("recipe_scroll")
            if icon.item.startswith("item_"):
                items.add("item_recipe_" + icon.item.removeprefix("item_"))
            for recipe in self.data["items"].get(icon.item, {}).get("recipes", ()):
                if recipe.get("id"):
                    items.add(recipe["id"])
        return frozenset(items)

    @property
    def items_watched(self):
        return set(self.preorder_items)

    @items_watched.setter
    def items_watched(self, items):
        queue = list(dict.fromkeys(items))[:MAX_PREORDER_ITEMS]
        if queue != self.preorder_items:
            self.preorder_items = queue
            self._preorder_changed()

    def _start_gsi(self):
        try:
            server = GSIServer(
                self.settings["token"],
                lambda state: self.inbox.put(("gsi", state)),
                on_auth_error=lambda: self.inbox.put(("gsi_auth_error", None)),
            )
            server.start()
        except (OSError, ValueError) as exc:
            self.connection = "GSI 未连接"
            self.ui.set_status(f"无法启动 GSI　{exc}")
        else:
            self.gsi = server

    def _persist(self):
        self.settings.pop("watchedItems", None)
        self.settings.pop("watchedRelics", None)
        self.settings.pop("watchedAffixes", None)
        self.settings.update(
            commonWatches={"watchedRelics": sorted(self.common_watched_relics()),
                           "watchedAffixes": sorted(self.common_watched_affixes())},
            heroSettings={
                hero: {"watchedRelics": sorted(watches.relics), "watchedAffixes": sorted(watches.affixes)}
                for hero, watches in sorted(self._hero_watches.items())
                if watches.relics or watches.affixes
            },
            regions={key: rect.as_list() for key, rect in self.rectangles.items()},
            **{key: getattr(self, name) for name, key in PREFERENCE_KEYS.items()},
        )
        try:
            save_settings(self.settings, self._settings_path)
        except OSError as exc:
            self.ui.set_status(f"无法写入本地设置　{exc}")

    def _tick(self):
        while True:
            try:
                event, arg = self.inbox.get_nowait()
            except Empty:
                break
            if event == "gsi":
                if not self.demo:
                    self._on_gsi(arg)
            elif event == "gsi_auth_error":
                if not self.demo and self.connection != "GSI 令牌不匹配":
                    self.gsi_connected = False
                    self.connection = "GSI 令牌不匹配"
                    self.ui.refresh_header()
                    self.ui.set_status("收到 Dota 2 GSI 请求但令牌不匹配；请在设置中重新安装 GSI 配置并重启 Dota 2。")
        now = time.monotonic()
        if self.gsi_connected and self.gsi_last is not None and now - self.gsi_last > GSI_TIMEOUT:
            self.gsi_connected = False
            self.connection = "GSI 暂无新报文"
            self.ui.refresh_header()

        area = get_dota_client_area()
        if self.scan_area is not None and (self.scan_area != area or
                                           (not self.auto_scan and now - self.last_scan > 2.0)):
            self._invalidate_scan()
            self._clear_shop_detection()
        if self.ocr_task is not None and self.ocr_task.done():
            task, request = self.ocr_task, self.ocr_request
            self.ocr_task = self.ocr_request = None
            self._finish_ocr(task, request, area)
        if self.scan_task is not None and self.scan_task.done():
            task, request = self.scan_task, self.scan_request
            self.scan_task = self.scan_request = None
            self._finish_scan(task, request, area)

        self._update_game_windows(area)
        manual = now < self.manual_until
        if self.manual_until and not manual:
            self.manual_until = 0.0
            self.ui.set_status("读屏等待超时。请再次点击「读屏」，然后切回 Dota 2。")
        interval = ACTIVE_SCAN_INTERVAL if (self.matches or self.affix_matches) else SCAN_INTERVAL
        if (area is not None and not self.calibrating and not self.demo
                and self.scan_task is None
                and (manual or (self.auto_scan and now - self.last_scan >= interval))):
            self._start_scan(area, manual)

    def _on_gsi(self, state):
        self.gsi_last = time.monotonic()
        if not self.gsi_connected:
            self.gsi_connected = True
            self.connection = "GSI 已连接"
            self.ui.refresh_header()
        changed = False
        if self.gsi_hero and state.hero_id is None and not state.items_available and state.gold is None:
            self.gsi_hero = None
            self.gsi_has_shard = self.gsi_has_scepter = None
            self.shard = self.scepter = False
            self.gold = 0
            self._reset_match()
            changed = True
        if state.hero_id and state.hero_id != self.gsi_hero:
            if self.gsi_hero:
                self._reset_match()
                self.gsi_has_shard = self.gsi_has_scepter = None
                self.shard = self.scepter = False
            self.gsi_hero = state.hero_id
            if state.hero_id in self.data["heroes"]:
                self.set_hero(state.hero_id, from_gsi=True)
            changed = True
        if state.gold is not None and self.gold != state.gold:
            self.gold = state.gold
            changed = True
        if state.items_available:
            inventory = Counter(item for item in (*state.inventory, *state.stash)
                                if not item.startswith("item_dark_carnival_relic_"))
            reported = hero_targets(self.data, self.hero_key, set(state.relics))
            if state.hero_id == self.hero_key:
                self._record_acquired(reported)
            if self.inventory != inventory or self.gsi_relics != reported:
                self.inventory = inventory
                self.gsi_relics = reported
                changed = True
        if state.shard_available and self.gsi_has_shard != state.has_shard:
            self.gsi_has_shard = self.shard = state.has_shard
            changed = True
        if state.scepter_available and self.gsi_has_scepter != state.has_scepter:
            self.gsi_has_scepter = self.scepter = state.has_scepter
            changed = True
        if changed:
            self.schedule_refresh()

    def set_hero(self, key, *, from_gsi=False):
        if key not in self.data["heroes"]:
            return
        self._manual_collection_hero = None if from_gsi else key
        if key != self.hero_key:
            self._screen_relics.clear()
            self.gsi_relics.clear()
            self._previous_souvenirs.clear()
            self._souvenir_misses.clear()
            self.hero_key = key
            self.clear_preorder_items()
            self._invalidate_scan()
            self._reset_shop()
            self.schedule_refresh()

    def set_input(self, name, value):
        if getattr(self, name) == value:
            return
        setattr(self, name, value)
        if name == "current_stage":
            self.phase = "unknown"
            self._invalidate_scan()
            self._reset_shop()
        self.schedule_refresh()

    def set_setting(self, name, value):
        if name not in PREFERENCE_KEYS or getattr(self, name) == value:
            return
        setattr(self, name, value)
        if name == "topmost":
            self.ui.set_topmost(value)
        elif name == "slot_override":
            self.detected_slots = None
            self._invalidate_scan()
            self._limit_fixed()
        self._persist()
        self.schedule_refresh()

    def schedule_refresh(self):
        if not self.refresh_timer.isActive():
            self.refresh_timer.start()

    def _invalidate_scan(self):
        self.scan_generation += 1
        self.last_scan = 0.0

    def _reset_shop(self):
        self.seen.clear()
        self.skipped.clear()
        self.fixed.clear()
        self._clear_shop_detection()

    def _clear_shop_detection(self):
        self._shop_revision += 1
        self._part_ocr.clear()
        self.matches = self.last_signature = self.affix_matches = self.limited_relic_matches = ()
        self.scan_area = None
        self.overlay.hide()

    def _reset_match(self):
        self._invalidate_scan()
        self._reset_shop()
        self.clear_preorder_items()
        self.inventory.clear()
        self.stacks.clear()
        self.history.clear()
        self.manual_relics.clear()
        self.gsi_relics.clear()
        self._screen_relics.clear()
        self._manual_collection_hero = None
        self._collection_restored.clear()
        self._previous_souvenirs.clear()
        self._souvenir_misses.clear()
        self._relic_exclusions.clear()
        self.detected_slots = None
        self.current_stage, self.next_override, self.phase = 0, None, "unknown"

    def refresh(self):
        self.refresh_timer.stop()
        context = None
        if self.next_stage in self.stage_names:
            context = AugmentContext(
                hero_key=self.hero_key, next_stage=self.next_stage, luck=self.luck,
                legendary_pity=self.pity, ascension=self.ascension, has_shard=self.shard,
                has_scepter=self.scepter, owned_souvenirs=self.relics,
                ability_affix_stacks=self.stacks.get(self.hero_key, {}),
                shop_augment_rolls=self.rolls, include_scroll_vendor=self.vendor,
                has_active_item=self.active_item, scroll_affected_by_luck=self.scroll_luck,
            )
        if context != self._forecast_context:
            self.forecast = forecast_augments(self.data, context) if context else None
            self._forecast_context = context

        stage = self.current_stage or min(self.next_stage, max(self.stage_names))
        shop_context = (
            self.hero_key, stage, self.gold, self.shop_slots, frozenset(self.inventory.items()),
            frozenset(self.seen), frozenset(self.skipped), frozenset(self.fixed), self.manual_refresh,
        )
        if self._shop_context != shop_context:
            weights = shop_weights(
                self.data, self.hero_key, stage, self.gold, inventory=self.inventory,
                seen=self.seen, skipped=self.skipped, fixed=self.fixed, manual=self.manual_refresh,
            )
            self.chances = estimate_marginals(weights, slots=self.shop_slots, fixed=sorted(self.fixed), trials=10000)
            self.limited = limited_offers(self.data, stage, self.gold)
            self._shop_context = shop_context
        self._update_preorders(stage)
        self.ui.refresh_header()
        self.ui.views.refresh()
        self._highlight(get_dota_client_area())
        self._hud_state = None

    def plan(self, key):
        context = (frozenset(self.inventory.items()), frozenset(self.visible_items))
        if getattr(self, "_plan_context", None) != context:
            self.plans.clear()
            self._plan_context = context
        if key not in self.plans:
            self.plans[key] = purchase_plan(self.data, key, self.inventory, available=self.visible_items)
        return self.plans[key]

    def item_name(self, key):
        row = self.data["items"].get(key) or self.data["relics"].get(key)
        if row:
            return row["name"]
        if key.startswith("item_recipe_"):
            result = self.data["items"].get("item_" + key.removeprefix("item_recipe_"))
            return f"{result['name']}图纸" if result else "图纸"
        return "图纸" if key.startswith("recipe_scroll") else key

    def _missing_parts(self, key):
        entry, = plan_preorder_queue(self.data, (key,), self.inventory)
        return self._scannable_parts(entry)

    @staticmethod
    def _scannable_parts(entry):
        parts = set(entry.missing_parts)
        if entry.plan.scrolls or any(part.startswith(("recipe_scroll", "item_recipe_")) for part in parts):
            parts.add("recipe_scroll")
        return parts

    def _update_preorders(self, stage=None):
        if not self.preorder_items:
            self.preorder_entries = self.purchase_recommendations = ()
            self._preorder_context = None
            return

        if stage is None:
            stage = self.current_stage or min(self.next_stage, max(self.stage_names))
        # The top row is a preview. Purchase cards appear below it or in the limited strip.
        visible = tuple(sorted(self.preorder_buyable_items))
        items = self.data["items"]
        discount = self.data["shopRules"]["limitedDiscount"]
        limited_prices = {}
        for icon in self.matches:
            cost = items.get(icon.item, {}).get("cost")
            if icon.kind == "limited" and cost is not None:
                limited_prices[icon.item] = int(cost * (100 - discount) / 100)
        seen, skipped, fixed = frozenset(self.seen), frozenset(self.skipped), tuple(sorted(self.fixed))
        context = (
            self.hero_key, stage, self.gold, self.shop_slots, tuple(self.preorder_items),
            frozenset(self.inventory.items()), seen, skipped, fixed, self.manual_refresh,
            bool(self.matches), visible, frozenset(limited_prices.items()),
        )
        if context == self._preorder_context:
            return

        prices = {item: limited_prices.get(item, items.get(item, {}).get("cost")) for item in visible}
        self.preorder_entries = plan_preorder_queue(self.data, self.preorder_items, self.inventory, available=prices)
        self.purchase_recommendations = ()
        if visible or not self.matches:
            self.purchase_recommendations = recommend_shop_purchases(
                self.data, self.hero_key, stage, self.gold, self.preorder_items, self.inventory,
                visible_shop_items=visible, shop_slots=self.shop_slots, seen=seen, skipped=skipped,
                fixed=fixed, manual=self.manual_refresh, limited_prices=limited_prices,
            )
        self._preorder_context = context
        self._hud_state = None

    def toggle_item(self, key):
        if key in self.preorder_items:
            self.preorder_items.remove(key)
        elif len(self.preorder_items) >= MAX_PREORDER_ITEMS:
            self.ui.set_status("最多按顺序预购 6 件装备，请先移出一件。")
            return
        else:
            self.preorder_items.append(key)
        self._preorder_changed()

    def move_preorder_item(self, key, delta):
        rank = self.preorder_rank(key)
        if rank is None or delta not in (-1, 1) or not 1 <= rank + delta <= len(self.preorder_items):
            return
        self.preorder_items.insert(rank + delta - 1, self.preorder_items.pop(rank - 1))
        self._preorder_changed()

    def clear_preorder_items(self):
        if self.preorder_items:
            self.preorder_items.clear()
            self.preorder_entries = self.purchase_recommendations = ()
            self._preorder_context = None
            self._preorder_changed()

    def preorder_rank(self, key) -> int | None:
        if key in self.preorder_items:
            return self.preorder_items.index(key) + 1
        return None

    def _preorder_changed(self):
        self.last_scan = 0.0
        self._hud_state = None
        self.schedule_refresh()

    def toggle_affix(self, key, hero_key=None):
        self._toggle_watch("affixes", key, hero_key)

    def toggle_watch_relic(self, key, hero_key=None):
        self._toggle_watch("relics", key, hero_key)

    def _toggle_watch(self, collection, key, hero_key):
        scope = self.hero_key if hero_key is None else hero_key
        common = getattr(self._common_watches, collection)
        if hero_key is None and key in common:
            specific = self._hero_watches.get(scope)
            if specific is None or key not in getattr(specific, collection):
                scope = COMMON_HERO_KEY
        watches = self._common_watches if scope == COMMON_HERO_KEY else self._hero_watches.setdefault(scope, HeroWatches())
        getattr(watches, collection).symmetric_difference_update({key})
        self._hero_watches_changed(scope)

    def clear_hero_watches(self, hero_key):
        if hero_key == COMMON_HERO_KEY:
            self._common_watches = HeroWatches()
        else:
            self._hero_watches.pop(hero_key, None)
        self._hero_watches_changed(hero_key)

    def _hero_watches_changed(self, hero_key):
        if hero_key in (COMMON_HERO_KEY, self.hero_key):
            self._invalidate_scan()
            self.last_ocr_scan = 0.0
            self._part_ocr.clear()
            self.affix_matches = tuple(hit for hit in self.affix_matches if hit[0] in self.affixes_watched)
            self.limited_relic_matches = tuple(
                hit for hit in self.limited_relic_matches if hit[0] in self.relics_watched
            )
        self._persist()
        self.schedule_refresh()

    def toggle_relic(self, key):
        if key in self.relics:
            self.manual_relics.discard(key)
            if key in self.auto_relics:
                self._relic_exclusions.add(key)
        else:
            self._relic_exclusions.discard(key)
            self.manual_relics.add(key)
        self.schedule_refresh()

    def change_stacks(self, key, delta):
        stacks = self.stacks.setdefault(self.hero_key, {})
        stacks[key] = max(0, stacks.get(key, 0) + delta)
        self.schedule_refresh()

    def _limit_fixed(self):
        excess = sorted(self.fixed)[self.shop_slots:]
        if excess:
            self.fixed.difference_update(excess)
            self.ui.set_status("常规槽位减少，已解除固定 " + "、".join(map(self.item_name, excess)))

    def mark_history(self, key, fixed):
        if key not in self.data["items"]:
            return
        target, other = (self.fixed, self.skipped) if fixed else (self.skipped, self.fixed)
        if fixed and key not in target and len(target) >= self.shop_slots:
            self.ui.set_status("固定物品已占满常规商店槽。")
            return
        target.symmetric_difference_update({key})
        if key in target:
            other.discard(key)
        self.schedule_refresh()

    def _load_matcher(self):
        def templates(rows):
            for key, row in rows.items():
                if path := row.get("icon"):
                    try:
                        yield IconTemplate.load(key, ROOT / path)
                    except (OSError, ValueError):
                        continue

        items = dict(self.data["items"])
        items["recipe_scroll"] = {"icon": self.data["meta"].get("recipeIcon")}
        return ShopHighlighter(templates(items), relic_templates=templates(self.data["relics"]))

    def read_screen(self):
        if self.demo:
            self.ui.set_status("离线演示中。恢复 GSI 输入后可启用游戏读屏。")
            return
        self.manual_until = time.monotonic() + 8
        if get_dota_client_area() is None:
            self.ui.set_status("请在 8 秒内切到 Dota 2。")

    def _start_scan(self, area, manual):
        now = time.monotonic()
        self.last_scan = now
        if manual:
            self.manual_until = 0.0
        scan_souvenirs = manual or (now - self.last_souvenir_scan >= SOUVENIR_SCAN_INTERVAL)
        if scan_souvenirs:
            self.last_souvenir_scan = now
        hero = self.data["heroes"][self.hero_key]
        wanted = set()
        for entry in plan_preorder_queue(self.data, self.preorder_items, self.inventory):
            if not entry.completed:
                wanted.add(entry.item)
                wanted.update(self._scannable_parts(entry))
        watched_affix_records = tuple(
            self._affix_by_id[key] for key in self.affixes_watched if key in self._affix_by_id
        )
        request = ScanRequest(
            area, self.scan_generation, manual, dict(self.rectangles), blocked_rect(self.ui, area),
            tuple(self.data["items"].keys()),
            frozenset((*hero["relic"], *hero["flex"], *self.relics)), frozenset(wanted),
            frozenset(self.relics_watched), watched_affix_records,
            self.slot_override, scan_souvenirs,
            frozenset((*hero["relic"], *hero["flex"])) if self.gsi_connected and self.gsi_hero == self.hero_key else frozenset(),
        )
        self.scan_request = request
        self.scan_task = self.work.submit(self._scan, request)

    def _scan(self, request):
        image = capture_client(request.area)
        if self.matcher is None:
            self.matcher = self._load_matcher()
        regions = request.regions
        blocked = request.blocked
        slots = None
        calibrated = {
            key: rect for key, rect in regions.items()
            if key.startswith(("product_", "small_", "limited_"))
        }
        if any(key.startswith("product_") for key in calibrated):
            candidates = {key: rect for key, rect in calibrated.items() if not _overlaps(rect, blocked)}
            product_slots = [key for key in candidates if key.startswith("product_")]
            matched = self.matcher.find_matches(image, candidates)
            matched_products = sum(key.startswith("product_") for key in matched)
            shop_detected = matched_products >= min(2, len(product_slots))
            if shop_detected:
                icons = tuple(
                    DetectedShopIcon(slot, match.name, candidates[slot], match.score,
                                     "part" if slot.startswith("small_") else slot.split("_", 1)[0])
                    for slot, match in matched.items()
                )
                icons = enrich_part_cards(image, icons, blocked)
            else:
                icons = ()
            product_count = sum(key.startswith("product_") for key in calibrated)
            slots = product_count if product_count in (3, 4) else None
        else:
            layout = self.matcher.scan_shop(
                image, product_candidates=request.products, items_catalog=self.data["items"],
                limited_candidates=(*self.data["limited"], *self.data["shopRules"]["limitedAugmentTools"]),
                wanted_components=request.missing, watched_relics=request.watched_relics,
                blocked=blocked, slot_count=request.slot_override or None,
            )
            icons = layout.icons if layout else ()
            slots = layout.slot_count if layout else None

        souvenirs_scanned = bool(request.scan_souvenirs and not icons)
        souvenirs = (
            tuple(self.matcher.scan_souvenirs(image, request.relics, blocked, hero_pool=request.hero_pool))
            if souvenirs_scanned
            else ()
        )
        return ScreenReading(image, icons, souvenirs, slots, souvenirs_scanned)

    def _read_stage(self, image, request, icons=(), revision=0):
        regions, blocked = request.regions, request.blocked
        round_regions = regions.get("round_foreground"), regions.get("round_background")
        stage, phase = None, "unknown"
        if any(round_regions):
            foreground, background = self.ocr.read_candidates(
                image, *(rect if rect and not _overlaps(rect, blocked) else None for rect in round_regions)
            )
            if foreground is not None:
                stage, phase = foreground, "combat"
            elif background is not None:
                stage, phase = background, "backstage"
        elif not any(_overlaps(rect, blocked) for rect in (DEFAULT_HEADER_TITLE, DEFAULT_HEADER_SUBTITLE)):
            completed, phase = self.ocr.read_default_header(image)
            stage = (completed or 0) + 1 if phase == "combat" else completed

        affix_hits = ()
        part_ocr = {}
        limited_relic_hits = ()
        cards = [icon for icon in icons if icon.kind == "part" and icon.card_rect and icon.item in request.missing]
        watched_relic_records = [
            (key, self.data["relics"][key]) for key in request.watched_relics if key in self.data["relics"]
        ]
        if cards or ((request.watched_affix_records or watched_relic_records) and icons):
            lines = self.ocr.recognize_lines(image, SHOP_OCR_REGION)
            if watched_relic_records:
                products = [icon.rect for icon in icons if icon.kind == "product"]
                min_x = max((p.x + p.width for p in products), default=0.64) + 0.04
                limited_relic_hits = tuple(
                    match_limited_relics(lines, watched_relic_records, min_x=min_x, blocked=blocked, image=image)
                )
            remaining = []
            by_card = {icon.slot: [] for icon in cards}
            for line in lines:
                if _overlaps(line.rect, blocked):
                    continue
                x = line.rect.x + line.rect.width / 2
                y = line.rect.y + line.rect.height / 2
                for icon in cards:
                    rect = icon.card_rect
                    if rect.x <= x < rect.x + rect.width and rect.y <= y < rect.y + rect.height:
                        if y >= icon.rect.y + icon.rect.height:
                            by_card[icon.slot].append(line)
                        break
                else:
                    remaining.append(line)
            positive_records = [row for row in request.watched_affix_records if row.get("category") != "eldritch"]
            for slot, card_lines in by_card.items():
                curse = False
                positive_lines = []
                for line in card_lines:
                    txt = line.text
                    if re.search(r"折扣|discount", txt, re.I):
                        continue
                    is_benign_reduction = bool(re.search(r"冷却|cooldown|魔耗|魔法消耗|mana|施法|间隔|cast", txt, re.I))
                    is_curse_stat = bool(re.search(
                        r"(?:力量|敏捷|智力|全属性|护甲|魔抗|魔法抗性|移速|移动速度|攻速|攻击速度|攻击力|生命|魔法值|闪避|吸血|技能增强)[^0-9+\-－−]{0,4}[−－-]\s*\d",
                        txt,
                    ))
                    if re.search(r"邪异|邪異|eldritch", txt, re.I) or (is_curse_stat and not is_benign_reduction):
                        curse = True
                    else:
                        positive_lines.append(line)
                text = "".join(line.text.replace(" ", "") for line in positive_lines)
                positive = bool(re.search(r"普通|罕见|稀有|史诗|传说|[+＋]\d", text))
                positive |= any(label in text for label in self._positive_labels)
                watched = bool(match_watched_affixes(positive_lines, positive_records, image=image))
                part_ocr[slot] = curse, positive, watched
            affix_hits = tuple(match_watched_affixes(remaining, request.watched_affix_records, image=image))
        return stage, phase, affix_hits, part_ocr, limited_relic_hits, revision

    def _finish_ocr(self, task, request, area):
        if request.area != area or request.generation != self.scan_generation or self.calibrating:
            return
        try:
            stage, phase, affix_hits, part_ocr, limited_relic_hits, revision = task.result()
        except (RuntimeError, OSError) as exc:
            error = str(exc)
            if request.manual or error != self._ocr_error:
                self.ui.set_status(f"关卡 OCR　{error}")
            self._ocr_error = error
            return
        changed = False
        if revision == self._shop_revision:
            self._part_ocr = part_ocr
            self.affix_matches = affix_hits if self.matches else ()
            self.limited_relic_matches = limited_relic_hits if self.matches else ()
            self._highlight(area)
        else:
            self.last_ocr_scan = 0.0
        if phase != "unknown" and (stage is None or stage >= self.current_stage):
            changed |= self.phase != phase
            self.phase = phase
            if stage in self.stage_names and stage > self.current_stage:
                self.current_stage = stage
                self.seen.clear()
                self.skipped.clear()
                self.fixed.clear()
                changed = True
            if changed:
                self.schedule_refresh()
        if request.manual or self._ocr_error:
            parts = []
            if stage in self.stage_names:
                parts.append(f"关卡 {self.stage_names[stage]}")
            if affix_hits:
                parts.append(f"命中关注词条 {len(affix_hits)} 处")
            if parts:
                self.ui.set_status("  ·  ".join(parts))
        self._ocr_error = ""

    def _finish_scan(self, task, request, area):
        if request.area != area or request.generation != self.scan_generation or self.calibrating:
            return
        try:
            result = task.result()
        except (RuntimeError, OSError, ValueError) as exc:
            self._clear_shop_detection()
            if request.manual:
                self.ui.set_status(f"读屏未完成　{exc}")
            return

        signature = tuple(sorted((icon.slot, icon.item) for icon in result.icons))
        shop_changed = signature != self.last_signature
        shop_open = bool(result.icons)
        self.matches = result.icons
        if shop_changed:
            self._shop_revision += 1
            self._part_ocr.clear()
            self.affix_matches = ()
            self.limited_relic_matches = ()
        if not shop_open and (self.affix_matches or self.limited_relic_matches):
            self.affix_matches = ()
            self.limited_relic_matches = ()
        now = time.monotonic()
        if self.ocr_task is None and (
            request.manual
            or (shop_open and (shop_changed or now - self.last_ocr_scan >= OCR_SCAN_INTERVAL))
        ):
            self.last_ocr_scan = now
            self.ocr_request = request
            self.ocr_task = self.ocr_work.submit(self._read_stage, result.image, request, result.icons, self._shop_revision)
        changed = False
        self.scan_area = area
        if result.slots and result.slots != self.detected_slots:
            self.detected_slots = result.slots
            self._limit_fixed()
            changed = True

        before_relics = self.auto_relics
        if result.souvenirs_scanned or (request.scan_souvenirs and result.souvenirs):
            # Match against all artwork for confidence, then reject other heroes'
            # items before either observation can reach the ownership model.
            detected = hero_targets(self.data, self.hero_key, {
                icon.item for icon in result.souvenirs if icon.kind == "souvenir"
            })
            confirmed = detected if request.manual else detected & self._previous_souvenirs
            if not result.icons:
                self._record_acquired(detected & self._previous_souvenirs)
            self._screen_relics.update(confirmed)
            self._previous_souvenirs = detected
            for item in detected:
                self._souvenir_misses.pop(item, None)
            if not _overlaps(SOUVENIR_ROI, request.blocked):
                miss_limit = 3 if detected else 4
                for item in tuple(self._screen_relics - detected):
                    misses = self._souvenir_misses.get(item, 0) + 1
                    if misses >= miss_limit:
                        self._screen_relics.discard(item)
                        self._souvenir_misses.pop(item, None)
                    else:
                        self._souvenir_misses[item] = misses
        changed |= before_relics != self.auto_relics

        if shop_changed:
            old_products = {item for slot, item in self.last_signature if slot.startswith("product_")}
            visible_products = {icon.item for icon in result.icons if icon.kind == "product"}
            self.seen.update(old_products - visible_products)
            previous = set(self.last_signature)
            self.last_signature = signature
            when = datetime.now().strftime("%H:%M:%S")
            stage_label = self.stage_names.get(self.current_stage, "待识别")
            for icon in result.icons:
                if (icon.slot, icon.item) not in previous:
                    index = icon.slot.split("_")[1]
                    slot = SLOT_LABELS[icon.kind]
                    if index.isdecimal():
                        slot = f"{slot} {index}"
                    self.history.append((when, stage_label, slot, icon.item, icon.score))
            changed = True
        self._update_preorders()
        self._highlight(area)
        if changed:
            self.schedule_refresh()
        if request.manual:
            self.ui.set_status(f"商店 {len(result.icons)} 个图标  ·  纪念品 {len(result.souvenirs)} 件")

    def _highlight(self, area):
        if (area is None or self.scan_area != area or self.calibrating
                or not self.highlight_enabled
                or not self.matches):
            self.overlay.hide()
            return
        self._update_preorders()
        targets = {}
        for entry in self.preorder_entries:
            if not entry.completed:
                targets.setdefault(entry.item, (entry.rank, True))
                for part in self._scannable_parts(entry):
                    targets.setdefault(part, (entry.rank, False))
        polluters = {
            row.item for row in self.purchase_recommendations if row.action == "secondary_part_pollutes"
        }
        gold, styled, styled_cards = [], [], []
        missing = self.collection_targets

        def mark_relic(key, rect):
            if key in missing:
                styled.append((rect, "collection", "未收集 · " + self.item_name(key)))
            elif key in self.relics_watched:
                gold.append(rect)

        for icon in self.matches:
            if icon.kind == "limited_relic" and icon.item in self.relics_watched:
                mark_relic(icon.item, icon.rect)
            if icon.kind not in ("part", "limited", "recipe") or icon.item not in targets:
                continue
            rank, finish = targets[icon.item]
            if icon.kind == "part" and icon.card_rect:
                styled_cards.append(icon.card_rect)
            if icon.kind == "recipe":
                style = "recipe_ready"
            elif icon.item in polluters:
                style = "pollute_part"
            elif icon.kind == "limited" and finish:
                style = "limited_watched"
            elif icon.kind == "part" and icon.card_rect:
                curse, positive, wanted = self._part_ocr.get(icon.slot, (False, False, False))
                curse |= icon.has_eldritch
                positive |= icon.has_positive_affix
                if curse:
                    style = "eldritch_with_watched" if wanted else "eldritch_with_affix" if positive else "eldritch_only"
                else:
                    style = "watched_clean" if wanted else "unwanted_affix" if positive else "pure"
            else:
                style = "watched_clean" if finish else "missing"
            styled.append((icon.rect, style, f"#{rank} {_OUTLINES[style][2]}"))
        for key, rect in self.limited_relic_matches:
            mark_relic(key, rect)
        # The matcher expands OCR clusters beyond the actual glyphs. Suppress
        # duplicate outlines when an expanded box centers inside a drawn card.
        affix_boxes = []
        products = [icon.rect for icon in self.matches if icon.kind == "product"]
        for _, rect in self.affix_matches:
            x, y = rect.x + rect.width/2, rect.y + rect.height/2
            if not any(box.x <= x < box.x+box.width and box.y <= y < box.y+box.height for box in styled_cards):
                if not any(_overlaps(rect, preview) for preview in products):
                    affix_boxes.append(rect)
        if styled:
            self.overlay.show_for(area, gold, (), affix_boxes, styled_boxes=styled)
        elif gold or affix_boxes:
            self.overlay.show_for(area, gold, (), affix_boxes)
        else:
            self.overlay.hide()

    def _update_game_windows(self, area):
        self._highlight(area)
        if area is None or not self.hud_mode or self.calibrating:
            self.hud.hide()
            self._hud_state = None
            return
        if self._hud_state == area:
            return
        self._hud_state = area
        relic_icons = [
            self.ui.icon(self.data["relics"][key]["icon"], 24, 24) for key in sorted(self.relics)
        ]
        equipment = []
        if self.collection_targets:
            equipment.append("未收集  " + "、".join(map(self.item_name, sorted(self.collection_targets))))
        for entry in self.preorder_entries:
            label = f"#{entry.rank} {self.item_name(entry.item)}"
            if entry.completed:
                equipment.append(f"{label}  ✓ 已合成")
                continue
            odds = self.chances.get(entry.item, self.limited.equipment_slot_probabilities.get(entry.item, 0))
            plan = entry.plan
            counts = {**plan.purchases, **plan.missing, **plan.scrolls}
            missing = "、".join(f"{self.item_name(part)}×{count}" for part, count in counts.items())
            equipment.append(f"{label}  {odds:.1%}  ·  {missing or '缺件已齐'}")
        relic_offers = (
            {icon.item for icon in self.matches if icon.kind == "limited_relic"}
            | {key for key, _ in self.limited_relic_matches}
        ) & self.relics_watched
        if relic_offers:
            equipment.append("关注纪念品特惠  " + "、".join(map(self.item_name, sorted(relic_offers))))
        hit, affixes = 0.0, []
        if self.forecast:
            hit = self.forecast.watched_hit_probability(self.affixes_watched)
            watched = (row for row in self.forecast.affix_odds if row.id in self.affixes_watched)
            rows = sorted(watched, key=lambda row: -row.next_probability)[:3]
            affixes = [f"{row.name}  {row.next_probability:.1%}" for row in rows]
        stage = self.stage_names.get(self.next_stage, "已结束")
        self.hud.show_for(area, f"下一轮 {stage}", relic_icons, equipment, f"关注强化命中  {hit:.1%}", affixes)

    def toggle_hud(self):
        self.hud_mode = not self.hud_mode
        self._update_game_windows(get_dota_client_area())

    def load_demo(self):
        self.demo = True
        if self.gsi is not None:
            self.gsi.stop()
            self.gsi = None
        self._reset_match()
        self.hero_key = "lina" if "lina" in self.data["heroes"] else self.hero_key
        self.current_stage, self.gold, self.luck, self.phase = 5, 3400, 25.0, "backstage"
        self.rolls, self.pity, self.ascension, self.shard, self.scepter = 3, 2, 1, True, False
        self.connection, self.gsi_connected = "离线演示", False
        self.inventory = Counter(("item_blink", "item_point_booster", "item_quarterstaff"))
        hero = self.data["heroes"][self.hero_key]
        self.manual_relics = set(hero["relic"][:1])
        when = datetime.now().strftime("%H:%M:%S")
        self.history = [(when, self.stage_names[5], "演示", key, 1.0) for key in hero["normal"][:3]]
        self.schedule_refresh()

    def resume_gsi(self):
        if self.demo:
            self.demo = False
            self.gsi_last = self.gsi_hero = self.gsi_has_shard = self.gsi_has_scepter = None
            self._reset_match()
            self.connection = "等待 GSI"
            self.shard = self.scepter = False
            self.gold, self.luck, self.ascension, self.pity = 0, 0.0, 0, 0
            self._start_gsi()
            self.schedule_refresh()

    def open_settings(self):
        if self.settings_window is None:
            self.settings_window = SettingsDialog(self, self.ui)
        self.settings_window.show()
        self.settings_window.raise_()
        self.settings_window.activateWindow()

    def open_guide(self):
        parent = self.settings_window if self.settings_window and self.settings_window.isVisible() else self.ui
        guide = SetupGuide(self, parent)
        if guide.exec() and self.settings.pop("guidePending", False):
            self._persist()
        guide.deleteLater()

    def install_gsi(self, parent):
        try:
            save_settings(self.settings, self._settings_path)
            config = install_gsi_config(self.settings["token"])
        except (OSError, ValueError) as exc:
            QMessageBox.critical(parent, "安装 GSI 配置", str(exc))
            return False
        else:
            QMessageBox.information(parent, "GSI 配置已写入", f"{config}\n\n添加启动项后重启 Dota 2。")
            return True

    def copy_launch_arg(self):
        QApplication.clipboard().setText("-gamestateintegration")
        self.ui.set_status("已复制 Steam 启动选项。")

    def begin_calibration(self):
        if self.calibrating:
            return
        self.calibrating = True
        self._invalidate_scan()
        self.overlay.hide()
        self.hud.hide()
        if self.settings_window:
            self.settings_window.hide()
        self.ui.hide()
        QTimer.singleShot(3000, self._capture_calibration)

    def _capture_calibration(self):
        if self._closing:
            return
        try:
            area = get_dota_client_area()
            if area is None:
                raise RuntimeError("请在 3 秒内切回 Dota 2。")
            image = capture_client(area)
        except (RuntimeError, OSError) as exc:
            self.ui.set_status(f"无法校准　{exc}")
            self._finish_calibration()
            return
        self.ui.show()
        dialog = self.calibration_dialog = CalibrationDialog(self.ui, image, self.rectangles, self._save_calibration)
        dialog.finished.connect(self._finish_calibration)
        dialog.open()

    def _finish_calibration(self):
        self.calibration_dialog = None
        self.calibrating = False
        self.ui.show()
        if self.settings_window:
            self.settings_window.show()

    def _save_calibration(self, rectangles):
        self.rectangles = dict(rectangles)
        self._invalidate_scan()
        self._reset_shop()
        self.detected_slots = None
        self._persist()
        self.schedule_refresh()
        self.ui.set_status(f"已保存 {len(rectangles)} 个校准区域。" if rectangles else "已恢复免校准识别。")

    def clear_calibration(self):
        self._save_calibration({})

    def close(self):
        if self._closing:
            return
        self._closing = True
        self.tick_timer.stop()
        self.refresh_timer.stop()
        self._persist()
        if self.gsi is not None:
            self.gsi.stop()
        self.overlay.close()
        self.hud.close()
        self.work.shutdown(wait=False)
        self.ocr_work.submit(self.ocr.close)
        self.ocr_work.shutdown(wait=False)


def main(argv=None):
    if getattr(sys, "frozen", False):
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
    parser = argparse.ArgumentParser(description="Dota 2 迷乱奇境助手")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--demo", action="store_true", help="载入离线演示")
    modes.add_argument("--setup", action="store_true", help="自动定位 Steam Dota 2 并安装 GSI 配置")
    args = parser.parse_args(argv)
    settings = read_settings()
    if args.setup:
        try:
            save_settings(settings)
            path = install_gsi_config(settings["token"])
        except (OSError, ValueError) as exc:
            print(f"安装 GSI 配置失败　{exc}", file=sys.stderr)
            return 1
        print(f"已安装 {path}\nSteam 启动项　-gamestateintegration")
        return 0
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Dota 2 迷乱奇境助手")
    icon_path = ROOT / "assets" / "app.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        message = f"无法载入同步数据　{exc}\n请先运行 scripts/sync_data.py。"
        if getattr(sys, "frozen", False):
            QMessageBox.critical(None, "Dota 2 迷乱奇境助手", message)
        else:
            print(message, file=sys.stderr)
        return 1
    controller = AssistantApp(data, settings, demo=args.demo)
    app.aboutToQuit.connect(controller.close)
    controller.ui.show()
    if not args.demo and settings.get("guidePending"):
        QTimer.singleShot(0, controller.open_guide)
    return app.exec()
