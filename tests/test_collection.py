"""Collection progress stays local and independent of GSI ownership and stars."""
import json
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from midway_assistant.app import AssistantApp
from midway_assistant.collection import hero_targets, read_collection
from midway_assistant.screen import ClientArea, NormalizedRect
from midway_assistant.ui import CollectionDialog
from midway_assistant.shop_highlight import DetectedShopIcon

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "data/midway_data.json").read_text(encoding="utf8"))


def test_checklist_scope_and_persistence(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "settings.json"
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True, settings_path=path)
    try:
        assert not ctrl.collection_missing
        hero = DATA["heroes"]["windrunner"]
        main, flex = hero["relic"][0], hero["flex"][0]
        ctrl.set_hero("windrunner")
        ctrl.manual_relics.clear()
        ctrl.toggle_watch_relic(main)
        dialog = CollectionDialog(ctrl.ui)
        for key in (main, flex):
            dialog.rows[key][0].setCheckState(Qt.Checked)
        dialog.save()
        app.processEvents()
        assert ctrl.collection_targets == {main, flex}
        assert ctrl.relics_watched >= {main, flex}
        assert ctrl.watched_relics_for("windrunner") == {main}
        assert read_collection(tmp_path / "collection.json", DATA["relics"]) == ({main, flex}, True)
        ctrl.manual_relics.add(main)
        assert ctrl.collection_targets == {flex}
        assert ctrl.collection_missing == {main, flex}
        assert main in ctrl.relics_watched
        ctrl.save_collection({flex}, False)
        assert not ctrl.collection_targets and ctrl.relics_watched == {main}
        ctrl.save_collection({flex}, True)
        ctrl.set_hero("axe")
        assert ctrl.collection_targets == hero_targets(DATA, "axe", {flex})
        assert ctrl.collection_missing == {flex}
    finally:
        ctrl.close()


def test_collection_outlines_require_open_shop(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True, settings_path=tmp_path / "settings.json")
    try:
        ctrl.manual_relics.clear()
        key = DATA["heroes"][ctrl.hero_key]["relic"][0]
        ctrl.save_collection({key}, True)
        ctrl.scan_area = area = ClientArea(123, 0, 0, 1920, 1080)
        box = NormalizedRect(.4, .3, .08, .12)
        calls = []
        ctrl.overlay.show_for = lambda *args, **kw: calls.extend(kw["styled_boxes"])
        ctrl.overlay.hide = lambda: calls.append("hidden")
        ctrl.matches = ()
        ctrl.limited_relic_matches = ((key, box),)
        ctrl.affix_matches = (("stale", box),)
        ctrl._highlight(area)
        assert calls == ["hidden"]
        ctrl.matches = (DetectedShopIcon("product_1", "item_yasha", box, .98, "product"),)
        ctrl._highlight(area)
        assert calls[-1] == (box, "collection", "未收集 · " + ctrl.item_name(key))
        assert key not in ctrl.relics
        ctrl.matches = ()
        ctrl._highlight(area)
        assert calls[-1] == "hidden"
    finally:
        ctrl.close()


def test_manual_ocr_cannot_reopen_highlight_after_shop_closes(tmp_path):
    from concurrent.futures import Future
    from midway_assistant.app import ScanRequest

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True, settings_path=tmp_path / "settings.json")
    try:
        area = ctrl.scan_area = ClientArea(123, 0, 0, 1920, 1080)
        ctrl.matches = ()
        request = ScanRequest(area, ctrl.scan_generation, True, {}, None, (), frozenset(),
                              frozenset(), frozenset(), (), 0)
        result = Future()
        hit = (("stale", NormalizedRect(.4, .3, .08, .12)),)
        result.set_result((None, "unknown", hit, {}, hit, ctrl._shop_revision))
        ctrl._finish_ocr(result, request, area)
        assert not ctrl.limited_relic_matches and not ctrl.affix_matches
    finally:
        ctrl.close()


def test_gsi_collection_auto_save_shared_undo_and_live_editor(tmp_path):
    from midway_assistant.gsi import GSIState

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True, settings_path=tmp_path / "settings.json")
    try:
        ctrl.manual_relics.clear()
        hero = DATA["heroes"]["windrunner"]
        one, two = hero["relic"][:2]
        shared = "item_dark_carnival_relic_healing_hammer"
        ctrl.save_collection({one, two, shared}, False)
        ctrl._record_acquired({one})
        assert one in ctrl.collection_missing  # Demo data must not change progress.
        ctrl.demo = False
        ctrl.set_hero("windrunner")
        ctrl.ui.views.set_page(2)
        page = ctrl.ui.views.pages[2]
        assert "还差 3 件" in page.summary.text()
        page.current.setChecked(True)
        assert "当前显示 2 件" in page.summary.text()
        page.query.setText("no such relic")
        assert "当前显示 0 件" in page.summary.text()
        page.query.clear()
        editor = CollectionDialog(ctrl.ui)
        state = GSIState(hero_id="windrunner", items_available=True, relics=(one, two))
        ctrl._on_gsi(state)
        ctrl._on_gsi(state)
        assert ctrl.collection_missing == {shared} and len(ctrl.collection_recent) == 2
        editor.save()
        assert read_collection(ctrl.collection_path, DATA["relics"]) == ({shared}, False)
        ctrl.refresh()
        assert page.recent.count() == 2
        restored = page.recent.currentData()
        page._undo()
        ctrl._on_gsi(state)
        assert ctrl.collection_missing == {restored, shared}
        ctrl._reset_match()
        ctrl._on_gsi(state)
        assert ctrl.collection_missing == {shared}
        ctrl._on_gsi(GSIState(hero_id="lina", items_available=True, relics=(shared,)))
        assert not ctrl.missing_for("dazzle") and not ctrl.missing_for("sniper")
        assert read_collection(ctrl.collection_path, DATA["relics"]) == (set(), False)
    finally:
        ctrl.close()


