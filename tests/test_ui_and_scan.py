"""Regression tests for fast shop-close clearing and top tabbed owned souvenirs."""

from __future__ import annotations

from concurrent.futures import Future
import json
import os
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QApplication

from midway_assistant.app import AssistantApp, ScanRequest, ScreenReading
from midway_assistant.screen import ClientArea, NormalizedRect
from midway_assistant.shop_highlight import DetectedShopIcon

ROOT = Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "data" / "midway_data.json").read_text(encoding="utf-8"))


def _qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QApplication.instance() or QApplication([])


def test_shop_close_immediately_clears_affix_matches_and_hides_overlay():
    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        area = ClientArea(100, 0, 0, 1920, 1080)
        rect = NormalizedRect(0.6, 0.2, 0.05, 0.05)
        ctrl.scan_area = area
        ctrl.matches = (DetectedShopIcon("product_4", "item_yasha", rect, 0.95, "product"),)
        ctrl.affix_matches = (("affix_1", rect),)
        hidden_calls = []
        ctrl.overlay.hide = lambda: hidden_calls.append(True)

        future = Future()
        future.set_result(ScreenReading(Image.new("RGB", (64, 64)), (), (), None))
        request = ScanRequest(
            area, ctrl.scan_generation, False, {}, None, (), frozenset(), frozenset(),
            frozenset(), (), 0, False,
        )
        ctrl.ocr_task = future  # Prevent spawning background WinRT OCR in unit test.
        ctrl._finish_scan(future, request, area)

        assert ctrl.matches == ()
        assert ctrl.affix_matches == ()
        assert hidden_calls
    finally:
        ctrl.close()


def test_relics_view_places_owned_souvenirs_on_top_with_clickable_tabs():
    app = _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        ctrl.hero_key = "void_spirit"
        relic_keys = DATA["heroes"]["void_spirit"]["relic"][:3]
        ctrl._screen_relics = set(relic_keys[:2])
        ctrl.manual_relics = {relic_keys[2]}
        ctrl.refresh()
        ctrl.ui.views.set_page(1)
        app.processEvents()

        relics_view = ctrl.ui.views.pages[1]
        # Owned scroll pane sits above the pool pane in the vertical splitter.
        assert relics_view.split.widget(0) is relics_view.owned_scroll
        tabs = relics_view.owned_tabs.tiles.cards
        assert len(tabs) == 3
        first_selected = relics_view.selected_owned_key
        assert first_selected in set(relic_keys[:2])

        tabs[1].widget().click()
        app.processEvents()
        assert relics_view.selected_owned_key != first_selected
        assert relics_view.selected_owned_key in set(relic_keys)
    finally:
        ctrl.close()


def test_settings_isolation_and_gsi_auth_error_banner(tmp_path):
    _qt_app()
    custom_settings = tmp_path / "isolated_settings.json"
    ctrl = AssistantApp(DATA, {"token": "unit_test_token"}, demo=True, settings_path=custom_settings)
    try:
        ctrl.demo = False
        ctrl.inbox.put(("gsi_auth_error", None))
        ctrl._tick()
        assert ctrl.connection == "GSI 令牌不匹配"
        assert not ctrl.gsi_connected
    finally:
        ctrl.close()
    assert json.loads(custom_settings.read_text(encoding="utf-8"))["token"] == "unit_test_token"


def test_highlight_boxes_only_parts_and_limited_offers_never_top_product():
    from collections import Counter

    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        area = ClientArea(100, 0, 0, 1920, 1080)
        yasha_top = NormalizedRect(0.45, 0.16, 0.05, 0.05)
        blade_part = NormalizedRect(0.41, 0.28, 0.04, 0.04)
        boots_part = NormalizedRect(0.41, 0.42, 0.04, 0.04)
        limited_trident = NormalizedRect(0.76, 0.25, 0.03, 0.03)
        limited_relic = NormalizedRect(0.76, 0.35, 0.03, 0.03)

        ctrl.inventory = Counter()
        ctrl.items_watched = {"item_dc_trident"}
        ctrl.toggle_watch_relic("item_dark_carnival_relic_eldwurms_heart")
        ctrl.scan_area = area
        ctrl.matches = (
            DetectedShopIcon("product_2", "item_yasha", yasha_top, 0.95, "product"),
            DetectedShopIcon("part_2_item_blade_of_alacrity_0", "item_blade_of_alacrity", blade_part, 0.94, "part"),
            DetectedShopIcon("part_2_item_boots_of_elves_0", "item_boots_of_elves", boots_part, 0.94, "part"),
            DetectedShopIcon("limited_item_dc_trident_0", "item_dc_trident", limited_trident, 0.95, "limited"),
            DetectedShopIcon("limited_relic_1", "item_dark_carnival_relic_eldwurms_heart", limited_relic, 0.95, "limited_relic"),
        )

        # Even with item_yasha visible as a top product, _missing_parts still expands its components.
        missing_parts = ctrl._missing_parts("item_dc_trident")
        assert "item_blade_of_alacrity" in missing_parts
        assert "item_boots_of_elves" in missing_parts
        assert "item_yasha" in missing_parts
        assert "recipe_scroll" in missing_parts

        shown = []
        ctrl.overlay.show_for = lambda a, gold, cyan, affix: shown.append((list(gold), list(cyan), list(affix)))
        ctrl._highlight(area)
        assert shown
        gold, cyan, affix = shown[-1]
        assert yasha_top not in gold and yasha_top not in cyan
        assert blade_part in cyan and boots_part in cyan
        assert limited_trident in gold and limited_relic in gold
        assert affix == []

        # Directly watching item_yasha also highlights its parts, never the top product preview.
        ctrl.items_watched = {"item_yasha"}
        shown.clear()
        ctrl._highlight(area)
        gold, cyan, _ = shown[-1]
        assert yasha_top not in gold and yasha_top not in cyan
        assert blade_part in cyan and boots_part in cyan

        # Owning item_yasha removes its sub-parts from Trident's missing parts.
        ctrl.inventory = Counter({"item_yasha": 1})
        parts_after = ctrl._missing_parts("item_dc_trident")
        assert "item_blade_of_alacrity" not in parts_after
        assert "item_boots_of_elves" not in parts_after
    finally:
        ctrl.close()


