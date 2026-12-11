"""Final weekly MVP, phase 1: number fields, tiredness and the layout picker.

Driven through key presses and clicks where possible, not only setters.
"""

import datetime as dt

import pytest
from polari_app.controller import ExperimentController
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import SAMPLE_IDS, sample_experiments
from polari_app.experiment.vocabulary import find_layout, search_layouts
from polari_app.gui.experiment_form import ExperimentForm
from polari_app.gui.main_window import MainWindow
from polari_app.gui.widgets import OptionalNumberInput, TirednessInput
from polari_app.signals.montage import CUSTOM_NOTE, layout_geometry_note
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

NOW = dt.datetime(2026, 11, 25, 10, 0, tzinfo=dt.UTC)


def make_window(qtbot: QtBot) -> MainWindow:
    repository = InMemoryExperimentRepository(sample_experiments())
    window = MainWindow(ExperimentController(repository, clock=lambda: NOW))
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window


def number_input(qtbot: QtBot) -> OptionalNumberInput:
    widget = OptionalNumberInput()
    qtbot.addWidget(widget)
    widget.show()
    widget.line_edit.setFocus()
    return widget


# --- optional number fields ------------------------------------------------------


def test_typing_into_an_unset_field_works(qtbot: QtBot) -> None:
    widget = number_input(qtbot)
    qtbot.mouseClick(widget.line_edit, Qt.MouseButton.LeftButton)
    qtbot.keyClicks(widget.line_edit, "12")
    assert widget.text_value() == "12"


@pytest.mark.parametrize("typed", ["1.5", "-3", "abc", "1e3", "2,5"])
def test_invalid_text_is_kept_exactly_as_typed(qtbot: QtBot, typed: str) -> None:
    widget = number_input(qtbot)
    qtbot.keyClicks(widget.line_edit, typed)
    assert widget.text_value() == typed  # 1.5 must not become 15


