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
