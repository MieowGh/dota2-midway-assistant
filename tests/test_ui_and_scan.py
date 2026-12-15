"""Regression tests for shop scans and the equipment and augment pages."""

from __future__ import annotations

from concurrent.futures import Future
import json
import os
from pathlib import Path

from PIL import Image
import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from midway_assistant.app import AssistantApp, ScanRequest, ScreenReading
from midway_assistant.screen import ClientArea, NormalizedRect
from midway_assistant.shop_highlight import DetectedShopIcon
from midway_assistant.shop_model import ShopPurchaseRecommendation

ROOT = Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "data" / "midway_data.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def isolate_default_settings(monkeypatch, tmp_path):
    monkeypatch.setattr("midway_assistant.app.SETTINGS", tmp_path / "test_settings.json")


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


def test_augment_sources_share_affix_list_and_support_manual_corrections():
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

        assert ctrl.ui.views.stack.count() == 3
        aug = ctrl.ui.views.pages[1]
        assert aug.owned_tabs.count() == 3
        assert aug.selected_owned_key in ctrl._screen_relics
        aug.owned_tabs.itemAt(2).widget().click()
        assert aug.selected_owned_key == relic_keys[2]
        records = [rec for rec in DATA["affixes"] if rec["pool"] == "souvenir" and relic_keys[2] in rec["targetKeys"]]
        assert records and aug.affix_scroll.body.count() == 1 + len(records)
        first = aug.affix_scroll.body.itemAt(1).widget()
        assert records[0]["name"] in first.toolTip()
        first.findChild(QPushButton, "dcStar").click()
        assert records[0]["id"] in ctrl.affixes_watched
        ctrl.refresh()
        aug.search.setText("no-such-relic")
        aug.skill_tabs.itemAt(1).widget().click()
        assert aug.selected_owned_key is None and aug.selected_slot == 1
        assert not aug.search.text()
        ctrl.refresh()
        assert aug.selected_owned_key is None

        aug.owned_tabs.itemAt(0).widget().click()
        removed = aug.selected_owned_key
        header = aug.affix_scroll.body.itemAt(0).widget()
        header.findChild(QPushButton).click()
        ctrl.refresh()
        assert removed not in ctrl.relics and aug.selected_owned_key != removed
        aug.add_owned.click()
        aug.picker.search.setText(removed)
        aug.picker.results.grid.tiles.cards[0].widget().click()
        ctrl.refresh()
        assert removed in ctrl.relics and aug.selected_owned_key == removed
        assert not ctrl.relics_watched

        ctrl._screen_relics.clear()
        ctrl.manual_relics.clear()
        ctrl.refresh()
        assert aug.owned_tabs.count() == 0 and aug.selected_owned_key is None
        assert not aug.owned_empty.isHidden()

        ctrl.ui.show()
        ctrl._screen_relics = set(DATA["heroes"]["void_spirit"]["relic"][:6])
        ctrl.refresh()
        app.processEvents()
        assert aug.selected_owned_key in ctrl.auto_relics
        assert aug.owned_tabs.count() > 4
        for i in range(aug.owned_tabs.count()):
            icon = aug.owned_tabs.itemAt(i).widget()
            assert icon.height() >= 43 and icon.parentWidget().rect().contains(icon.geometry())
        aug.skill_tabs.itemAt(1).widget().click()
        ctrl._screen_relics.clear()
        ctrl.refresh()
        ctrl._screen_relics.add(relic_keys[1])
        ctrl.refresh()
        assert aug.selected_owned_key is None and aug.selected_slot == 1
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
        ctrl.overlay.show_for = lambda a, g, c, af, *, styled_boxes: shown.append((g, c, af, styled_boxes))
        ctrl._highlight(area)
        assert shown
        gold, cyan, affix, styled = shown[-1]
        assert (blade_part, "missing", "#1 缺件") in styled
        assert (boots_part, "missing", "#1 缺件") in styled
        assert (limited_trident, "limited_watched", "#1 ★特惠") in styled
        assert all(rect != yasha_top for rect, _, _ in styled)
        assert gold == [limited_relic] and not cyan
        assert affix == []

        # Directly watching item_yasha also highlights its parts, never the top product preview.
        ctrl.items_watched = {"item_yasha"}
        shown.clear()
        ctrl._highlight(area)
        _, _, _, styled = shown[-1]
        assert all(rect != yasha_top for rect, _, _ in styled)
        assert (blade_part, "missing", "#1 缺件") in styled
        assert (boots_part, "missing", "#1 缺件") in styled

        # With only a watched souvenir, callers can still accept four positionals.
        ctrl.clear_preorder_items()
        ctrl.overlay.show_for = lambda a, g, c, af: shown.append((g, c, af))
        ctrl._highlight(area)
        assert shown[-1] == ([limited_relic], (), [])

        # Owning item_yasha removes its sub-parts from Trident's missing parts.
        ctrl.inventory = Counter({"item_yasha": 1})
        parts_after = ctrl._missing_parts("item_dc_trident")
        assert "item_blade_of_alacrity" not in parts_after
        assert "item_boots_of_elves" not in parts_after
    finally:
        ctrl.close()


