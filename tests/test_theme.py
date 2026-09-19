"""Tests for the ui.theme system: tokens, QSS, persistence, accents."""

import json

import pytest

from ui import theme as theme_module
from ui.theme import (
    DEFAULT_THEME,
    THEMES,
    Theme,
    apply_theme,
    set_theme,
    theme,
)


@pytest.fixture(autouse=True)
def isolated_preference(tmp_path, monkeypatch):
    monkeypatch.setattr(
        theme_module, "THEME_PREFERENCE_PATH", tmp_path / "ui_theme.json"
    )
    yield


def test_all_themes_define_every_layout_token():
    required = {
        "display_name",
        "base",
        "panel",
        "raised",
        "border",
        "text",
        "text_dim",
        "accent",
        "accent_text",
        "qss_selection",
    }
    for name, tokens in THEMES.items():
        missing = required - set(tokens)
        assert not missing, f"{name} missing {missing}"


def test_semantic_tokens_are_identical_across_themes():
    """The load-bearing rule: a theme restyles surfaces, never the
    meaning of win/loss/kill colors."""
    reference = dict(theme_module._SEMANTIC)
    for name in THEMES:
        t = Theme(name)
        for key, value in reference.items():
            assert t.color(key) == value, (
                f"{name} changed semantic token {key}"
            )


def test_qss_renders_and_contains_tokens():
    for name in THEMES:
        qss = Theme(name).qss()
        assert THEMES[name]["base"] in qss
        assert "QMainWindow" in qss


def test_default_theme_is_dusk():
    assert DEFAULT_THEME == "dusk"
    # The default mapping, independent of any persisted preference:
    # the singleton may legitimately hold the user's saved theme.
    assert Theme(DEFAULT_THEME).name == DEFAULT_THEME


def test_set_theme_switches_and_persists(tmp_path):
    original = theme_module._active
    try:
        assert set_theme("deep_space") is True
        assert theme().name == "deep_space"
        saved = json.loads(
            theme_module.THEME_PREFERENCE_PATH.read_text(encoding="utf-8")
        )
        assert saved["theme"] == "deep_space"
    finally:
        # Restore the singleton so this test leaks no global state.
        theme_module._active = original


def test_set_theme_rejects_unknown():
    assert set_theme("rainbow_dash") is False
    assert theme().name in THEMES


def test_apply_theme_rejects_unknown_and_falls_back(qtapp=None):
    class FakeApp:
        def __init__(self):
            self.sheet = None

        def setStyleSheet(self, sheet):
            self.sheet = sheet

    app = FakeApp()
    display = apply_theme(app, "not_a_theme")
    assert display == THEMES[DEFAULT_THEME]["display_name"]
    assert THEMES[DEFAULT_THEME]["base"] in app.sheet


def test_strategy_accent_is_stable_and_within_ramp():
    t = Theme("dusk")
    first = t.strategy_accent("Pullback")
    assert first == t.strategy_accent("Pullback")
    assert first == Theme("deep_space").strategy_accent("Pullback")
    assert first.startswith("#")
    assert t.strategy_accent(None) == t.color("accent")
