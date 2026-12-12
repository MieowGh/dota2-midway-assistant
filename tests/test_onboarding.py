import json
import os

from PySide6.QtWidgets import QApplication, QPushButton

from midway_assistant import app
from midway_assistant.onboarding import SetupGuide


def test_first_run_and_previous_install(monkeypatch):
    monkeypatch.setattr(app, "read_installed_gsi_token", lambda: "local-test")
    fresh = app.read_settings()
    assert fresh["guidePending"]
    app.save_settings(fresh)
    assert app.read_settings()["guidePending"]
    app.save_settings({"token": "existing"})
    assert not app.read_settings().get("guidePending")


def test_guide_and_settings(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qt = QApplication.instance() or QApplication([])
    ctrl = app.AssistantApp(json.loads(app.DATA.read_text(encoding="utf-8")),
                            {"token": "local-test", "guidePending": True}, demo=True)
    try:
        ctrl.open_settings()
        buttons = {b.text(): b for b in ctrl.settings_window.findChildren(QPushButton)}
        buttons["关注纪念品与词条"].click()
        assert ctrl.ui._hero_settings_dialog.page.tabs.currentIndex() == 0
        ctrl.ui._hero_settings_dialog.close()
        guide = SetupGuide(ctrl, ctrl.ui)
        outcomes = iter((False, True))
        monkeypatch.setattr(ctrl, "install_gsi", lambda parent: next(outcomes))
        copied = []
        monkeypatch.setattr(ctrl, "copy_launch_arg", lambda: copied.append(True))
        guide.next_button.click()
        guide.install_button.click()
        assert not guide.next_button.isEnabled()
        guide.back_button.click()
        guide.next_button.click()
        assert not guide.next_button.isEnabled()
        guide.install_button.click()
        guide.next_button.click()
        assert guide.pages.currentIndex() == 2
        guide.copy_button.click()
        assert copied == [True]
        guide.next_button.click()
        guide.next_button.click()
        assert guide.result() == SetupGuide.Accepted
        monkeypatch.setattr(SetupGuide, "exec", lambda self: SetupGuide.Rejected)
        ctrl.open_guide()
        assert ctrl.settings["guidePending"]
        monkeypatch.setattr(SetupGuide, "exec", lambda self: SetupGuide.Accepted)
        buttons["安装引导"].click()
        assert not app.read_settings().get("guidePending")
        assert app.read_settings()["token"] == "local-test"
        qt.processEvents()
    finally:
        ctrl.settings_window.close()
        ctrl.close()