def test_hotkeys_removed_and_hud_toggle_keeps_main_panel(monkeypatch):
    import midway_assistant.app as app_module
    import midway_assistant.screen as screen_module

    _qt_app()
    monkeypatch.setattr(app_module, "get_dota_client_area", lambda: None)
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


def test_per_hero_watches_migration_isolation_and_hero_settings_dialog(tmp_path):
    from midway_assistant.app import COMMON_HERO_KEY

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

        # Common watches apply across all heroes.
        common_relic = next(
            r for r in DATA["relics"]
            if r not in ("item_dark_carnival_relic_eldwurms_heart", vs_relic)
        )
        ctrl.toggle_watch_relic(common_relic, hero_key=COMMON_HERO_KEY)
        assert common_relic in ctrl.relics_watched

        # Switching hero activates that hero's watches unioned with common watches.
        ctrl.set_hero("void_spirit")
        assert ctrl.relics_watched == {vs_relic, common_relic}
        assert ctrl.affixes_watched == {vs_affix}

        # Open Hero Settings dialog, verify common entry pinned at top & card heights not squished.
        ctrl.ui._open_hero_settings()
        app.processEvents()
        page = ctrl.ui._hero_settings_dialog.page
        assert page.selected_key == "void_spirit"
        assert next(iter(page.hero_cards)) == COMMON_HERO_KEY
        assert page.hero_cards[COMMON_HERO_KEY].height() >= 56
        assert page.hero_cards[COMMON_HERO_KEY].minimumHeight() >= 56
        assert page.hero_cards["void_spirit"].height() >= 56
        assert page.hero_cards["void_spirit"].minimumHeight() >= 56

        page._select_hero("hoodwink")
        app.processEvents()
        assert page.selected_key == "hoodwink"
        assert ctrl.hero_key == "void_spirit"
        # Click first non-common relic card in hoodwink's main pool via UI.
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

        # Clear only lina; void_spirit, hoodwink, and common remain intact.
        ctrl.clear_hero_watches("lina")
        assert not ctrl.watched_relics_for("lina")
        assert not ctrl.watched_affixes_for("lina")
        assert ctrl.watched_relics_for("void_spirit") == {vs_relic}
        assert common_relic in ctrl.common_watched_relics()
        assert "item_dark_carnival_affix_hoodwink_acorn_shot_bounce_count" in ctrl.watched_affixes_for("hoodwink")
    finally:
        ctrl.close()

    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert "watchedRelics" not in saved
    assert "watchedAffixes" not in saved
    assert saved["commonWatches"]["watchedRelics"] == [common_relic]
    assert saved["heroSettings"]["void_spirit"]["watchedRelics"] == [vs_relic]
    assert saved["heroSettings"]["void_spirit"]["watchedAffixes"] == [vs_affix]
    assert "lina" not in saved["heroSettings"]


def test_innate_skill_has_dedicated_tab_and_no_vertical_squish():
    app = _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        ctrl.set_hero("void_spirit")
        ctrl.ui.resize(940, 680)
        ctrl.ui.show()
        ctrl.ui.views.set_page(1)
        app.processEvents()
        aug = ctrl.ui.views.pages[1]
        assert not hasattr(aug, "extra")
        assert not aug.params_panel.isVisible()
        aug.params_toggle.click()
        app.processEvents()
        assert aug.params_panel.isVisible()
        aug.params_toggle.click()
        app.processEvents()
        assert not aug.params_panel.isVisible()
        tabs = [aug.skill_tabs.itemAt(i).widget() for i in range(aug.skill_tabs.count())]
        assert len(tabs) == 5
        assert all(tab.height() >= 56 and tab.minimumHeight() >= 56 for tab in tabs)
        assert "内在优势" in tabs[-1].accessibleName()
        tabs[-1].click()
        app.processEvents()
        assert aug.selected_slot == 4
    finally:
        ctrl.close()


