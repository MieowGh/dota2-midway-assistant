"""Coordinates the window, live inputs, and model forecasts."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
from queue import Empty, SimpleQueue
import secrets
import sys
import time
import tkinter as tk
from tkinter import messagebox, ttk

from .augment_model import AugmentContext, forecast_augments
from .gsi import GSIServer, install_gsi_config
from .round_ocr import RoundOcr
from .screen import (
    GlobalHotkeys, NormalizedRect, capture_client, enable_per_monitor_dpi, get_dota_client_area,
)
from .shop_highlight import ClickThroughOverlay, IconTemplate, ShopHighlighter
from .shop_model import estimate_marginals, limited_offers, purchase_plan, shop_weights
from .ui import AssistantUI, CalibrationDialog, Hud, POOLS, TIERS, percent, replace_rows, selected

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / "settings.json"
DATA = ROOT / "data" / "midway_data.json"
GSI_TIMEOUT = 10
SCAN_INTERVAL = 4


def read_settings():
    try:
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    if not settings.get("token"):
        settings["token"] = secrets.token_urlsafe(24)
    return settings


def save_settings(settings):
    temporary = SETTINGS.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(SETTINGS)


def number(variable, default=0, kind=int):
    try:
        result = kind(variable.get())
        return result if 0 <= result < float("inf") else default
    except (ValueError, OverflowError):
        return default


class AssistantApp:
    def __init__(self, root, data, settings, demo=False):
        self.root, self.data, self.settings = root, data, settings
        self.inbox = SimpleQueue()
        self.work = ThreadPoolExecutor(max_workers=1, thread_name_prefix="midway-scan")
        self.ocr = RoundOcr(stage_names={row["index"]: row["name"] for row in data["stages"]})
        self.overlay = ClickThroughOverlay(root)
        self.hud = Hud(root)
        self.hotkeys = None
        self.gsi = None
        self.gsi_last = None
        self.gsi_hero = None
        self.gsi_has_shard = None
        self.gsi_has_scepter = None
        self.gsi_relics = set()
        self.inventory = Counter()
        self.relics = set()
        self.items_watched = set(settings.get("watchedItems", ()))
        self.affixes_watched = set(settings.get("watchedAffixes", ()))
        self.stacks = {}
        self.history = []
        self.seen, self.skipped, self.fixed = set(), set(), set()
        self.matches = {}
        self.scan_area = None
        self.last_signature = ()
        self.scan_task = None
        self.last_scan = 0

        self.refresh_job = None
        self.forecast = None
        self.shop_context = None
        self.hud_mode = False
        self.hidden = False
        self.demo = False
        self.calibrating = False
        self.settings_window = None
        self.highlight_enabled = tk.BooleanVar(value=settings.get("highlight", True))
        self.auto_scan = tk.BooleanVar(value=settings.get("autoScan", True))
        self.rectangles = {}
        for key, value in settings.get("regions", {}).items():
            try:
                self.rectangles[key] = NormalizedRect.from_value(value)
            except (ValueError, TypeError):
                continue
        self.matcher = None
        self.ui = AssistantUI(root, data, ROOT, self)
        self.affix_data = {row["id"]: row for row in data["affixes"]}
        self.stage_names = {index: label for label, index in self.ui.stage_labels.items()}
        if demo:
            self.load_demo()
        else:
            self._start_gsi()
        if sys.platform == "win32":
            self.hotkeys = GlobalHotkeys(lambda action: self.inbox.put(("hotkey", action)))
            try:
                self.hotkeys.start()
            except OSError as exc:
                self.hotkeys.close()
                self.hotkeys = None
                self.ui.footer.set(f"全局快捷键不可用　{exc}")
        self.refresh()
        self.root.after(180, self._tick)

    def _start_gsi(self):
        try:
            self.gsi = GSIServer(self.settings["token"], lambda state: self.inbox.put(("gsi", state)))
            self.gsi.start()
        except OSError as exc:
            self.ui.connection.set("GSI 端口不可用")
            self.ui.footer.set(str(exc))

    def _persist(self):
        self.settings.update(watchedItems=sorted(self.items_watched), watchedAffixes=sorted(self.affixes_watched),
                             highlight=self.highlight_enabled.get(), autoScan=self.auto_scan.get(),
                             regions={key: rect.as_list() for key, rect in self.rectangles.items()})
        try:
            save_settings(self.settings)
        except OSError as exc:
            self.ui.footer.set(f"无法写入本地设置　{exc}")

    def _tick(self):
        while True:
            try:
                event, argument = self.inbox.get_nowait()
            except Empty:
                break
            if event == "gsi":
                self._on_gsi(argument)
            elif event == "hotkey":
                {"scan": self.read_screen, "toggle_hud": self.toggle_hud,
                 "toggle_visibility": self.toggle_visibility}[argument]()
        now = time.monotonic()
        if self.gsi_last is not None and not self.demo and now - self.gsi_last > GSI_TIMEOUT:
            self.ui.connection.set("GSI 暂无新报文")
        if self.scan_task is not None and self.scan_task.done():
            task, self.scan_task = self.scan_task, None
            self._finish_scan(task)
        area = get_dota_client_area() if sys.platform == "win32" else None
        if self.hud_mode and not self.hidden and area is not None:
            self._show_hud(area)
        else:
            self.hud.hide()
        if area is None or self.scan_area != area or self.hidden or not self.highlight_enabled.get():
            self.overlay.hide()
        if (area is not None and not self.hidden and not self.calibrating and self.rectangles
                and self.auto_scan.get() and now - self.last_scan >= SCAN_INTERVAL):
            self._start_scan(area)
        self.root.after(180, self._tick)

    def _on_gsi(self, state):
        if self.demo:
            return
        self.gsi_last = time.monotonic()
        self.ui.connection.set("GSI 已连接")
        if state.hero_id and state.hero_id != self.gsi_hero:
            if self.gsi_hero:
                self.relics.clear()
                self.gsi_relics.clear()
                self.gsi_has_shard = self.gsi_has_scepter = None
                self.ui.shard.set(False)
                self.ui.scepter.set(False)
                self._reset_shop()
            self.gsi_hero = state.hero_id
            label = next((name for name, key in self.ui.hero_labels.items() if key == state.hero_id), None)
            if label:
                self.ui.hero.set(label)
        if state.gold is not None and self.ui.gold.get() != str(state.gold):
            self.ui.gold.set(str(state.gold))
        if state.items_available:
            inventory = Counter(item for item in (*state.inventory, *state.stash)
                                if not item.startswith("item_dark_carnival_relic_"))
            if self.inventory != inventory:
                self.inventory = inventory
                self.schedule_refresh()
            reported = set(state.relics)
            if reported != self.gsi_relics:
                self.relics.difference_update(self.gsi_relics - reported)
                self.relics.update(reported - self.gsi_relics)
                self.gsi_relics = reported
                self.schedule_refresh()
        if state.shard_available and self.gsi_has_shard != state.has_shard:
            self.gsi_has_shard = state.has_shard
            self.ui.shard.set(state.has_shard)
        if state.scepter_available and self.gsi_has_scepter != state.has_scepter:
            self.gsi_has_scepter = state.has_scepter
            self.ui.scepter.set(state.has_scepter)

    @property
    def hero_key(self):
        return self.ui.hero_labels[self.ui.hero.get()]

    @property
    def current_stage(self):
        return self.ui.stage_labels.get(self.ui.current.get(), 0)

    def preferred_next(self):
        return self.ui.stage_labels.get(self.ui.next_stage.get(), self.current_stage + 1)

    def schedule_refresh(self):
        if self.refresh_job is None:
            self.refresh_job = self.root.after(120, self.refresh)

    def _reset_shop(self):
        self.seen.clear()
        self.skipped.clear()
        self.fixed.clear()
        self.matches.clear()
        self.last_signature = ()
        self.overlay.hide()

    def stage_changed(self):
        self._reset_shop()
        self.schedule_refresh()

    def hero_changed(self):
        self._reset_shop()
        self.schedule_refresh()

    def refresh(self):
        self.refresh_job = None
        ui = self.ui
        hero_key = self.hero_key
        stage = self.current_stage or min(self.preferred_next(), len(self.stage_names))
        hero = self.data["heroes"][hero_key]
        next_stage = self.preferred_next()
        if next_stage in self.stage_names:
            context = AugmentContext(
                hero_key=hero_key, next_stage=next_stage, luck=number(ui.luck, kind=float),
                legendary_pity=number(ui.pity), ascension=number(ui.ascension),
                has_shard=ui.shard.get(), has_scepter=ui.scepter.get(), owned_souvenirs=self.relics,
                ability_affix_stacks=self.stacks.get(hero_key, {}),
                shop_augment_rolls=number(ui.rolls, 3),
                include_scroll_vendor={"启用卷轴": True, "关闭卷轴": False}.get(ui.vendor.get()),
                has_active_item=ui.active_item.get(), scroll_affected_by_luck=ui.scroll_luck.get(),
            )
            self.forecast = forecast_augments(self.data, context)
        else:
            self.forecast = None
        self._render_forecast(next_stage)
        self._render_equipment(hero, stage)
        self._render_relics(hero)
        self._render_history()
        self._highlight()

    def _render_forecast(self, stage):
        ui, forecast = self.ui, self.forecast
        for i, (bar, var) in enumerate(zip(ui.tier_bars, ui.tier_vars)):
            shop = forecast.shop_tier_probs[i + 1] if forecast else 0
            scroll = forecast.scroll_tier_probs[i + 1] if forecast else 0
            bar["value"] = shop * 100
            var.set(f"商店 {percent(shop)}  ·  卷轴 {percent(scroll)}")
        hits = forecast.watched_hit_probability(self.affixes_watched) if forecast else 0
        watched_here = sum(1 for row in forecast.affix_odds if row.id in self.affixes_watched) if forecast else 0
        ui.watch_rate.set(f"关注强化命中 {percent(hits)}   ·   当前英雄 {watched_here} 条")
        if forecast:
            vendor = "有卷轴商人" if forecast.has_scroll_vendor else "无卷轴商人"
            eldritch = "  ·  邪异已开放" if forecast.eldritch_active else ""
            ui.forecast_note.set(f"{self.stage_names[stage]}  ·  {vendor}  ·  协同上限 {forecast.synergy_cap:g}{eldritch}")
        else:
            ui.forecast_note.set("下一轮超出已收录关卡")
        groups = forecast.group_odds if forecast else ()
        replace_rows(ui.groups, (
            (row.key, (row.label, row.stacks, "锁定" if row.locked else f"{row.weight:.2f}",
                       percent(row.next_probability)), "", ("locked",) if row.locked else ())
            for row in groups if row.category != "souvenir" or not row.locked
        ))
        query, pool = ui.search.get().strip().casefold(), ui.pool.get()
        rows = []
        for row in sorted(forecast.affix_odds if forecast else (), key=lambda result: -result.next_probability):
            data = self.affix_data[row.id]
            category = POOLS.get(data["pool"], data["category"])
            watched = row.id in self.affixes_watched
            if pool != "全部分类" and (pool != ("已关注" if watched else "") and pool != category):
                continue
            if query and query not in f'{row.name} {row.id} {data["target"]} {data["description"]}'.casefold():
                continue
            rows.append((row.id, (("★ " if watched else "") + row.name, category, percent(row.shop_probability),
                                  percent(row.scroll_probability), percent(row.next_probability)),
                         "", ("watched",) if watched else ()))
        replace_rows(ui.affixes, rows)
        self.show_affix_detail(selected(ui.affixes))

    def show_affix_detail(self, key):
        data = self.affix_data.get(key)
        row = next((row for row in self.forecast.affix_odds if row.id == key), None) if self.forecast else None
        if not data or not row:
            self.ui.write_details(self.ui.affix_detail, "选择一条强化查看阶级概率、费用和数值。")
            return
        status = "  ·  禁用掉落" if data["dropDisabled"] else ""
        lines = [f'{row.name}  ·  {data["target"]}{status}', row.lock_reason, data["description"]]
        for tier, label in enumerate(TIERS, 1):
            odds = row.per_tier.get(tier)
            if not odds:
                lines.append(f"{tier} 阶 {label}　—")
                continue
            lines.append(f"{tier} 阶 {label}　商店 {percent(odds.shop_probability)} / {odds.shop_fee} 金　"
                         f"卷轴 {percent(odds.scroll_probability)} / {odds.scroll_fee} 金　"
                         f"下轮 {percent(odds.next_probability)}")
        for stat in row.stats:
            values = stat.get("values", ())
            formatted = " / ".join(map(str, values)) if isinstance(values, (list, tuple)) else str(values)
            lines.append(f'{stat.get("label", stat.get("key", ""))}　{formatted}')
        self.ui.write_details(self.ui.affix_detail, "\n".join(filter(None, lines)))

    def change_stacks(self, key, delta):
        if not self.forecast or key == "item" or key in self.data["relics"]:
            return
        row = next((row for row in self.forecast.group_odds if row.key == key), None)
        if row:
            self.stacks.setdefault(self.hero_key, {})[key] = max(0, row.stacks + delta)
            self.schedule_refresh()

    def _render_equipment(self, hero, stage):
        ui = self.ui
        gold = number(ui.gold)
        visible = set(self.matches.values()) | self.fixed
        context = (self.hero_key, stage, gold, frozenset(self.inventory.items()), frozenset(self.seen),
                   frozenset(self.skipped), frozenset(self.fixed), frozenset(visible), ui.manual_refresh.get())
        if self.shop_context != context:
            weights = shop_weights(self.data, self.hero_key, stage, gold, inventory=self.inventory,
                                   seen=self.seen, skipped=self.skipped, fixed=self.fixed, manual=ui.manual_refresh.get())
            self.chances = estimate_marginals(weights, slots=self.data["shopRules"]["slots"],
                                              fixed=sorted(self.fixed), trials=10000)
            self.limited = limited_offers(self.data, stage, gold)
            self.plans = {}
            self.shop_context = context
        chances, limited = self.chances, self.limited
        labels = {"equipment": "装备", "souvenir": "纪念品", "shard": "魔晶", "augment_tool": "强化工具"}
        ui.limited_note.set("   /   ".join(f"{labels.get(key, key)} {prob:.0%}" for key, prob in limited.class_probabilities.items()))
        ui.stage_summary.set(f"商店关卡 {self.stage_names[stage]}  ·  当前金币 {gold}")
        items = self.data["items"]
        pools = {
            "常规装备": [*hero["normal"], *(key for key in chances if key not in hero["antique"])],
            "古董": hero["antique"], "限时特惠": self.data["limited"],
        }
        for title, (tree, _) in ui.equipment.items():
            rows = []
            for key in dict.fromkeys(pools[title]):
                if key not in items:
                    continue
                item = items[key]
                watched = key in self.items_watched
                plan = self._plan(key, visible)
                if title == "限时特惠":
                    values = (limited.discounted_prices.get(key, "—"),
                              percent(limited.equipment_probabilities.get(key, 0)),
                              percent(limited.equipment_slot_probabilities.get(key, 0)))
                else:
                    values = (item["cost"], plan.total_cost if plan.total_cost is not None else "待报价",
                              percent(chances.get(key, 0)))
                rows.append((key, (item["name"], *values, "★" if watched else ""),
                             ui.icon(item["icon"]), ("watched",) if watched else ()))
            replace_rows(tree, rows)
            self.show_item_detail(title, selected(tree))

    def _plan(self, key, visible=None):
        if key not in self.plans:
            self.plans[key] = purchase_plan(self.data, key, self.inventory,
                                            available=visible if visible is not None else set(self.matches.values()) | self.fixed)
        return self.plans[key]

    def _item_name(self, key):
        row = self.data["items"].get(key) or self.data["relics"].get(key)
        return row["name"] if row else key

    def _names(self, quantities):
        return "、".join(f"{self._item_name(key)} ×{count}" for key, count in quantities.items()) or "—"

    def show_item_detail(self, title, key):
        widget = self.ui.equipment[title][1]
        if not key:
            self.ui.write_details(widget, "选择一件装备查看合成路线及共享库存扣减。")
            return
        plan = self._plan(key)
        fee = f"{plan.total_cost} 金" if plan.total_cost is not None else "需等商店报价"
        self.ui.write_details(widget, "\n".join((
            f"{self._item_name(key)}　·　剩余费用 {fee}",
            f"缺件　{self._names(plan.purchases)}",
            f"需报价　{self._names(plan.required_offers)}",
            f"需购买卷轴　{self._names(plan.scrolls)}",
            f"已分配库存　{self._names(plan.used_inventory)}",
            "合成路线　" + (" → ".join(self._item_name(item) for item, _ in plan.steps) or "—"),
        )))

    def _render_relics(self, hero):
        query = self.ui.relic_search.get().strip().casefold()
        main, flex = set(hero["relic"]), set(hero["flex"])
        rows = []
        relics = self.data["relics"]
        for key in dict.fromkeys((*hero["relic"], *hero["flex"], *relics)):
            if key not in relics:
                continue
            relic = relics[key]
            if query and query not in f'{key} {relic["name"]} {relic.get("english", "")}'.casefold():
                continue
            owned = key in self.relics
            source = "主池" if key in main else "补充池" if key in flex else "—"
            rows.append((key, (relic["name"], source, "✓" if owned else ""), self.ui.icon(relic["icon"]),
                         ("owned",) if owned else ()))
        self.ui.relic_count.set(f"已拥有 {len(self.relics)} 件")
        replace_rows(self.ui.relics, rows)
        self.show_relic_detail(selected(self.ui.relics))

    def show_relic_detail(self, key):
        relic = self.data["relics"].get(key)
        value = f'{relic["name"]}\n{relic.get("description", "")}' if relic else "双击纪念品可切换拥有状态。"
        self.ui.write_details(self.ui.relic_detail, value)

    def _render_history(self):
        rows = []
        for index, (when, stage, slot, key, score) in reversed(list(enumerate(self.history))):
            flags = "固定" if key in self.fixed else "跳过" if key in self.skipped else ""
            item = self.data["items"].get(key) or self.data["relics"].get(key) or {}
            rows.append((str(index), (self._item_name(key), when, stage, slot, percent(score), flags),
                         self.ui.icon(item.get("icon")), ()))
        replace_rows(self.ui.history, rows)

    @staticmethod
    def _toggle(values, key):
        if key:
            values.symmetric_difference_update({key})

    def toggle_item(self, key):
        self._toggle(self.items_watched, key)
        self._persist()
        self.schedule_refresh()

    def toggle_affix(self, key):
        self._toggle(self.affixes_watched, key)
        self._persist()
        self.schedule_refresh()

    def toggle_relic(self, key):
        self._toggle(self.relics, key)
        self.schedule_refresh()

    def mark_history(self, row, fixed):
        if row:
            key = self.history[int(row)][3]
            if key in self.data["items"]:
                target, other = (self.fixed, self.skipped) if fixed else (self.skipped, self.fixed)
                if fixed and key not in target and len(target) >= self.data["shopRules"]["slots"]:
                    self.ui.footer.set("固定物品已占满常规商店槽。")
                    return
                self._toggle(target, key)
                if key in target:
                    other.discard(key)
                self.schedule_refresh()

    def _load_matcher(self):
        templates = []
        rows = {**self.data["items"], **self.data["relics"]}
        for key, row in rows.items():
            if row.get("icon"):
                try:
                    templates.append(IconTemplate.load(key, ROOT / row["icon"]))
                except (OSError, ValueError):
                    continue
        if path := self.data["meta"].get("recipeIcon"):
            try:
                templates.append(IconTemplate.load("recipe_scroll", ROOT / path))
            except (OSError, ValueError):
                pass
        return ShopHighlighter(templates)

    def _scan(self, image, rectangles):
        icon_regions = {key: rect for key, rect in rectangles.items()
                        if key.startswith(("product_", "small_"))}
        matches = {}
        if icon_regions:
            if self.matcher is None:
                self.matcher = self._load_matcher()
            matches = self.matcher.find_matches(image, icon_regions)
        round_regions = rectangles.get("round_foreground"), rectangles.get("round_background")
        rounds, ocr_error = (None, None), ""
        if any(round_regions):
            try:
                rounds = self.ocr.read_candidates(image, *round_regions)
            except (RuntimeError, OSError) as exc:
                ocr_error = str(exc)
        return matches, rounds, ocr_error

    def _start_scan(self, area, manual=False):
        if self.scan_task is not None or self.calibrating:
            return
        self.last_scan = time.monotonic()
        self.overlay.hide()
        self.hud.hide()
        self.root.update_idletasks()
        try:
            image = capture_client(area)
        except (RuntimeError, OSError) as exc:
            if manual:
                self.ui.footer.set(f"读屏未完成　{exc}")
            return
        self.scan_task = self.work.submit(self._scan, image, dict(self.rectangles))
        self.pending_area = area
        self.pending_manual = manual

    def read_screen(self):
        if not self.rectangles:
            self.ui.footer.set("请先打开设置并校准商店图标或关卡文字区域。")
        elif area := get_dota_client_area():
            self._start_scan(area, manual=True)
        else:
            self.ui.footer.set("切到 Dota 2 并打开商店，再按 Ctrl+Alt+F8。")

    def _finish_scan(self, task):
        try:
            matches, rounds, ocr_error = task.result()
        except (RuntimeError, OSError, ValueError) as exc:
            self.ui.footer.set(f"读屏未完成　{exc}")
            return
        if self.pending_area != get_dota_client_area() or self.calibrating:
            return
        foreground, background = rounds
        stage = foreground or background
        if stage in self.stage_names and stage >= self.current_stage and stage != self.current_stage:
            self.ui.current.set(self.stage_names[stage])
            self.stage_changed()
        self.scan_area = self.pending_area
        visible = {slot: match.name for slot, match in matches.items()}
        signature = tuple(sorted(visible.items()))
        if signature != self.last_signature:
            self.seen.update(key for slot, key in self.last_signature if slot.startswith("product_"))
            self.last_signature = signature
            self.matches = visible
            time_label = datetime.now().strftime("%H:%M:%S")
            label = self.stage_names.get(self.current_stage, "待识别")
            for slot, match in sorted(matches.items()):
                slot_label = f"成品 {slot[8:]}" if slot.startswith("product_") else f"小图标 {slot[6:]}"
                self.history.append((time_label, label, slot_label, match.name, match.score))
            self.schedule_refresh()
        self._highlight()
        if self.pending_manual or ocr_error:
            stage_label = self.stage_names.get(stage, "待识别")
            note = f"读屏识别 {len(matches)} 个图标  ·  关卡 {stage_label}"
            self.ui.footer.set(f"{note}  ·  OCR {ocr_error}" if ocr_error else note)

    def _highlight(self):
        if (self.hidden or self.calibrating or self.scan_area is None or self.scan_task is not None
                or not self.highlight_enabled.get() or not self.matches
                or self.scan_area != get_dota_client_area()):
            self.overlay.hide()
            return
        missing = set()
        for key in self.items_watched.intersection(self.data["items"]):
            plan = self._plan(key)
            missing.update(plan.purchases)
            missing.update(plan.required_offers)
            missing.update(plan.missing)
            if plan.scrolls:
                missing.add("recipe_scroll")
        gold, cyan = [], []
        for slot, key in self.matches.items():
            rect = self.rectangles.get(slot)
            if rect is None:
                continue
            if key in self.items_watched:
                gold.append(rect)
            elif key in missing:
                cyan.append(rect)
        if gold or cyan:
            self.overlay.show(self.scan_area, gold_boxes=gold, cyan_boxes=cyan)
        else:
            self.overlay.hide()

    def _show_hud(self, area):
        hit = self.forecast.watched_hit_probability(self.affixes_watched) if self.forecast else 0
        stage = self.stage_names.get(self.preferred_next(), "已结束")
        lines = [f"关注强化 {percent(hit)}"]
        for key in sorted(self.items_watched.intersection(self.data["items"])):
            plan = self._plan(key)
            missing = {**plan.purchases, **plan.required_offers, **plan.missing, **plan.scrolls}
            summary = self._names(missing) if missing else "可合成 / 已持有"
            lines.append(f"{self._item_name(key)}  {percent(self.chances.get(key, 0))}｜{summary}")
        self.hud.show(area, f"下一轮 {stage}", "\n".join(lines))

    def toggle_visibility(self):
        self.hidden = not self.hidden
        self._apply_visibility()

    def toggle_hud(self):
        if self.hotkeys is None:
            self.ui.footer.set("极简 HUD 需要全局快捷键 F9 切回面板。")
            return
        self.hud_mode = not self.hud_mode
        self.hidden = False
        self._apply_visibility()

    def _apply_visibility(self):
        if self.hidden or self.hud_mode:
            self.root.withdraw()
            if self.settings_window and self.settings_window.winfo_exists():
                self.settings_window.destroy()
        else:
            self.hud.hide()
            self.root.deiconify()
            self.root.lift()
        if self.hidden:
            self.hud.hide()
            self.overlay.hide()

    def load_demo(self):
        self.demo = True
        if self.gsi is not None:
            self.gsi.stop()
            self.gsi = None
        ui = self.ui
        hero_label = next((label for label, key in ui.hero_labels.items() if key == "lina"), ui.hero.get())
        ui.hero.set(hero_label)
        ui.current.set(self.stage_names[5])
        ui.next_stage.set("自动")
        ui.gold.set("3400")
        ui.luck.set("25")
        ui.rolls.set("3")
        ui.pity.set("2")
        ui.ascension.set("1")
        ui.shard.set(True)
        ui.scepter.set(False)
        self.inventory = Counter(("item_blink", "item_point_booster", "item_quarterstaff"))
        hero = self.data["heroes"][self.hero_key]
        self.relics = set(hero["relic"][:1])
        self._reset_shop()
        self.history = [(datetime.now().strftime("%H:%M:%S"), self.stage_names[5], "演示", key, 1.0)
                        for key in hero["normal"][:3]]
        ui.connection.set("离线演示")
        self.schedule_refresh()

    def resume_gsi(self):
        if self.demo:
            self.demo = False
            self.gsi_last = self.gsi_hero = self.gsi_has_shard = self.gsi_has_scepter = None
            self.inventory.clear()
            self.relics.clear()
            self.gsi_relics.clear()
            self.history.clear()
            self._reset_shop()
            self.ui.connection.set("等待 GSI")
            self.ui.shard.set(False)
            self.ui.scepter.set(False)
            self.ui.gold.set("0")
            self._start_gsi()
            self.schedule_refresh()

    def open_settings(self):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        window = self.settings_window = tk.Toplevel(self.root)
        window.title("迷乱奇境助手设置")
        window.attributes("-topmost", True)
        panel = ttk.Frame(window, padding=15)
        panel.pack(fill="both", expand=True)
        ttk.Button(panel, text="安装 GSI 配置", command=lambda: self._install_gsi(window)).grid(row=0, column=0, sticky="ew", padx=4, pady=4)
        ttk.Button(panel, text="复制 -gamestateintegration", command=self._copy_launch_arg).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(panel, text="商店与关卡截图校准", command=self.begin_calibration).grid(row=1, column=0, sticky="ew", padx=4, pady=4)
        ttk.Label(panel, text="校准开始后切回游戏并打开商店", style="Muted.TLabel").grid(row=1, column=1, sticky="w", padx=4)
        ttk.Checkbutton(panel, text="游戏内高亮框", variable=self.highlight_enabled,
                        command=self._settings_changed).grid(row=2, column=0, sticky="w", padx=4)
        ttk.Checkbutton(panel, text="游戏前台自动读屏", variable=self.auto_scan,
                        command=self._settings_changed).grid(row=2, column=1, sticky="w", padx=4)
        ttk.Button(panel, text="载入离线演示", command=self.load_demo).grid(row=3, column=0, sticky="ew", padx=4, pady=(9, 4))
        ttk.Button(panel, text="恢复 GSI 输入", command=self.resume_gsi).grid(row=3, column=1, sticky="ew", padx=4, pady=(9, 4))
        ttk.Label(panel, textvariable=self.ui.footer, wraplength=460, style="Muted.TLabel").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(5, 0))

    def _settings_changed(self):
        self._persist()
        self._highlight()

    def _install_gsi(self, parent):
        try:
            save_settings(self.settings)
            config = install_gsi_config(self.settings["token"])
        except (OSError, ValueError) as exc:
            messagebox.showerror("安装 GSI 配置", str(exc), parent=parent)
            return
        messagebox.showinfo("GSI 配置已写入", f"{config}\n\n添加启动项后重启 Dota 2。", parent=parent)

    def _copy_launch_arg(self):
        self.root.clipboard_clear()
        self.root.clipboard_append("-gamestateintegration")
        self.ui.footer.set("已复制 Steam 启动选项。")

    def begin_calibration(self):
        if self.calibrating:
            return
        self.calibrating = True
        self.overlay.hide()
        self.hud.hide()
        self.root.withdraw()
        if self.settings_window:
            self.settings_window.withdraw()
        self.root.after(3000, self._capture_calibration)

    def _capture_calibration(self):
        try:
            area = get_dota_client_area()
            if area is None:
                raise RuntimeError("3 秒内切回 Dota 2 后再试一次。")
            image = capture_client(area)
        except (RuntimeError, OSError) as exc:
            self.ui.footer.set(f"无法校准　{exc}")
        else:
            CalibrationDialog(self.root, image, self.rectangles, self._save_calibration)
        finally:
            self.calibrating = False
            self._apply_visibility()
            if self.settings_window and self.settings_window.winfo_exists():
                self.settings_window.deiconify()
                self.settings_window.lower()

    def _save_calibration(self, rectangles):
        self.rectangles = rectangles
        self.matches = {}
        self.scan_area = None
        self.last_signature = ()
        self.ui.footer.set(f"已保存 {len(rectangles)} 个校准区域。")
        self._persist()

    def close(self):
        self._persist()
        if self.hotkeys is not None:
            self.hotkeys.close()
        if self.gsi is not None:
            self.gsi.stop()
        self.overlay.close()
        try:
            self.work.submit(self.ocr.close)
        finally:
            self.work.shutdown(wait=False)
            self.root.destroy()


def main(argv=None):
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
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"无法载入同步数据　{exc}\n请先运行 scripts/sync_data.py。", file=sys.stderr)
        return 1
    enable_per_monitor_dpi()
    root = tk.Tk()
    AssistantApp(root, data, settings, demo=args.demo)
    root.mainloop()
    return 0