def test_one_point_five_is_an_error_not_fifteen(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    runs = form.spin_boxes["total_runs"]
    runs.line_edit.setFocus()
    qtbot.keyClicks(runs.line_edit, "1.5")
    runs.edited.emit()
    assert form.raw().total_runs == "1.5"
    assert form.field_state("total_runs") == "error"
    assert "whole number" in form.field_message("total_runs")


def test_negative_count_is_an_error(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    trials = form.spin_boxes["total_trials"]
    qtbot.keyClicks(trials.line_edit, "-4")
    trials.edited.emit()
    assert form.field_state("total_trials") == "error"
    assert "negative" in form.field_message("total_trials")


def test_explicit_zero_and_clearing(qtbot: QtBot) -> None:
    widget = number_input(qtbot)
    qtbot.keyClicks(widget.line_edit, "0")
    assert (widget.text_value(), widget.is_set) == ("0", True)
    widget.line_edit.selectAll()
    qtbot.keyClick(widget.line_edit, Qt.Key.Key_Delete)
    assert (widget.text_value(), widget.is_set) == ("", False)


def test_select_all_and_replace(qtbot: QtBot) -> None:
    widget = number_input(qtbot)
    widget.set_optional(250)
    widget.line_edit.selectAll()
    qtbot.keyClicks(widget.line_edit, "38")
    assert widget.text_value() == "38"


def test_paste_replaces_the_selection(qtbot: QtBot) -> None:
    widget = number_input(qtbot)
    widget.set_optional(7)
    clipboard = QApplication.clipboard()
    clipboard.setText("61")
    widget.line_edit.selectAll()
    widget.line_edit.paste()
    assert widget.text_value() == "61"
    clipboard.setText("6.1")
    widget.line_edit.selectAll()
    widget.line_edit.paste()
    assert widget.text_value() == "6.1"  # pasted as is, reported by validation


def test_arrow_keys_and_buttons_step(qtbot: QtBot) -> None:
    widget = number_input(qtbot)
    qtbot.keyClick(widget.line_edit, Qt.Key.Key_Up)
    assert widget.text_value() == "0"  # from Not set the first step is 0
    widget.plus_button.click()
    assert widget.text_value() == "1"
    qtbot.keyClick(widget.line_edit, Qt.Key.Key_Down)
    qtbot.keyClick(widget.line_edit, Qt.Key.Key_Down)
    assert widget.text_value() == ""  # below 0 is Not set
    widget.minus_button.click()
    assert widget.text_value() == ""


def test_stepping_never_converts_invalid_text(qtbot: QtBot) -> None:
    widget = number_input(qtbot)
    qtbot.keyClicks(widget.line_edit, "1.5")
    widget.plus_button.click()
    qtbot.keyClick(widget.line_edit, Qt.Key.Key_Up)
    assert widget.text_value() == "1.5"


def test_epochs_in_results_accept_typing_and_report_decimals(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    experiment_id = SAMPLE_IDS["partial"]
    window.show_details(experiment_id)
    details = window.details
    epochs = details.result_inputs["number_of_epochs"]
    assert isinstance(epochs, OptionalNumberInput)
    epochs.line_edit.selectAll()
    qtbot.keyClicks(epochs.line_edit, "2.5")
    details.save_results()
    assert "whole number" in details.result_messages["number_of_epochs"].text()
    stored = window.controller.get(experiment_id)
    assert stored is not None
    assert stored.results.number_of_epochs is None  # nothing was saved
    epochs.line_edit.selectAll()
    qtbot.keyClicks(epochs.line_edit, "38")
    details.save_results()
    stored = window.controller.get(experiment_id)
    assert stored is not None
    assert stored.results.number_of_epochs == 38


# --- tiredness -----------------------------------------------------------------------


def test_tiredness_starts_unset(qtbot: QtBot) -> None:
    widget = TirednessInput()
    qtbot.addWidget(widget)
    assert (widget.text(), widget.chosen) == ("", False)
    assert widget.state_label.text() == "Not set"


def test_typing_tiredness_moves_the_slider(qtbot: QtBot) -> None:
    widget = TirednessInput()
    qtbot.addWidget(widget)
    qtbot.keyClicks(widget.number, "7")
    assert widget.slider.value() == 7
    assert widget.text() == "7"


def test_slider_writes_the_number(qtbot: QtBot) -> None:
    widget = TirednessInput()
    qtbot.addWidget(widget)
    qtbot.keyClick(widget.slider, Qt.Key.Key_End)
    assert widget.text() == "10"
    qtbot.keyClick(widget.slider, Qt.Key.Key_Home)
    assert widget.text() == "0"  # explicit zero


@pytest.mark.parametrize("typed", ["11", "-1", "1.5", "x"])
def test_out_of_range_tiredness_is_kept_and_rejected(qtbot: QtBot, typed: str) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    qtbot.keyClicks(form.tiredness_input.number, "4")
    # Paste replaces the text in one step (typing "11" passes through "1").
    QApplication.clipboard().setText(typed)
    form.tiredness_input.number.selectAll()
    form.tiredness_input.number.paste()
    assert form.raw().tiredness == typed  # never moved to the nearest position
    assert form.tiredness.value() == 4  # the slider keeps the last valid value
    assert form.tiredness_input.state_label.text() == "Invalid"


@pytest.mark.parametrize("value", [0, 10])
def test_tiredness_range_boundaries_save(qtbot: QtBot, value: int) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    form.line_edits["title"].setText("Boundary")
    form.line_edits["pilot"].setText("p4")
    form.text_edits["purpose"].setPlainText("Test")
    form.date_input.set_text("20-11-2026")
    qtbot.keyClicks(form.tiredness_input.number, str(value))
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.tiredness == value


def test_clearing_tiredness_makes_it_unset_again(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    qtbot.keyClick(form.tiredness, Qt.Key.Key_Right)
    assert form.tiredness_chosen
    form.tiredness_input.number.clear()
    assert not form.tiredness_chosen
    assert form.raw().tiredness == ""


def test_loaded_tiredness_shows_in_both(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    stored = window.controller.get(SAMPLE_IDS["demo_zeros"])
    assert stored is not None
    window.show_edit(stored.id)
    tiredness = window.editor.form.tiredness_input
    assert tiredness.text() == str(stored.details.tiredness)
    assert tiredness.slider.value() == stored.details.tiredness
    assert window.editor.submit().unchanged


# --- layout picker -----------------------------------------------------------------


def test_layout_search_helpers() -> None:
    known = ["bci_layout", "Mentalab32Ch", "lab 64"]
    assert search_layouts("lab", known) == ["lab 64", "Mentalab32Ch"]  # prefix first
    assert find_layout("  MENTALAB32CH ", known) == "Mentalab32Ch"
    assert find_layout("lab   64", known) == "lab 64"
    assert find_layout("new", known) is None


def test_search_and_pick_with_the_keyboard(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.show()
    picker = form.layout_picker
    picker.open_popup()
    qtbot.keyClicks(picker.popup.search, "ment")
    assert [row[2] for row in picker.popup.items()][0] == "Mentalab32Ch"
    qtbot.keyClick(picker.popup.search, Qt.Key.Key_Return)
    assert form.raw().layout == "Mentalab32Ch"
    assert not picker.popup.isVisible()


def test_arrow_keys_move_through_the_results(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.show()
    picker = form.layout_picker
    picker.open_popup()
    qtbot.keyClick(picker.popup.search, Qt.Key.Key_Down)
    qtbot.keyClick(picker.popup.search, Qt.Key.Key_Return)
    assert form.raw().layout == "Mentalab32Ch"  # second row


def test_create_is_offered_only_for_new_names(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    picker = form.layout_picker
    picker.open_popup("mentalab32CH")
    assert all(action != "create" for _l, action, _n in picker.popup.items())
    picker.open_popup("  lab   64 ")
    creates = [n for _l, action, n in picker.popup.items() if action == "create"]
    assert creates == ["lab 64"]


def test_created_layout_is_kept_for_the_session(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    window.editor.form.layout_picker.choose("Lab 64")
    assert window.editor.form.raw().layout == "Lab 64"
    window.editor.cancel_button.click()
    window.show_new()  # a fresh form still offers it
    picker = window.editor.form.layout_picker
    picker.open_popup()
    assert "Lab 64" in [n for _l, _a, n in picker.popup.items()]
    picker.choose("lab 64")  # different case: the existing spelling is used
    assert window.editor.form.raw().layout == "Lab 64"
    assert window.controller.known_layouts().count("Lab 64") == 1


def test_clear_layout(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.layout_picker.choose("bci_layout")
    form.layout_picker.open_popup()
    clear = [
        i for i, row in enumerate(form.layout_picker.popup.items()) if row[1] == "clear"
    ]
    assert clear
    form.layout_picker.popup.list.setCurrentRow(clear[0])
    form.layout_picker.popup.activate_current()
    assert form.raw().layout == ""


def test_stored_custom_layout_is_loaded_unchanged_and_offered(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    form.line_edits["title"].setText("Custom layout")
    form.line_edits["pilot"].setText("p7")
    form.text_edits["purpose"].setPlainText("x")
    form.date_input.set_text("20-11-2026")
    qtbot.keyClicks(form.tiredness_input.number, "3")
    form.layout_picker.choose("EEG  Cap 24")
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.layout == "EEG Cap 24"
    window.show_edit(outcome.experiment.id)
    assert window.editor.form.layout_picker.value() == "EEG Cap 24"
    assert window.editor.submit().unchanged
    assert "EEG Cap 24" in window.controller.known_layouts()


def test_geometry_note_is_honest() -> None:
    assert layout_geometry_note("EEG Cap 24") == CUSTOM_NOTE
    assert "not configured" in layout_geometry_note("Mentalab32Ch")
    assert "not configured" in layout_geometry_note("")


def test_picker_shows_the_geometry_note(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.layout_picker.choose("EEG Cap 24")
    assert form.layout_picker.geometry_label.text() == CUSTOM_NOTE