def test_six_tier_part_highlight_and_two_frame_souvenir_debounce():
    from collections import Counter
    from midway_assistant.round_ocr import OcrLine

    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        area = ClientArea(100, 0, 0, 1920, 1080)
        ctrl.inventory = Counter()
        ctrl.items_watched = {"item_dc_trident"}
        ctrl.scan_area = area

        def make_part(slot, item, x, eld=False, pos=False):
            rect = NormalizedRect(x, 0.25, 0.04, 0.04)
            card = NormalizedRect(x - 0.005, 0.24, 0.14, 0.22)
            return DetectedShopIcon(slot, item, rect, 0.95, "part", card_rect=card, has_eldritch=eld, has_positive_affix=pos)

        p1 = make_part("part_1_a_0", "item_blade_of_alacrity", 0.10, eld=True, pos=False)
        p2 = make_part("part_2_b_0", "item_boots_of_elves", 0.25, eld=True, pos=True)
        p3 = make_part("part_3_c_0", "item_ogre_axe", 0.40, eld=True, pos=True)
        p4 = make_part("part_4_d_0", "item_belt_of_strength", 0.55, eld=False, pos=True)
        p5 = make_part("part_5_e_0", "item_staff_of_wizardry", 0.70, eld=False, pos=False)
        p6 = make_part("part_6_f_0", "item_robe", 0.84, eld=False, pos=True)

        ctrl.matches = (p1, p2, p3, p4, p5, p6)
        ctrl._part_ocr = {
            p3.slot: (True, True, True),
            p6.slot: (False, True, True),
        }
        captured = []
        ctrl.overlay.show_for = lambda a, g=(), c=(), af=(), *, styled_boxes=(): captured.append(list(styled_boxes))
        ctrl._highlight(area)
        assert captured
        styles = {rect: style for rect, style, _ in captured[-1]}
        assert styles[p1.rect] == "eldritch_only"
        assert styles[p2.rect] == "eldritch_with_affix"
        assert styles[p3.rect] == "eldritch_with_watched"
        assert styles[p4.rect] == "unwanted_affix"
        assert styles[p5.rect] == "pure"
        assert styles[p6.rect] == "watched_clean"
        assert (p5.rect, "pure", "#1 纯净") in captured[-1]
        assert (p6.rect, "watched_clean", "#1 ★优") in captured[-1]

        # Discount tag (-20%折扣) and cooldown reduction (-8%) must NOT trigger eldritch curse in _read_stage.
        ctrl.ocr.read_default_header = lambda img: (None, "unknown")
        ctrl.ocr.recognize_lines = lambda img, region=None: [
            OcrLine("-20%折扣", NormalizedRect(0.56, 0.30, 0.05, 0.02)),
            OcrLine("共鸣脉冲", NormalizedRect(0.56, 0.33, 0.05, 0.02)),
            OcrLine("冷却缩减: -8%", NormalizedRect(0.56, 0.36, 0.06, 0.02)),
            OcrLine("普通", NormalizedRect(0.56, 0.39, 0.04, 0.02)),
        ]
        req = ScanRequest(
            area, ctrl.scan_generation, False, {}, None, (), frozenset(),
            frozenset({"item_belt_of_strength"}), frozenset(), (), 0, False,
        )
        _, _, _, part_ocr, _, _ = ctrl._read_stage(Image.new("RGB", (64, 64)), req, (p4,), 1)
        assert part_ocr[p4.slot] == (False, True, False)

        # Two-frame souvenir confirmation: first auto scan should not confirm, second consecutive scan confirms.
        relic_key = DATA["heroes"]["lina"]["relic"][0]
        souv = DetectedShopIcon("souvenir_1", relic_key, NormalizedRect(0.8, 0.93, 0.02, 0.04), 0.93, "souvenir")
        ctrl._screen_relics.clear()
        ctrl._previous_souvenirs.clear()
        ctrl.ocr_task = Future()
        ctrl.ocr_task.set_result((None, "unknown", (), {}, (), 0))
        req_s = ScanRequest(area, ctrl.scan_generation, False, {}, None, (), frozenset(), frozenset(), frozenset(), (), 0, True)
        f1 = Future()
        f1.set_result(ScreenReading(Image.new("RGB", (64, 64)), (), (souv,), None))
        ctrl._finish_scan(f1, req_s, area)
        assert relic_key not in ctrl._screen_relics

        f2 = Future()
        f2.set_result(ScreenReading(Image.new("RGB", (64, 64)), (), (souv,), None, souvenirs_scanned=True))
        ctrl._finish_scan(f2, req_s, area)
        assert relic_key in ctrl._screen_relics

        # Auto-pruning removes phantom souvenirs absent across 3 consecutive unobstructed scans.
        phantom_key = DATA["heroes"]["lina"]["relic"][1]
        ctrl._screen_relics.add(phantom_key)
        for _ in range(3):
            f_prune = Future()
            f_prune.set_result(ScreenReading(Image.new("RGB", (64, 64)), (), (souv,), None, souvenirs_scanned=True))
            ctrl._finish_scan(f_prune, req_s, area)
        assert phantom_key not in ctrl._screen_relics
        assert relic_key in ctrl._screen_relics
    finally:
        ctrl.close()