def test_screen_records_only_stable_owned_relics_and_retries_save(tmp_path, monkeypatch):
    from concurrent.futures import Future
    from PIL import Image
    from midway_assistant.app import ScanRequest, ScreenReading

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True, settings_path=tmp_path / "settings.json")
    try:
        ctrl.demo = False
        ctrl.manual_relics.clear()
        ctrl.set_hero("lina")
        key, other = DATA["heroes"][ctrl.hero_key]["relic"][:2]
        ctrl.save_collection({key, other}, True)
        area = ClientArea(123, 0, 0, 1920, 1080)
        box = NormalizedRect(.75, .93, .02, .04)
        held = DetectedShopIcon("souvenir_1", key, box, .95, "souvenir")
        offer = DetectedShopIcon("limited_1", other, box, .95, "limited_relic")
        ctrl.ocr_task = Future()
        monkeypatch.setattr(ctrl.overlay, "show_for", lambda *args, **kwargs: None)

        def scan(items=(), shop=()):
            request = ScanRequest(area, ctrl.scan_generation, False, {}, None, (), frozenset(),
                                  frozenset(), frozenset(), (), 0)
            future = Future()
            future.set_result(ScreenReading(Image.new("RGB", (64, 64)), shop, items, None, not shop))
            ctrl._finish_scan(future, request, area)

        scan(shop=(offer,))
        scan((held,))
        assert ctrl.collection_missing == {key, other}
        scan()
        scan((held,))
        assert ctrl.collection_missing == {key, other}
        with monkeypatch.context() as patch:
            def fail(*args):
                raise OSError("disk full")
            patch.setattr("midway_assistant.app.save_settings", fail)
            scan((held,))
            assert key in ctrl.collection_missing
        scan((held,))
        assert read_collection(ctrl.collection_path, DATA["relics"]) == ({other}, True)
        assert ctrl.collection_recent == [key]
    finally:
        ctrl.close()

def test_sniper_souvenirs_never_count_for_spirit_breaker(tmp_path):
    from concurrent.futures import Future
    from PIL import Image
    from midway_assistant.app import ScanRequest, ScreenReading
    from midway_assistant.gsi import GSIState

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    ctrl = AssistantApp(DATA, {"token": "test"}, demo=True, settings_path=tmp_path / "settings.json")
    try:
        ctrl.demo = False
        ctrl.manual_relics.clear()
        sniper = {"item_dark_carnival_relic_drum_magazine", "item_dark_carnival_relic_training_scope"}
        main = DATA["heroes"]["spirit_breaker"]["relic"][0]
        flex = DATA["heroes"]["spirit_breaker"]["flex"][0]
        ctrl.save_collection(sniper | {main, flex}, True)
        ctrl._on_gsi(GSIState(hero_id="spirit_breaker", items_available=True, relics=tuple(sniper)))
        assert not ctrl.gsi_relics and not ctrl.collection_recent
        area = ClientArea(123, 0, 0, 1920, 1080)
        box = NormalizedRect(.75, .93, .02, .04)
        items = tuple(DetectedShopIcon("souvenir_1", k, box, .99, "souvenir") for k in sniper | {main, flex})
        for _ in range(2):
            request = ScanRequest(area, ctrl.scan_generation, False, {}, None, (), frozenset(),
                                  frozenset(), frozenset(), (), 0)
            future = Future()
            future.set_result(ScreenReading(Image.new("RGB", (64, 64)), (), items, None, True))
            ctrl._finish_scan(future, request, area)
        assert ctrl.auto_relics == {main, flex}
        assert read_collection(ctrl.collection_path, DATA["relics"]) == (sniper, True)
        ctrl.set_hero("sniper")
        assert not ctrl._previous_souvenirs
        ctrl._record_acquired(sniper)
        assert ctrl.collection_missing == sniper
        ctrl._on_gsi(GSIState(hero_id="sniper", items_available=True, relics=tuple(sniper)))
        assert not ctrl.collection_missing
    finally:
        ctrl.close()
