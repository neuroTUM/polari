"""Design system: light and dark themes and the application style sheet.

The visual language follows the neuroTUM EEG UI concept
(``neurotum-eeg-ui-concept/src/index.css`` and its components): a calm,
dark scientific palette, one cyan accent that always means "selected", rose
for recording, amber for "simulated / demo", thin 1 px panel lines instead of
heavy shadows, small upper-case section labels and monospace numbers and
channel names. The light theme uses the same roles with light surfaces.

Technically it still follows the PySide6 playground (``ex11``): one
``app.setStyleSheet`` call themes the whole app and every colour comes from a
``Theme``, so both themes share one template. Error and warning states differ
in colour *and* icon, so they never rely on colour alone.
"""

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QWidget

ASSETS = Path(__file__).parent / "assets"
CHECK_ICON = (ASSETS / "check.svg").as_posix()
UP_ICON = (ASSETS / "chevron-up.svg").as_posix()
DOWN_ICON = (ASSETS / "chevron-down.svg").as_posix()
LEFT_ICON = (ASSETS / "chevron-left.svg").as_posix()
RIGHT_ICON = (ASSETS / "chevron-right.svg").as_posix()
ERROR_ICON = "✖"  # heavy multiplication x
WARNING_ICON = "⚠"  # warning sign
SANS_FAMILIES = ("Inter", "SF Pro Text", "Helvetica Neue", "Segoe UI", "Arial")
MONO_FAMILIES = ("SF Mono", "JetBrains Mono", "Menlo", "Consolas", "Courier New")


def mono_font(point_size: float = 11.0, bold: bool = False) -> QFont:
    """Monospace font for channel names and numbers (as in the JS concept)."""
    font = QFont()
    font.setFamilies(list(MONO_FAMILIES))
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSizeF(point_size)
    font.setBold(bold)
    return font


@dataclass(frozen=True, slots=True)
class Theme:
    name: str
    background: str
    surface: str
    """Panels and cards."""
    surface_alt: str
    """Raised parts: headers, hover, chips."""
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    """The selection colour (cyan): selected channel, primary action, focus."""
    accent_hover: str
    accent_soft: str
    on_accent: str
    error: str
    error_bg: str
    error_border: str
    warning: str
    warning_bg: str
    warning_border: str
    success: str
    success_bg: str
    success_border: str
    recording: str
    recording_soft: str
    demo: str
    """Amber: marks simulated data and placeholders."""
    demo_soft: str
    # Status LED colours (playground ex11: OK / WARN / BAD / OFF).
    led_ok: str
    led_warn: str
    led_bad: str
    led_off: str
    plot_background: str
    plot_axis: str
    plot_grid: str
    trace: str
    trace_hover: str
    cursor: str
    head_fill: str
    head_line: str
    electrode_fill: str
    electrode_line: str


# Concept palette (index.css): bg #0a0e13, panel #0f141b, raised #151c25,
# line #1f2833 / #2b3644, ink #e3e9f0 / #a3afbd / #6b7888, sel #22d3ee,
# rec #f43f5e, demo #fbbf24.
DARK = Theme(
    name="dark",
    background="#0a0e13",
    surface="#0f141b",
    surface_alt="#151c25",
    border="#1f2833",
    border_strong="#2b3644",
    text="#e3e9f0",
    text_muted="#a3afbd",
    text_faint="#6b7888",
    accent="#22d3ee",
    accent_hover="#67e8f9",
    accent_soft="#0c2b33",
    on_accent="#06222a",
    error="#fb7185",
    error_bg="#2a1219",
    error_border="#f43f5e",
    warning="#fbbf24",
    warning_bg="#2a2111",
    warning_border="#d99a12",
    success="#34d399",
    success_bg="#0e2620",
    success_border="#14805c",
    recording="#f43f5e",
    recording_soft="#3a1520",
    demo="#fbbf24",
    demo_soft="#2a2111",
    led_ok="#34d399",
    led_warn="#fbbf24",
    led_bad="#f43f5e",
    led_off="#6b7888",
    plot_background="#0a0e13",
    plot_axis="#6b7888",
    plot_grid="#1c2530",
    trace="#8c9aab",
    trace_hover="#dfe6ee",
    cursor="#f8fafc",
    head_fill="#0d1218",
    head_line="#3a4757",
    electrode_fill="#18212b",
    electrode_line="#4a5a6c",
)