def test_watched_items_are_match_scoped_and_never_persisted(tmp_path):
    from midway_assistant.gsi import GSIState

    _qt_app()
    settings_file = tmp_path / "match_only_items.json"
    ctrl = AssistantApp(
        DATA,
        {"token": "test", "watchedItems": ["item_dc_trident"]},
        demo=True,
        settings_path=settings_file,
    )
    try:
        # Stale watchedItems in settings.json are ignored on startup.
        assert ctrl.items_watched == set()

        ctrl.demo = False
        ctrl._on_gsi(GSIState(hero_id="arc_warden", gold=500, items_available=True))
        ctrl.toggle_item("item_dc_trident")
        assert ctrl.items_watched == {"item_dc_trident"}

        # Switching to another hero clears watched items.
        ctrl.set_hero("void_spirit")
        assert ctrl.items_watched == set()

        # Returning to lobby (empty GSI state) resets match and clears watched items even for same hero next game.
        ctrl._on_gsi(GSIState(hero_id="void_spirit", gold=800, items_available=True))
        ctrl.toggle_item("item_yasha")
        assert ctrl.items_watched == {"item_yasha"}
        ctrl._on_gsi(GSIState())
        assert ctrl.items_watched == set()
        assert ctrl.gsi_hero is None
    finally:
        ctrl.close()

    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert "watchedItems" not in saved


