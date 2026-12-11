"""Final December MVP, phase 2: theme-consistent calendar, notices, tables.

Behavioural checks (which colours and states the code chooses), not
pixel-exact screenshots.
"""

import datetime as dt

import numpy as np
from polari_app.acquisition.session import (
    LiveSettings,
    SampleSource,
    is_partial_label,
)
from polari_app.controller import ExperimentController
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import SAMPLE_IDS, sample_experiments
from polari_app.gui.main_window import MainWindow
from polari_app.gui.style import DARK, LIGHT, apply_style, current_theme
from polari_app.gui.widgets import ThemedCalendar
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

NOW = dt.datetime(2026, 12, 11, 10, 0, tzinfo=dt.UTC)
PARTIAL = SAMPLE_IDS["partial"]


def make_window(qtbot: QtBot, settings: LiveSettings | None = None) -> MainWindow:
    repository = InMemoryExperimentRepository(sample_experiments())
    controller = ExperimentController(
        repository, clock=lambda: NOW, live_settings=settings
    )
    window = MainWindow(controller, lambda _p: True, lambda _p, _t: True)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window


# --- calendar --------------------------------------------------------------------


def test_weekends_are_not_red(qtbot: QtBot) -> None:
    # regression: Qt's default Saturday/Sunday formats are red.
    calendar = ThemedCalendar()
    qtbot.addWidget(calendar)
    for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday, Qt.DayOfWeek.Monday):
        color = calendar.weekdayTextFormat(day).foreground().color().name()
        assert color == current_theme().text_faint
    calendar.setSelectedDate(QDate(2026, 12, 9))
    saturday, wednesday = QDate(2026, 12, 12), QDate(2026, 12, 2)
    assert calendar.day_style(saturday).text == calendar.day_style(wednesday).text


def test_calendar_day_states(qtbot: QtBot) -> None:
    calendar = ThemedCalendar()
    qtbot.addWidget(calendar)
    calendar.setSelectedDate(QDate(2026, 12, 9))
    theme = current_theme()
    selected = calendar.day_style(QDate(2026, 12, 9))
    assert (selected.background, selected.outline) == (theme.accent_soft, theme.accent)
    other_month = calendar.day_style(QDate(2027, 1, 2))
    assert other_month.text == theme.text_faint  # secondary but readable
    in_month = calendar.day_style(QDate(2026, 12, 20))
    assert in_month.text == theme.text
    assert in_month.background is None


def test_calendar_follows_theme_switch(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    calendar = ThemedCalendar()
    qtbot.addWidget(calendar)
    calendar.setSelectedDate(QDate(2026, 12, 9))
    try:
        apply_style(app, LIGHT)
        calendar.refresh_theme()
        assert calendar.day_style(QDate(2026, 12, 9)).background == LIGHT.accent_soft
        apply_style(app, DARK)
        calendar.refresh_theme()
        assert calendar.day_style(QDate(2026, 12, 9)).background == DARK.accent_soft
        sunday = calendar.weekdayTextFormat(Qt.DayOfWeek.Sunday)
        assert sunday.foreground().color().name() == DARK.text_faint
    finally:
        apply_style(app, DARK)


def test_date_picking_still_works(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    date = window.editor.form.date_input
    date.set_text("03-12-2026")
    date._sync_calendar()
    assert date.calendar.selectedDate() == QDate(2026, 12, 3)
    date.calendar.clicked.emit(QDate(2027, 1, 15))  # a future date is allowed
    assert date.text() == "15-01-2027"
    report = window.controller.check(window.editor.form.raw())
    assert all(e.is_warning for e in report.issues_for("date"))


# --- overview ---------------------------------------------------------------------


def test_filter_without_matches_says_so(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    overview = window.overview
    overview.search.setText("zzz-nothing")
    assert overview.no_match_label.isVisibleTo(overview)
    assert "zzz-nothing" in overview.no_match_label.text()
    overview.search.clear()
    assert not overview.no_match_label.isVisibleTo(overview)


def test_table_headers_are_left_aligned(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    for table in (window.overview.table, window.details.recordings_table):
        alignment = table.horizontalHeader().defaultAlignment()
        assert alignment & Qt.AlignmentFlag.AlignLeft


# --- live notices -----------------------------------------------------------------


class _Failing:
    def __init__(self, inner: SampleSource, packets: int) -> None:
        self.inner, self.left = inner, packets

    @property
    def channel_count(self) -> int:
        return self.inner.channel_count

    @property
    def samples_sent(self) -> int:
        return self.inner.samples_sent

    def next_packet(self, sample_count: int) -> np.ndarray | None:
        self.left -= 1
        if self.left < 0:
            raise OSError("unplugged")
        return self.inner.next_packet(sample_count)


def test_source_stop_shows_overlay_and_partial_status(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_live(PARTIAL)
    live = window.live
    session = live.session
    assert session is not None
    session.source = _Failing(session.source, 3)
    live.start_recording()
    for _ in range(4):
        live.pump(8)
    assert "SOURCE STOPPED" in live.waveform.overlay.text()
    assert live.waveform.overlay.property("kind") == "error"
    assert live.rec_pill.text() == "PARTIAL · NOT ATTACHED"
    assert live.pending_row.isVisibleTo(live)
    # banner and its actions share one notice line
    assert live.pending_row.parentWidget() is live.notice
    live.discard_unattached()
    assert live.rec_pill.text() == "NOT RECORDING"


def test_reopening_clears_the_overlay(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_live(PARTIAL)
    window.live.waveform.set_overlay("✖  SOURCE STOPPED", "error")
    window.live.request_back()
    window.show_live(PARTIAL)
    assert not window.live.waveform.overlay.isVisibleTo(window.live)


def test_attached_partial_is_marked_in_recordings(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_live(SAMPLE_IDS["four_cue_training"])  # has one complete recording
    live = window.live
    session = live.session
    assert session is not None
    session.source = _Failing(session.source, 2)
    live.start_recording()
    for _ in range(3):
        live.pump(8)
    live.attach_unattached()
    live.request_back()
    table = window.details.recordings_table
    last = table.rowCount() - 1
    name = table.item(last, 0)
    status = table.item(last, 6)
    assert name is not None
    assert status is not None
    assert is_partial_label(name.text())
    assert status.text().startswith("Partial")
    first = table.item(0, 6)
    assert first is not None
    assert first.text() == "Complete"


def test_row_hover_tracks_the_mouse_row(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    table = window.overview.table
    rect = table.visualRect(table.model().index(2, 0))
    qtbot.mouseMove(table.viewport(), rect.center())
    assert window.overview.row_hover.row == 2