LIGHT = Theme(
    name="light",
    background="#f3f5f8",
    surface="#ffffff",
    surface_alt="#eef2f6",
    border="#e0e6ed",
    border_strong="#c7d0da",
    text="#0f172a",
    text_muted="#475569",
    text_faint="#8592a6",
    accent="#0891b2",
    accent_hover="#0e7490",
    accent_soft="#dff5fa",
    on_accent="#ffffff",
    error="#b42318",
    error_bg="#fdeceb",
    error_border="#d92d20",
    warning="#7a4b00",
    warning_bg="#fff6dc",
    warning_border="#e0a300",
    success="#166b46",
    success_bg="#e6f6ee",
    success_border="#86cfab",
    recording="#e11d48",
    recording_soft="#ffe4ea",
    demo="#a15c00",
    demo_soft="#fff4dc",
    led_ok="#16a34a",
    led_warn="#e0a300",
    led_bad="#e11d48",
    led_off="#94a3b8",
    plot_background="#ffffff",
    plot_axis="#64748b",
    plot_grid="#e8edf3",
    trace="#4b5b70",
    trace_hover="#0f172a",
    cursor="#0f172a",
    head_fill="#f8fafc",
    head_line="#94a3b8",
    electrode_fill="#eef2f6",
    electrode_line="#94a3b8",
)

THEMES = {LIGHT.name: LIGHT, DARK.name: DARK}
_current: Theme = DARK
"""Dark is the default, as in the JS concept; light is one click away."""


def section_label(text: str, object_name: str = "SectionLabel") -> QLabel:
    """A small upper-case, letter-spaced label ("ELECTRODE MAP").

    Qt style sheets support neither ``text-transform`` nor ``letter-spacing``,
    so both are applied here.
    """
    label = QLabel(text.upper())
    label.setObjectName(object_name)
    spaced(label, 1.3)
    return label


def spaced(widget: QWidget, pixels: float) -> None:
    """Letter spacing for badges and section labels (not possible in QSS)."""
    font = widget.font()
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, pixels)
    widget.setFont(font)


def current_theme() -> Theme:
    return _current