def test_hotkeys_removed_and_hud_toggle_keeps_main_panel():
    import midway_assistant.screen as screen_module

    _qt_app()
    assert not hasattr(screen_module, "GlobalHotkeys")
    assert not hasattr(screen_module, "HOTKEYS")

    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        assert not hasattr(ctrl, "hotkeys")
        assert ctrl.ui.hud_button.text() == "开启 HUD"
        ctrl.ui.hud_button.click()
        assert ctrl.hud_mode is True
        assert ctrl.ui.hud_button.text() == "关闭 HUD"
        ctrl.ui.hud_button.click()
        assert ctrl.hud_mode is False
        assert ctrl.ui.hud_button.text() == "开启 HUD"
    finally:
        ctrl.close()


def test_per_hero_watches_migration_isolation_and_hero_settings_page(tmp_path):
    app = _qt_app()
    settings_file = tmp_path / "hero_settings.json"
    legacy = {
        "token": "test",
        "watchedRelics": ["item_dark_carnival_relic_eldwurms_heart"],
        "watchedAffixes": [
            "item_dark_carnival_affix_hoodwink_acorn_shot_bounce_count",
            "item_dark_carnival_affix_relic_eldwurms_heart_duration",
        ],
    }
    ctrl = AssistantApp(DATA, legacy, demo=True, settings_path=settings_file)
    try:
        # Legacy migration routes hero-specific affix to hoodwink, shared relic/affix to initial hero (lina in demo).
        assert "item_dark_carnival_affix_hoodwink_acorn_shot_bounce_count" in ctrl.watched_affixes_for("hoodwink")
        assert "item_dark_carnival_relic_eldwurms_heart" in ctrl.watched_relics_for("lina")
        assert "item_dark_carnival_affix_relic_eldwurms_heart_duration" in ctrl.watched_affixes_for("lina")

        # Configure void_spirit independently without switching active hero.
        vs_relic = next(
            r for r in DATA["heroes"]["void_spirit"]["relic"]
            if r != "item_dark_carnival_relic_eldwurms_heart"
        )
        vs_affix = next(row["id"] for row in DATA["affixes"] if row.get("hero") == "void_spirit")
        ctrl.toggle_watch_relic(vs_relic, hero_key="void_spirit")
        ctrl.toggle_affix(vs_affix, hero_key="void_spirit")

        assert vs_relic not in ctrl.relics_watched
        assert vs_affix not in ctrl.affixes_watched

        # Switching hero activates that hero's watches.
        ctrl.set_hero("void_spirit")
        assert ctrl.relics_watched == {vs_relic}
        assert ctrl.affixes_watched == {vs_affix}

        # Open Hero Settings page (index 3), select hoodwink without changing active hero, and edit via UI.
        ctrl.ui.views.set_page(3)
        app.processEvents()
        page = ctrl.ui.views.pages[3]
        assert page.selected_key == "void_spirit"
        page._select_hero("hoodwink")
        app.processEvents()
        assert page.selected_key == "hoodwink"
        assert ctrl.hero_key == "void_spirit"
        # Click first relic card in hoodwink's main pool via UI and verify it updates hoodwink only.
        first_relic_card = page.relic_sections[0].grid.tiles.cards[0].widget()
        first_relic_card.click()
        app.processEvents()
        assert len(ctrl.watched_relics_for("hoodwink")) == 1
        assert ctrl.watched_relics_for("void_spirit") == {vs_relic}
        # Switch to affixes sub-tab and verify it renders without errors.
        page.tabs.setCurrentIndex(1)
        app.processEvents()
        assert page.affix_sections[0].grid.tiles.cards
        # Locate current hero jumps back to void_spirit.
        page._locate_current()
        app.processEvents()
        assert page.selected_key == "void_spirit"

        # Clear only lina; void_spirit and hoodwink remain intact.
        ctrl.clear_hero_watches("lina")
        assert not ctrl.watched_relics_for("lina")
        assert not ctrl.watched_affixes_for("lina")
        assert ctrl.watched_relics_for("void_spirit") == {vs_relic}
        assert "item_dark_carnival_affix_hoodwink_acorn_shot_bounce_count" in ctrl.watched_affixes_for("hoodwink")
    finally:
        ctrl.close()

    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert "watchedRelics" not in saved
    assert "watchedAffixes" not in saved
    assert saved["heroSettings"]["void_spirit"]["watchedRelics"] == [vs_relic]
    assert saved["heroSettings"]["void_spirit"]["watchedAffixes"] == [vs_affix]
    assert "lina" not in saved["heroSettings"]
