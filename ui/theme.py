"""
AEGIS theme system — one owner for every color the GUI uses.

Design (from the GUI-identity pitch, approved):

- Four themes as token dicts: AEGIS Dusk (default, the
  lavender/purple near-black), Deep Space Blue (institutional), Cyber
  Orchid (neon accent), Paper Lavender (light/day).
- SEMANTIC tokens are fixed across every theme: win/loss, armed,
  kill, positive/negative data. Themes may restyle backgrounds and
  accents, never the meaning of red/green family colors.
- Every hardcoded setStyleSheet color in app/widgets migrates to
  tokens from here; a widget never picks a hex literal again.
- Numbers use a tabular-figure monospace stack (font_feature applies
  QFont kerning off + monospaced digits in code; QSS sets the family)
  so PnL columns stop jittering as digits change.

Usage:
    from ui.theme import apply_theme, theme, THEMES

    apply_theme(app, "dusk")            # at startup (persisted choice)
    theme().color("win")                # token lookup -> "#7DE0B8"
    theme().qss()                       # full stylesheet text
    theme().strategy_accent("Pullback") # per-strategy pastel
"""

import json

from core.paths import DATA_DIR

THEME_PREFERENCE_PATH = DATA_DIR / "ui_theme.json"

# Number displays: tabular figures stop right-aligned digits from
# jittering. Family stack falls back gracefully on any Windows.
NUMERIC_FONT_FAMILY = '"JetBrains Mono", "Cascadia Mono", Consolas, monospace'
UI_FONT_FAMILY = '"Segoe UI"'

# ---------------------------------------------------------------
# Semantic tokens — FIXED MEANING across all themes. A theme may
# restyle surfaces and accents but never these meanings.
# ---------------------------------------------------------------
_SEMANTIC = {
    "win": "#7DE0B8",        # profitable — mint family
    "loss": "#FF8FA8",       # losing — soft rose family
    "neutral": "#A79BC8",    # flat / unknown — muted lavender-grey
    "armed": "#FFB86B",      # execution layer armed — amber
    "kill": "#FF5C7A",       # kill switch engaged — hard rose-red
    "demo_on": "#8AB4FF",    # demo automation live — periwinkle blue
    "connected": "#7DE0B8",  # feed connected — same family as win
    "warn": "#E6C86B",       # caution / accumulate verdicts
    "buy": "#7DE0B8",        # bid side
    "sell": "#FF8FA8",       # ask side
}

# Per-strategy accent ramp (stable assignment, pastel family).
_STRATEGY_ACCENTS = [
    "#B9A7FF",  # lavender
    "#8AB4FF",  # periwinkle
    "#7DE0B8",  # mint
    "#FFB3C6",  # rose pastel
    "#E6C86B",  # gold pastel
    "#9FE8FF",  # ice cyan
    "#D9B3FF",  # orchid pastel
    "#FFD3A6",  # peach
]

# ---------------------------------------------------------------
# Theme token sets. Only surfaces/accents vary; semantics stay put.
# ---------------------------------------------------------------
THEMES = {
    # The default: near-black with a purple cast — not a traditional
    # terminal green-on-black, same low glare.
    "dusk": {
        "display_name": "AEGIS Dusk",
        "base": "#0E0C16",        # window background
        "panel": "#16121F",       # card / panel background
        "raised": "#1E1830",      # raised elements, inputs, rows
        "border": "#2C2440",      # panel borders
        "text": "#E8E3F5",        # primary text
        "text_dim": "#A79BC8",    # secondary text
        "accent": "#B9A7FF",      # buttons, links, active tab, selection
        "accent_text": "#14101F",  # text on accent buttons
        "qss_selection": "#B9A7FF",
    },
    # Institutional calm: deep blue, the "trust me" theme.
    "deep_space": {
        "display_name": "Deep Space Blue",
        "base": "#0A0E1A",
        "panel": "#111726",
        "raised": "#182032",
        "border": "#24304A",
        "text": "#E6ECFA",
        "text_dim": "#8FA3C8",
        "accent": "#5B8DEF",
        "accent_text": "#0A0E1A",
        "qss_selection": "#5B8DEF",
    },
    # The neon one. Restrict to accents and state glows; surfaces
    # stay near-black so 8-hour sessions do not fatigue.
    "cyber_orchid": {
        "display_name": "Cyber Orchid",
        "base": "#08060D",
        "panel": "#100B18",
        "raised": "#181024",
        "border": "#3A2450",
        "text": "#F2E9FF",
        "text_dim": "#B09BC8",
        "accent": "#C77DFF",
        "accent_text": "#08060D",
        "qss_selection": "#C77DFF",
    },
    # Light/day theme for sunlit rooms — a true LAVENDER field, not
    # white: base carries the purple cast while cards/inputs step
    # lighter on top of it, so panels stay visible and the dark ink
    # text keeps ~12:1 contrast. (Flat #B9A7FF everywhere was tried
    # and failed: zero layer separation = unreadable.)
    "paper_lavender": {
        "display_name": "Paper Lavender",
        "base": "#E4DEF8",
        "panel": "#EFEAFB",
        "raised": "#F7F4FE",
        "border": "#C9BEE8",
        "text": "#241E3A",
        "text_dim": "#6B6390",
        "accent": "#7C6FD9",
        "accent_text": "#FFFFFF",
        "qss_selection": "#7C6FD9",
    },
}