def style_sheet(t: Theme) -> str:
    """The whole application style sheet for one theme."""
    sans = ", ".join(f'"{f}"' for f in SANS_FAMILIES)
    mono = ", ".join(f'"{f}"' for f in MONO_FAMILIES)
    inputs = "QLineEdit, QPlainTextEdit, QComboBox, QSpinBox"
    states = ", ".join(
        f'{w}[validation="{{state}}"]'
        for w in (
            "QLineEdit",
            "QPlainTextEdit",
            "QComboBox",
            "QSpinBox",
            "QPushButton#PickerField",
            "QTableWidget",
        )
    )
    return f"""
QWidget {{ font-family: {sans}; font-size: 13px; color: {t.text}; }}
QMainWindow, QStackedWidget, QStackedWidget > QWidget, QScrollArea,
QScrollArea > QWidget > QWidget, QTabWidget > QStackedWidget > QWidget {{
    background: {t.background};
}}
QToolTip {{
    background: {t.surface_alt}; color: {t.text}; border: 1px solid {t.border_strong};
    padding: 5px 7px;
}}

/* --- top bar (concept AppHeader) ------------------------------------------ */
QFrame#TopBar {{ background: {t.surface}; border-bottom: 1px solid {t.border}; }}
QLabel#Brand {{ font-size: 14px; font-weight: 650; color: {t.text}; }}
QLabel#BrandSub {{ font-size: 11px; color: {t.text_faint}; }}
QLabel#Crumb {{ color: {t.text_muted}; font-size: 12.5px; }}
QLabel#CrumbCurrent {{ color: {t.text}; font-size: 12.5px; font-weight: 600; }}
QLabel#DemoBadge {{
    color: {t.demo}; background: {t.demo_soft}; border: 1px solid {t.demo};
    border-radius: 4px; padding: 2px 7px; font-size: 10.5px; font-weight: 700;

}}
QFrame#VRule {{ background: {t.border}; max-width: 1px; min-width: 1px; }}

/* --- text ---------------------------------------------------------------- */
QLabel#PageTitle {{ font-size: 21px; font-weight: 650; }}
QLabel#PageSubtitle, QLabel#Hint {{ color: {t.text_muted}; }}
QLabel#Hint {{ font-size: 12px; }}
QLabel#RequiredHint {{ color: {t.text_faint}; font-size: 12px; }}
/* Section labels: small, upper case, spaced, as "ELECTRODE MAP" in the concept */
QLabel#CardTitle, QLabel#SectionLabel {{
    font-size: 11px; font-weight: 650; color: {t.text_faint};
}}
QLabel#FieldLabel {{ color: {t.text_muted}; }}
QLabel#RequiredLabel {{ color: {t.text}; font-weight: 600; }}
QLabel#ValueLabel {{ color: {t.text}; }}
QLabel#ValueLabel[empty="true"] {{ color: {t.text_faint}; font-style: italic; }}
QLabel#EmptyState {{ color: {t.text_muted}; font-size: 15px; }}
QLabel#Mono, QLabel#Stat {{ font-family: {mono}; }}
QLabel#Stat {{ font-size: 13px; color: {t.text}; }}
QLabel#StatLabel {{
    font-size: 9.5px; color: {t.text_faint}; font-weight: 600;
}}
QLabel#Chip {{
    background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 4px;
    padding: 2px 8px; color: {t.text_muted}; font-family: {mono}; font-size: 12px;
}}
QLabel#Pill {{
    border-radius: 4px; padding: 3px 8px; font-size: 11px; font-weight: 700;
    color: {t.text_faint}; border: 1px solid {t.border};
}}
QLabel#Pill[kind="live"] {{
    color: {t.success}; background: {t.success_bg}; border-color: {t.success_border};
}}
QLabel#Pill[kind="paused"] {{
    color: {t.warning}; background: {t.warning_bg}; border-color: {t.warning_border};
}}
QLabel#Pill[kind="recording"] {{
    color: {t.recording}; background: {t.recording_soft}; border-color: {t.recording};
}}
QLabel#WaveOverlay {{
    border-radius: 6px; padding: 6px 12px; font-weight: 700; font-size: 12px;
}}
QLabel#WaveOverlay[kind="warning"] {{
    color: {t.warning}; background: {t.warning_bg};
    border: 1px solid {t.warning_border};
}}
QLabel#WaveOverlay[kind="error"] {{
    color: {t.error}; background: {t.error_bg}; border: 1px solid {t.error_border};
}}
QLabel#Readout {{
    border: 1px dashed {t.border_strong}; border-radius: 6px; padding: 8px 10px;
    color: {t.text_muted};
}}
QLabel#Readout[selected="true"] {{
    border: 1px solid {t.accent}; background: {t.accent_soft}; color: {t.text};
}}

/* --- cards / panels ------------------------------------------------------ */
QFrame#Card, QFrame#Panel {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px;
}}
QFrame#SidePanel {{
    background: {t.surface}; border: none; border-right: 1px solid {t.border};
}}
QFrame#Card QLabel, QFrame#Panel QLabel, QFrame#SidePanel QLabel {{
    background: transparent;
}}
QFrame#Card QCheckBox {{ background: transparent; }}

/* --- inputs -------------------------------------------------------------- */
{inputs} {{
    background: {t.background}; border: 1px solid {t.border_strong};
    border-radius: 6px; padding: 5px 8px; selection-background-color: {t.accent};
    selection-color: {t.on_accent};
}}
/* Not on QPlainTextEdit: a style-sheet min-height would replace its fixed
   height as the minimum, and a narrow layout would then squeeze it. */
QLineEdit, QComboBox, QSpinBox {{ min-height: 20px; }}
QLineEdit#NumberEdit, QLineEdit#TirednessNumber {{ font-family: {mono}; }}
QComboBox QAbstractItemView {{
    background: {t.surface}; border: 1px solid {t.border_strong};
    selection-background-color: {t.accent_soft}; selection-color: {t.text};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus,
QPushButton#PickerField:focus {{
    border: 1px solid {t.accent};
}}
QSpinBox {{ padding: 3px 24px 2px 8px; }}
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border; width: 22px; border: none;
    border-left: 1px solid {t.border}; background: transparent;
}}
QSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 6px; }}
QSpinBox::down-button {{
    subcontrol-position: bottom right; border-bottom-right-radius: 6px;
}}
QSpinBox::up-arrow {{ image: url({UP_ICON}); width: 10px; height: 10px; }}
QSpinBox::down-arrow {{ image: url({DOWN_ICON}); width: 10px; height: 10px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right;
    width: 24px; border: none;
}}
QComboBox::down-arrow {{ image: url({DOWN_ICON}); width: 10px; height: 10px; }}
QLineEdit#Search {{ padding: 7px 10px; border-radius: 6px; }}
QPushButton#PickerField {{
    text-align: left; background: {t.background}; border: 1px solid {t.border_strong};
    border-radius: 6px; padding: 6px 9px; font-weight: 400;
}}
QPushButton#PickerField[empty="true"] {{ color: {t.text_faint}; }}
QPushButton#PickerField:hover {{ border-color: {t.text_faint}; }}
QFrame#PickerPopup {{
    background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 8px;
}}
QListWidget#PickerList {{ border: none; background: transparent; }}
QListWidget#PickerList::item {{ padding: 7px 8px; border: none; border-radius: 4px; }}
QListWidget#PickerList::item:selected {{
    background: {t.accent_soft}; color: {t.text};
}}
QToolButton#StepButton {{
    min-width: 26px; max-width: 26px; padding: 4px 0; font-family: {mono};
    font-size: 14px; color: {t.text_muted}; background: {t.surface_alt};
}}
{states.format(state="error")} {{
    border: 2px solid {t.error_border}; background: {t.error_bg};
}}
{states.format(state="warning")} {{
    border: 2px solid {t.warning_border}; background: {t.warning_bg};
}}
QSlider::groove:horizontal {{
    height: 4px; background: {t.border_strong}; border-radius: 2px;
}}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}
QSlider[unset="true"]::sub-page:horizontal {{ background: {t.border_strong}; }}
QSlider::handle:horizontal {{
    background: {t.surface}; border: 2px solid {t.accent}; width: 14px;
    margin: -7px 0; border-radius: 9px;
}}
QSlider[unset="true"]::handle:horizontal {{ border-color: {t.text_faint}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border: 1px solid {t.border_strong};
    border-radius: 4px; background: {t.background};
}}
QCheckBox::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked {{
    background: {t.accent}; border-color: {t.accent}; image: url({CHECK_ICON});
}}
QCheckBox::indicator:disabled {{ background: {t.surface_alt}; }}

QLabel#FieldMessage[severity="error"] {{ color: {t.error}; }}
QLabel#FieldMessage[severity="warning"] {{ color: {t.warning}; }}

/* --- banners --------------------------------------------------------------- */
QLabel#Banner {{ border-radius: 6px; padding: 8px 12px; }}
QLabel#Banner[kind="error"] {{
    background: {t.error_bg}; color: {t.error}; border: 1px solid {t.error_border};
}}
QLabel#Banner[kind="warning"] {{
    background: {t.warning_bg}; color: {t.warning};
    border: 1px solid {t.warning_border};
}}
QLabel#Banner[kind="success"] {{
    background: {t.success_bg}; color: {t.success};
    border: 1px solid {t.success_border};
}}

/* --- buttons ------------------------------------------------------------- */
QPushButton, QToolButton {{
    background: {t.surface_alt}; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 6px; padding: 6px 13px; font-weight: 600; font-size: 12.5px;
}}
QPushButton:hover, QToolButton:hover {{ border-color: {t.text_faint}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {t.border}; }}
QPushButton#Primary {{
    background: {t.accent}; color: {t.on_accent}; border: 1px solid {t.accent};
    padding: 7px 16px;
}}
QPushButton#Primary:hover {{
    background: {t.accent_hover}; border-color: {t.accent_hover};
}}
QPushButton#Record {{
    color: {t.recording}; background: transparent; border: 1px solid {t.recording};
}}
QPushButton#Record:hover {{ background: {t.recording_soft}; }}
QPushButton#StopRecord {{
    color: #ffffff; background: {t.recording}; border: 1px solid {t.recording};
}}
/* #Record/#StopRecord are more specific than :disabled, so restate it: a
   disabled record button must never look ready to record. */
QPushButton#Record:disabled, QPushButton#StopRecord:disabled {{
    color: {t.text_faint}; background: transparent;
    border: 1px dashed {t.border_strong};
}}
QPushButton#Ghost, QToolButton#RowAction, QToolButton#ThemeToggle {{
    background: transparent; border: 1px solid transparent; color: {t.text_muted};
}}
QPushButton#Ghost:hover, QToolButton#RowAction:hover,
QToolButton#ThemeToggle:hover {{
    background: {t.surface_alt}; border: 1px solid {t.border}; color: {t.text};
}}
QToolButton#RowAction {{ padding: 2px 6px; }}
QToolButton#RowAction:checked {{
    color: {t.accent}; background: {t.accent_soft}; border: 1px solid {t.accent};
}}
QToolButton::menu-indicator {{ image: none; }}
QPushButton:disabled, QToolButton:disabled {{
    color: {t.text_faint}; background: transparent;
    border: 1px dashed {t.border_strong};
}}

/* --- tables and lists ---------------------------------------------------- */
QTableWidget, QListWidget {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px;
    gridline-color: {t.border}; selection-background-color: {t.accent_soft};
    selection-color: {t.text}; alternate-background-color: {t.surface_alt};
    outline: none;
}}
QTableWidget::item {{ padding: 4px 8px; border-bottom: 1px solid {t.border}; }}
QTableWidget::item:selected {{ background: {t.accent_soft}; color: {t.text}; }}
QTableWidget#PairTable {{ background: transparent; border: 1px solid {t.border}; }}
QTableWidget#PairTable::item {{ border: none; padding: 0; }}
QTableWidget#PairTable QComboBox {{ padding: 3px 6px; margin: 2px 2px; }}
QListWidget::item {{ padding: 8px; border-bottom: 1px solid {t.border}; }}
QListWidget#ChannelList {{ border: none; background: transparent; }}
QListWidget#ChannelList::item {{
    padding: 5px 8px; border: 1px solid transparent; border-radius: 5px;
    font-family: {mono};
}}
QListWidget#ChannelList::item:selected {{
    background: {t.accent_soft}; color: {t.accent}; border: 1px solid {t.accent};
}}
QListWidget#ChannelList::item:hover:!selected {{ background: {t.surface_alt}; }}
QHeaderView::section {{
    background: {t.surface_alt}; color: {t.text_faint}; border: none;
    border-bottom: 1px solid {t.border}; padding: 7px 8px; font-weight: 650;
    font-size: 11px;
}}
QTableCornerButton::section {{ background: {t.surface_alt}; border: none; }}

/* --- tabs ---------------------------------------------------------------- */
QTabWidget::pane {{ border: none; border-top: 1px solid {t.border}; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: {t.text_muted}; padding: 9px 16px;
    border: none; border-bottom: 2px solid transparent; font-weight: 600;
}}
QTabBar::tab:selected {{ color: {t.accent}; border-bottom: 2px solid {t.accent}; }}
QTabBar::tab:hover:!selected {{ color: {t.text}; }}

/* --- misc ---------------------------------------------------------------- */
QStatusBar {{ background: {t.surface}; border-top: 1px solid {t.border}; }}
QStatusBar QLabel {{ color: {t.text_faint}; font-size: 11.5px; font-family: {mono}; }}
QStatusBar QLabel#StatusDemo {{ color: {t.demo}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {t.border_strong}; border-radius: 4px; min-height: 30px;
}}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{
    background: {t.border_strong}; border-radius: 4px; min-width: 30px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QMenu {{ background: {t.surface}; border: 1px solid {t.border_strong}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t.accent_soft}; color: {t.text}; }}
/* --- calendar (ThemedCalendar paints the days; this styles the rest) ---- */
QMenu#CalendarMenu {{ padding: 6px; border-radius: 8px; }}
QCalendarWidget QWidget {{ alternate-background-color: {t.surface}; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{
    background: {t.surface}; border-bottom: 1px solid {t.border}; padding: 2px;
}}
QCalendarWidget QToolButton {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: {t.text}; font-weight: 600; padding: 4px 8px;
}}
QCalendarWidget QToolButton:hover {{
    background: {t.surface_alt}; border-color: {t.border};
}}
QCalendarWidget QToolButton#qt_calendar_prevmonth,
QCalendarWidget QToolButton#qt_calendar_nextmonth {{
    min-width: 26px; max-width: 26px; padding: 4px;
}}
QCalendarWidget QToolButton#qt_calendar_prevmonth {{
    qproperty-icon: url({LEFT_ICON});
}}
QCalendarWidget QToolButton#qt_calendar_nextmonth {{
    qproperty-icon: url({RIGHT_ICON});
}}
QCalendarWidget QToolButton::menu-indicator {{ image: none; width: 0; }}
QCalendarWidget QAbstractItemView {{
    /* the selected day is drawn by ThemedCalendar.paintCell */
    background: {t.surface}; selection-background-color: transparent;
    selection-color: {t.text}; outline: none; border: none;
}}
QCalendarWidget QSpinBox {{ padding: 2px 22px 2px 6px; min-height: 18px; }}
QMessageBox {{ background: {t.surface}; }}
"""


