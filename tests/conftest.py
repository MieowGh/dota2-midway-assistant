"""Shared pytest fixtures to keep tests isolated from user runtime files."""

from __future__ import annotations

import pytest

import midway_assistant.app as app_module


@pytest.fixture(autouse=True)
def _isolate_settings_file(tmp_path, monkeypatch):
    """Prevent any test from reading or overwriting the repository's settings.json."""
    monkeypatch.setattr(app_module, "SETTINGS", tmp_path / "settings.json")