DEFAULT_THEME = "dusk"


def _load_preference():
    try:
        data = json.loads(THEME_PREFERENCE_PATH.read_text(encoding="utf-8"))
        name = str(data.get("theme", "")).lower()
        if name in THEMES:
            return name
    except (OSError, ValueError):
        pass
    return DEFAULT_THEME


def save_preference(name):
    if name not in THEMES:
        return
    try:
        THEME_PREFERENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
        THEME_PREFERENCE_PATH.write_text(
            json.dumps({"theme": name}), encoding="utf-8"
        )
    except OSError as error:
        print("[THEME] preference save failed:", error)


class Theme:
    """Active theme: token lookups, QSS generation, strategy accents."""

    def __init__(self, name):
        self.name = name
        self.tokens = dict(_SEMANTIC)
        self.tokens.update(THEMES[name])

    # -- token access -------------------------------------------------

    def color(self, token):
        return self.tokens.get(token, self.tokens["text"])

    # -- QSS ----------------------------------------------------------

    def qss(self):
        t = self.tokens
        return f"""
QMainWindow {{
    background:{t['base']};
}}

QWidget {{
    color:{t['text']};
    font-size:10pt;
    font-family:{UI_FONT_FAMILY};
}}

QFrame#card {{
    background:{t['panel']};
    border-radius:14px;
    border:1px solid {t['border']};
}}

QListWidget {{
    background:{t['panel']};
    border:none;
}}

QListWidget::item {{
    padding:12px;
    border-radius:8px;
}}

QListWidget::item:selected {{
    background:{t['qss_selection']};
    color:{t['accent_text']};
}}

QLabel#title {{
    font-size:18pt;
    font-weight:bold;
}}

QLabel#badge {{
    padding:6px 12px;
    background:{t['raised']};
    border-radius:8px;
}}

QLabel#connected {{
    color:{t['connected']};
}}

QPushButton {{
    background:{t['raised']};
    border:1px solid {t['border']};
    border-radius:6px;
    padding:6px 12px;
    color:{t['text']};
}}

QPushButton:hover {{
    border:1px solid {t['accent']};
}}

QPushButton:pressed {{
    background:{t['panel']};
}}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
    background:{t['raised']};
    border:1px solid {t['border']};
    border-radius:6px;
    padding:4px 8px;
    color:{t['text']};
}}

QTabBar::tab {{
    background:{t['panel']};
    color:{t['text_dim']};
    padding:8px 16px;
    border:1px solid {t['border']};
}}

QTabBar::tab:selected {{
    background:{t['raised']};
    color:{t['accent']};
    border-bottom:2px solid {t['accent']};
}}

QTableWidget, QTreeWidget {{
    background:{t['panel']};
    alternate-background-color:{t['raised']};
    color:{t['text']};
    border:1px solid {t['border']};
    font-family:{NUMERIC_FONT_FAMILY};
}}

QScrollBar:vertical {{
    background:{t['base']};
    width:10px;
}}

QScrollBar::handle:vertical {{
    background:{t['border']};
    border-radius:5px;
    min-height:30px;
}}

QScrollBar::handle:vertical:hover {{
    background:{t['accent']};
}}

QScrollBar::add-line, QScrollBar::sub-line {{
    height:0; width:0;
}}

/* Layout contract: the app scrolls up and down only. Horizontal
   scrollbars are disabled globally so panels must reflow/wrap, and
   pre-wrapped report text stays inside its card. */
QScrollBar:horizontal {{
    height:0;
    background:transparent;
}}

QAbstractScrollArea {{
    background:{t['panel']};
}}

QTextBrowser, QTextEdit {{
    background:{t['panel']};
    border:1px solid {t['border']};
    border-radius:8px;
    padding:4px;
}}

QMenu {{
    background:{t['panel']};
    border:1px solid {t['border']};
    border-radius:8px;
    padding:4px;
}}

QMenu::item {{
    padding:6px 24px 6px 12px;
    border-radius:6px;
}}

QMenu::item:selected {{
    background:{t['raised']};
    color:{t['accent']};
}}

QMenu::separator {{
    height:1px;
    background:{t['border']};
    margin:4px 8px;
}}

QToolTip {{
    background:{t['raised']};
    color:{t['text']};
    border:1px solid {t['border']};
    padding:4px;
}}
"""

    # -- strategy accents ---------------------------------------------

    def strategy_accent(self, strategy):
        """Stable pastel per strategy name; unknown -> accent."""
        if not strategy:
            return self.color("accent")
        index = sum(ord(ch) for ch in str(strategy)) % len(
            _STRATEGY_ACCENTS
        )
        return _STRATEGY_ACCENTS[index]


_active = Theme(_load_preference())


def theme():
    """The active theme (module-level singleton)."""
    return _active


def set_theme(name):
    """Switch the active theme and persist the choice."""
    global _active
    if name not in THEMES:
        return False
    _active = Theme(name)
    save_preference(name)
    return True


def apply_theme(app, name=None):
    """Apply a theme's stylesheet to the QApplication. Returns the
    theme's display name; unknown names fall back to the default."""
    if name is None:
        name = _load_preference()
    if not set_theme(name):
        name = DEFAULT_THEME
        set_theme(name)
    app.setStyleSheet(theme().qss())
    return THEMES[name]["display_name"]
