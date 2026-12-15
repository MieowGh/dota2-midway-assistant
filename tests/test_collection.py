"""Collection progress stays local and independent of GSI ownership and stars."""
import json
import os
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from midway_assistant.app import AssistantApp
from midway_assistant.collection import find_choices, hero_targets, read_collection
from midway_assistant.screen import ClientArea, NormalizedRect
from midway_assistant.ui import CollectionDialog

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


def test_choice_is_highlighted_without_becoming_inventory(tmp_path):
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
        ctrl.choice_matches = ((key, box),)
        ctrl.matches = ()
        ctrl._highlight(area)
        assert calls[-1] == (box, "collection", "未收集 · " + ctrl.item_name(key))
        assert key not in ctrl.relics
        ctrl.choice_matches = ()
        ctrl.limited_relic_matches = ((key, box),)
        ctrl._highlight(area)
        assert calls[-1][1] == "collection"
        ctrl.save_collection(set(), True)
        ctrl._highlight(area)
        assert calls[-1] == "hidden"
    finally:
        ctrl.close()


def test_choice_templates_reject_blocked_and_inventory_regions():
    key = DATA["heroes"]["lina"]["relic"][0]
    path = ROOT / DATA["relics"][key]["icon"]
    paths = [(key, path)]
    with Image.open(path) as icon:
        icon = icon.convert("RGB").resize((96, 96))
    frame = Image.new("RGB", (1920, 1080), "#16111b")
    frame.paste(icon, (1450, 949))
    assert not find_choices(frame, paths)
    frame.paste(icon, (900, 360))
    hits = find_choices(frame, paths)
    assert len(hits) == 1 and hits[0][0] == key
    assert not find_choices(frame, paths, NormalizedRect(.4, .3, .2, .2))
    assert not find_choices(frame, [])