def palette(t: Theme) -> QPalette:
    """A palette that matches the theme, for the parts Qt draws natively
    (check boxes, calendar, menus) and that the style sheet does not cover."""
    roles = QPalette.ColorRole
    colors = {
        roles.Window: t.background,
        roles.WindowText: t.text,
        roles.Base: t.surface,
        roles.AlternateBase: t.surface_alt,
        roles.Text: t.text,
        roles.Button: t.surface,
        roles.ButtonText: t.text,
        roles.Highlight: t.accent,
        roles.HighlightedText: t.on_accent,
        roles.PlaceholderText: t.text_faint,
        roles.ToolTipBase: t.surface,
        roles.ToolTipText: t.text,
        roles.Light: t.surface,
        roles.Midlight: t.border,
        roles.Mid: t.border_strong,
        roles.Dark: t.text_faint,
        roles.Shadow: t.text_faint,
        roles.Link: t.accent,
    }
    result = QPalette()
    for role, color in colors.items():
        result.setColor(role, QColor(color))
    for role in (roles.Text, roles.WindowText, roles.ButtonText):
        result.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.text_faint))
    return result


def apply_style(app: QApplication, theme: Theme | None = None) -> None:
    global _current
    _current = theme or _current
    app.setStyle("Fusion")
    app.setPalette(palette(_current))
    app.setStyleSheet(style_sheet(_current))


def set_validation_state(widget: QWidget, state: str) -> None:
    """Mark a widget as "error", "warning" or "" (normal) and re-style it."""
    if widget.property("validation") == state:
        return
    widget.setProperty("validation", state)
    refresh_style(widget)


def refresh_style(widget: QWidget) -> None:
    """Qt does not re-apply dynamic-property selectors on its own."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def storage_color(local_only: bool) -> QColor:
    """Storage state colour: amber LED while local, green once uploaded."""
    t = current_theme()
    return QColor(t.led_warn if local_only else t.led_ok)
