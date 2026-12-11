"""Phase 4 regressions found by driving the real window with keyboard and mouse.

Each test covers one defect found in the exploratory offscreen run (see the
handover notes). The defects were observed with the exploratory script before
the fix; these tests were written after it.
"""

import datetime as dt

import pytest
from polari_app.controller import ExperimentController
from polari_app.experiment import RawExperiment, RawResults, validate
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import SAMPLE_IDS, sample_experiments
from polari_app.experiment.validation import number_text
from polari_app.gui.main_window import MainWindow
from polari_app.gui.widgets import BadElectrodesInput, DateInput, OptionalNumberInput
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit
from pytestqt.qtbot import QtBot

NOW = dt.datetime(2026, 11, 25, 10, 0, tzinfo=dt.UTC)


def make_window(qtbot: QtBot) -> MainWindow:
    repository = InMemoryExperimentRepository(sample_experiments())
    window = MainWindow(ExperimentController(repository, clock=lambda: NOW))
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window


# --- overview -----------------------------------------------------------------------


def test_filter_that_hides_the_selected_row_disables_open(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    overview = window.overview
    overview.table.selectRow(0)
    assert overview.open_button.isEnabled()
    overview.search.setText("no experiment has this text")
    assert not overview.open_button.isEnabled()
    overview.open_button.click()  # nothing hidden may be opened
    assert window.current_page == "overview"


def test_filter_keeps_a_visible_selection(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    overview = window.overview
    overview.table.selectRow(0)
    item = overview.table.item(0, 0)
    assert item is not None
    title = item.text()
    overview.search.setText(title)
    assert overview.open_button.isEnabled()


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_opens_the_selected_experiment(qtbot: QtBot, key: Qt.Key) -> None:
    # Qt on macOS does not emit `activated` for these keys by itself.
    window = make_window(qtbot)
    overview = window.overview
    overview.table.selectRow(1)
    opened: list[object] = []
    overview.open_requested.connect(opened.append)
    qtbot.keyClick(overview.table, key)
    assert len(opened) == 1  # exactly once, also where Qt emits `activated`
    assert window.current_page == "details"


# --- form inputs ---------------------------------------------------------------------


def test_date_with_spaces_is_not_cut_off(qtbot: QtBot) -> None:
    date = DateInput()
    qtbot.addWidget(date)
    date.line_edit.setText(" 25/04/2026 ")
    assert date.text() == " 25/04/2026 "  # a 10-character limit cut this
    date.line_edit.editingFinished.emit()
    assert date.text() == "25-04-2026"


def test_deleting_the_number_means_not_set(qtbot: QtBot) -> None:
    spin = OptionalNumberInput()
    qtbot.addWidget(spin)
    spin.show()
    spin.set_optional(7)
    spin.line_edit.setFocus()
    spin.line_edit.selectAll()
    qtbot.keyClick(spin.line_edit, Qt.Key.Key_Backspace)
    assert spin.text_value() == ""
    # Final weekly MVP: the empty field shows the "Not set" placeholder.
    assert spin.line_edit.placeholderText() == "Not set"


def test_deleting_the_number_keeps_zero_reachable(qtbot: QtBot) -> None:
    spin = OptionalNumberInput()
    qtbot.addWidget(spin)
    spin.set_optional(None)
    spin.plus_button.click()
    assert spin.text_value() == "0"


def test_commas_only_are_neither_none_nor_names(qtbot: QtBot) -> None:
    widget = BadElectrodesInput()
    qtbot.addWidget(widget)
    widget.set_text(" , ")
    assert widget.state.text() == "No names"
    result = validate(
        RawExperiment(
            title="t",
            pilot="p1",
            purpose="p",
            tiredness="1",
            date="01-11-2026",
            bad_electrodes=" , ",
        )
    )
    assert isinstance(result, list)
    assert [e.field for e in result] == ["bad_electrodes"]


def test_commas_only_turn_the_field_red(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    form.bad_electrodes.set_text(", ,")
    form.bad_electrodes.edited.emit()
    assert form.field_state("bad_electrodes") == "error"
    form.bad_electrodes.set_text("-")
    form.bad_electrodes.edited.emit()
    assert form.field_state("bad_electrodes") == ""


# --- results -------------------------------------------------------------------------


def test_saving_unchanged_results_keeps_the_revision(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    experiment_id = SAMPLE_IDS["demo_zeros"]
    window.show_details(experiment_id)
    before = window.controller.get(experiment_id)
    assert before is not None
    window.details.save_results_button.click()
    assert window.controller.get(experiment_id) == before
    assert "No changes to save" in window.details.results_banner.text()


def test_changed_results_still_create_a_revision(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    experiment_id = SAMPLE_IDS["demo_zeros"]
    window.show_details(experiment_id)
    before = window.controller.get(experiment_id)
    assert before is not None
    accuracy = window.details.result_inputs["best_accuracy"]
    assert isinstance(accuracy, QLineEdit)
    accuracy.setText("0.25")
    window.details.save_results_button.click()
    after = window.controller.get(experiment_id)
    assert after is not None
    assert after.revision == before.revision + 1
    assert after.results.best_accuracy == 0.25


def test_controller_reports_unchanged_results() -> None:
    repository = InMemoryExperimentRepository(sample_experiments())
    controller = ExperimentController(repository, clock=lambda: NOW)
    experiment = controller.get(SAMPLE_IDS["four_cue_training"])
    assert experiment is not None
    r = experiment.results

    def text(value: float | int | None) -> str:
        return "" if value is None else str(value)

    raw = RawResults(
        number_of_epochs=text(r.number_of_epochs),
        best_accuracy=text(r.best_accuracy),
        best_precision=text(r.best_precision),
        best_f1_score=text(r.best_f1_score),
        best_recall=text(r.best_recall),
        general_assessment=r.general_assessment,
    )
    outcome = controller.edit_results(experiment.id, raw)
    assert outcome.unchanged
    assert outcome.experiment == experiment
    assert controller.get(experiment.id) == experiment


# --- signal preview ------------------------------------------------------------------


def test_live_timer_stops_when_leaving_the_live_page(qtbot: QtBot) -> None:
    # Final weekly MVP: the Recordings-tab preview moved to the live session.
    window = make_window(qtbot)
    window.show_live(SAMPLE_IDS["partial"])
    assert window.live.timer.isActive()
    assert window.live.request_back()
    assert not window.live.timer.isActive()
    assert window.live.session is None


def test_closing_an_idle_live_page_twice_is_safe(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_live(SAMPLE_IDS["partial"])
    window.live.close_session()
    window.live.close_session()
    assert window.live.session is None
    assert not window.live.timer.isActive()


# --- number text ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (None, ""),
        (0.0, "0"),
        (1.0, "1"),
        (2.0, "2"),
        (0.633013879709, "0.633013879709"),
        (0.1 + 0.2, "0.30000000000000004"),
        (1e16, "1e+16"),
        (125, "125"),
    ],
)
def test_number_text_is_exact_and_reads_back(value: float | None, text: str) -> None:
    assert number_text(value) == text
    if value is not None:
        assert float(text) == value


def test_result_and_configuration_show_numbers_alike(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_details(SAMPLE_IDS["demo_zeros"])
    accuracy = window.details.result_inputs["best_accuracy"]
    assert isinstance(accuracy, QLineEdit)
    assert accuracy.text() == "0"
    window.show_edit(SAMPLE_IDS["three_cue_legs_mentalab"])
    form = window.editor.form
    assert not form.line_edits["best_impedance"].text().endswith(".0")
    assert window.editor.submit().unchanged