def test_preorder_limit_move_and_clear():
    from PySide6.QtCore import Qt

    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        assert ctrl.topmost is False
        assert not (ctrl.ui.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        keys = list(DATA["items"])[:7]
        ctrl.items_watched = [keys[0], *keys]
        assert ctrl.preorder_items == keys[:6]
        assert ctrl.preorder_rank(keys[0]) == 1
        assert ctrl.preorder_rank(keys[6]) is None
        status = []
        ctrl.ui.set_status = status.append
        ctrl.toggle_item(keys[6])
        assert status == ["最多按顺序预购 6 件装备，请先移出一件。"]
        assert ctrl.preorder_items == keys[:6]

        ctrl.move_preorder_item(keys[0], 1)
        ctrl.move_preorder_item(keys[1], -1)
        assert ctrl.preorder_items == [keys[1], keys[0], *keys[2:6]]
        ctrl.toggle_item(keys[0])
        ctrl.toggle_item(keys[6])
        assert ctrl.preorder_items == [keys[1], *keys[2:7]]
        ctrl.clear_preorder_items()
        assert ctrl.items_watched == set()
        assert ctrl.preorder_entries == ctrl.purchase_recommendations == ()
    finally:
        ctrl.close()


def test_mage_slayer_pool_click_scan_and_ordered_hud():
    from collections import Counter

    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        mage_slayer = "item_mage_slayer"
        assert mage_slayer not in DATA["heroes"][ctrl.hero_key]["normal"]
        assert ctrl.chances.get(mage_slayer, 0) == 0
        ctrl.ui.views.set_page(0)
        equipment = ctrl.ui.views.pages[0]
        equipment.search.setText("法师克星")
        tiles = equipment.regular.grid.tiles.cards
        assert len(tiles) == 1
        assert "法师克星" in tiles[0].widget().accessibleName()
        tiles[0].widget().click()
        ctrl.inventory = Counter({"item_yasha": 1})
        ctrl.toggle_item("item_yasha")
        ctrl.move_preorder_item("item_yasha", -1)
        ctrl.refresh()
        assert equipment.preorder.heading.text() == "预购队列 · 2/6"
        completed, active = ctrl.preorder_entries
        assert completed.item == "item_yasha" and completed.completed
        assert active.item == mage_slayer and not active.completed
        assert {"item_pers", "item_cloak", "item_blades_of_attack", "item_orb_of_venom"} <= set(active.missing_parts)
        assert not active.plan.scrolls
        assert ctrl.purchase_recommendations[0].rank == 2

        area = ClientArea(100, 0, 0, 1920, 1080)
        rect = NormalizedRect(0.4, 0.2, 0.05, 0.05)
        cloak = DetectedShopIcon("part_1_cloak", "item_cloak", rect, 0.99, "part")
        request = ScanRequest(area, ctrl.scan_generation, False, {}, None, (), frozenset(),
                              frozenset(), frozenset(), (), 0, False)
        future = Future()
        future.set_result(ScreenReading(Image.new("RGB", (64, 64)), (cloak,), (), None))
        ctrl.ocr_task = future
        outlines = []
        ctrl.overlay.show_for = lambda a, g, c, af, *, styled_boxes: outlines.extend(styled_boxes)
        ctrl._finish_scan(future, request, area)
        assert [rec.item for rec in ctrl.purchase_recommendations] == ["item_cloak"]
        assert (rect, "missing", "#2 缺件") in outlines

        hud_lines = []
        ctrl.hud_mode = True
        ctrl.hud.show_for = lambda a, stage, icons, lines, hit, affixes: hud_lines.extend(lines)
        ctrl._update_game_windows(area)
        assert hud_lines[0] == "#1 夜叉  ✓ 已合成"
        assert hud_lines[1].startswith("#2 法师克星  0.0%")

        equipment.preorder_clear.click()
        ctrl.refresh()
        assert equipment.preorder.heading.text() == "预购队列 · 0/6"
        assert not hasattr(equipment, "recommendations")

        # Verify #1/#2/#3 unfinished are equal core tier ("★ 核心") and #4-#6 are low priority ("低优"),
        # missing parts render as compact icon chips, and all 6 cards fit inside the grid at 2-column width.
        from PySide6.QtWidgets import QLabel, QWidget
        sample_items = list(DATA["heroes"][ctrl.hero_key]["normal"])[:6]
        ctrl.inventory = Counter()
        ctrl.items_watched = sample_items
        ctrl.ui.resize(760, 600)
        ctrl.ui.show()
        ctrl.refresh()
        _qt_app().processEvents()
        _qt_app().processEvents()
        card_badges = []
        for card_item in equipment.preorder.grid.tiles.cards:
            card_w = card_item.widget()
            labels = [lbl.text() for lbl in card_w.findChildren(QLabel)]
            card_badges.append("★ 核心" if "★ 核心" in labels else "低优" if "低优" in labels else "")
            chips = [w for w in card_w.findChildren(QWidget) if w.objectName() == "dcMissingPart"]
            assert chips, "expected missing part icon chips on unfinished preorder card"
        assert card_badges == ["★ 核心", "★ 核心", "★ 核心", "低优", "低优", "低优"]
        grid = equipment.preorder.grid
        assert grid.height() == grid.heightForWidth(grid.width())
        assert max(item.widget().geometry().bottom() + 1 for item in grid.tiles.cards) <= grid.height()
    finally:
        ctrl.close()


def test_secondary_part_pollution_overrides_card_affix_style(monkeypatch):
    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        ctrl.items_watched = ["item_yasha", "item_mage_slayer"]
        area = ctrl.scan_area = ClientArea(100, 0, 0, 1920, 1080)
        rect = NormalizedRect(0.4, 0.2, 0.05, 0.05)
        ctrl.matches = (
            DetectedShopIcon("part_1_cloak", "item_cloak", rect, 0.99, "part", card_rect=rect,
                             has_positive_affix=True),
        )
        recommendation = ShopPurchaseRecommendation(
            item="item_cloak", rank=2, action="secondary_part_pollutes", reason="⚠ 稀释 #1",
            primary_odds_delta=-0.02, price=800, affordable=True,
        )
        monkeypatch.setattr("midway_assistant.app.recommend_shop_purchases", lambda *a, **kw: (recommendation,))
        outlines = []
        ctrl.overlay.show_for = lambda a, g, c, af, *, styled_boxes: outlines.extend(styled_boxes)
        ctrl._highlight(area)
        assert outlines == [(rect, "pollute_part", "#2 慎买")]
    finally:
        ctrl.close()


def test_recipe_icon_highlights_as_recipe_ready_and_marks_scroll_buyable():
    from collections import Counter

    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        # Force Boots requires Aether Lens + Force Staff + Boots; owning Energy Booster + Void Stone makes Aether Lens craftable.
        ctrl.inventory = Counter({"item_energy_booster": 1, "item_void_stone": 1})
        ctrl.items_watched = ["item_dc_force_boots"]
        area = ctrl.scan_area = ClientArea(100, 0, 0, 1920, 1080)
        rect = NormalizedRect(0.42, 0.74, 0.03, 0.04)
        ctrl.matches = (
            DetectedShopIcon("recipe_extra_item_aether_lens", "item_aether_lens", rect, 0.95, "recipe"),
        )
        outlines = []
        ctrl.overlay.show_for = lambda a, g, c, af, *, styled_boxes: outlines.extend(styled_boxes)
        ctrl._highlight(area)
        assert outlines == [(rect, "recipe_ready", "#1 图纸")]
        assert "item_recipe_aether_lens" in ctrl.preorder_buyable_recipes
        assert "item_aether_lens" not in ctrl.preorder_buyable_items

        # Searching an out-of-pool antique (e.g. Arcanist's Armor on Ursa) surfaces it in equipment.other for preordering.
        ctrl.set_hero("ursa")
        ctrl.clear_preorder_items()
        ctrl.ui.views.set_page(0)
        equipment = ctrl.ui.views.pages[0]
        ctrl.refresh()
        assert equipment.other.isHidden()
        equipment.search.setText("秘术师铠甲")
        assert not equipment.other.isHidden()
        tiles = equipment.other.grid.tiles.cards
        assert len(tiles) == 1 and "秘术师铠甲" in tiles[0].widget().accessibleName()
        tiles[0].widget().click()
        assert ctrl.preorder_items == ["item_dc_arcanists_armor"]
    finally:
        ctrl.close()


def test_closed_shop_skips_automatic_ocr_and_runs_ocr_only_when_shop_opens():
    _qt_app()
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True)
    try:
        area = ClientArea(100, 0, 0, 1920, 1080)
        submitted = []

        class _DummyPool:
            def submit(self, fn, *args):
                submitted.append((fn, args))
                fut = Future()
                fut.set_result((None, "unknown", (), {}, (), 0))
                return fut

            def shutdown(self, wait=False):
                pass

        ctrl.ocr_work = _DummyPool()
        ctrl.last_ocr_scan = 0.0

        # Auto scan while shop is closed must NOT launch OCR.
        req_auto = ScanRequest(
            area, ctrl.scan_generation, False, {}, None, (), frozenset(), frozenset(),
            frozenset(), (), 0, False,
        )
        f_closed = Future()
        f_closed.set_result(ScreenReading(Image.new("RGB", (64, 64)), (), (), None))
        ctrl._finish_scan(f_closed, req_auto, area)
        assert submitted == []
        assert ctrl.ocr_task is None

        # Once the shop opens (icons present), OCR runs immediately.
        rect = NormalizedRect(0.2, 0.2, 0.04, 0.04)
        f_open = Future()
        f_open.set_result(
            ScreenReading(
                Image.new("RGB", (64, 64)),
                (DetectedShopIcon("product_1", "item_yasha", rect, 0.96, "product"),),
                (),
                4,
            )
        )
        ctrl._finish_scan(f_open, req_auto, area)
        assert len(submitted) == 1
        ctrl.ocr_task = None

        # Manual "读屏" still triggers OCR even when no shop icons are open.
        req_manual = ScanRequest(
            area, ctrl.scan_generation, True, {}, None, (), frozenset(), frozenset(),
            frozenset(), (), 0, False,
        )
        f_manual = Future()
        f_manual.set_result(ScreenReading(Image.new("RGB", (64, 64)), (), (), None))
        ctrl._finish_scan(f_manual, req_manual, area)
        assert len(submitted) == 2
    finally:
        ctrl.close()
