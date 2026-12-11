"""Phase 3 GUI tests: the form matches the aligned model in both directions."""

import datetime as dt

import pytest
from polari_app.controller import ExperimentController
from polari_app.experiment import CueTaskPair, validate
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import SAMPLE_IDS, sample_experiments
from polari_app.experiment.vocabulary import KNOWN_LAYOUTS, PARADIGM_TEMPLATES
from polari_app.gui.cue_task_editor import CueTaskEditor
from polari_app.gui.experiment_form import ExperimentForm
from polari_app.gui.main_window import MainWindow
from polari_app.gui.widgets import OptionalNumberInput
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QLineEdit, QToolButton
from pytestqt.qtbot import QtBot

NOW = dt.datetime(2026, 11, 25, 10, 0, tzinfo=dt.UTC)


def make_window(qtbot: QtBot) -> MainWindow:
    repository = InMemoryExperimentRepository(sample_experiments())
    window = MainWindow(ExperimentController(repository, clock=lambda: NOW))
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window


def fill_required(qtbot: QtBot, form: ExperimentForm) -> None:
    form.line_edits["title"].setText("Synthetic alignment test")
    form.line_edits["pilot"].setText("p9")
    form.text_edits["purpose"].setPlainText("Created by a test.")
    form.date_input.set_text("20-11-2026")
    qtbot.keyClick(form.tiredness, Qt.Key.Key_Right)


# --- model -> form -> model ---------------------------------------------------------


@pytest.mark.parametrize("name", SAMPLE_IDS)
def test_loading_a_fixture_into_the_form_changes_nothing(
    qtbot: QtBot, name: str
) -> None:
    window = make_window(qtbot)
    stored = window.controller.get(SAMPLE_IDS[name])
    assert stored is not None
    window.show_edit(stored.id)
    assert validate(window.editor.form.raw()) == stored.details
    outcome = window.editor.submit()
    assert outcome.unchanged
    assert window.controller.get(stored.id) == stored


def test_edit_form_shows_zero_counts_as_zero(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_edit(SAMPLE_IDS["demo_zeros"])
    spins = window.editor.form.spin_boxes
    assert spins["total_runs"].text() == "0"
    assert spins["total_runs"].text_value() == "0"
    window.show_edit(SAMPLE_IDS["partial"])
    trials = window.editor.form.spin_boxes["total_trials"]
    assert (trials.text(), trials.line_edit.placeholderText()) == ("", "Not set")


def test_clearing_a_zero_count_saves_none(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_edit(SAMPLE_IDS["demo_zeros"])
    window.editor.form.spin_boxes["total_runs"].set_optional(None)
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.total_runs is None
    assert outcome.experiment.details.total_trials == 0


# --- optional number widget ---------------------------------------------------------


def test_optional_spin_box_tells_none_from_zero(qtbot: QtBot) -> None:
    # Final weekly MVP: OptionalSpinBox was replaced by the text-based
    # OptionalNumberInput; "Not set" is now the placeholder, not the text.
    spin = OptionalNumberInput()
    qtbot.addWidget(spin)
    assert (spin.text(), spin.text_value(), spin.is_set) == ("", "", False)
    assert spin.line_edit.placeholderText() == "Not set"
    spin.set_optional(0)
    assert (spin.text(), spin.text_value(), spin.is_set) == ("0", "0", True)
    qtbot.keyClick(spin.line_edit, Qt.Key.Key_Down)  # one step below zero
    assert spin.text_value() == ""
    spin.set_optional(0)
    assert spin.text_value() == "0"
    spin.set_optional(None)
    assert spin.text_value() == ""


# --- cue/task editor ----------------------------------------------------------------


def test_editor_add_move_remove_keeps_order(qtbot: QtBot) -> None:
    editor = CueTaskEditor()
    qtbot.addWidget(editor)
    with qtbot.waitSignal(editor.changed):
        editor.add_row("circle", "REST")
    editor.add_row("arrow left", "LEFT HAND MI")
    editor.add_row("arrow right", "RIGHT HAND MI")
    editor.move_row(2, -1)
    assert editor.rows() == (
        ("circle", "REST"),
        ("arrow right", "RIGHT HAND MI"),
        ("arrow left", "LEFT HAND MI"),
    )
    editor.move_row(0, -1)  # already first: nothing happens
    editor.remove_row(0)
    assert editor.rows()[0] == ("arrow right", "RIGHT HAND MI")
    assert editor.table.isVisibleTo(editor)


def test_editor_templates_and_clear(qtbot: QtBot) -> None:
    editor = CueTaskEditor()
    qtbot.addWidget(editor)
    assert not editor.empty_label.isHidden()
    menu = editor.template_button.menu()
    assert menu is not None
    names = [action.text() for action in menu.actions()]
    assert names == list(PARADIGM_TEMPLATES)
    menu.actions()[3].trigger()  # arms + legs
    assert editor.rows() == PARADIGM_TEMPLATES["Arms + legs (3 cues)"]
    editor.clear_button.click()
    assert editor.rows() == ()
    assert not editor.empty_label.isHidden()


def test_row_buttons_act_on_their_own_row(qtbot: QtBot) -> None:
    editor = CueTaskEditor()
    qtbot.addWidget(editor)
    editor.set_rows(PARADIGM_TEMPLATES["Hands (3 cues)"])
    actions = editor.table.cellWidget(1, 2)
    assert actions is not None
    remove_second = actions.findChildren(QToolButton)[2]
    assert remove_second.toolTip() == "Remove pair"
    remove_second.click()
    assert editor.rows() == (("circle", "REST"), ("arrow right", "RIGHT HAND MI"))


def test_incomplete_pair_is_red_and_blocks_saving(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.paradigm_editor.add_row("circle", "REST")
    form.paradigm_editor.add_row("arrow left", "")
    assert form.field_state("paradigm") == "error"
    outcome = window.editor.submit()
    assert outcome.experiment is None
    assert "Row 2 has no task" in form.field_message("paradigm")
    assert "Cues → Tasks" in window.editor.banner.text()
    form.paradigm_editor.set_rows((("circle", "REST"), ("arrow left", "LEFT LEG MI")))
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.paradigm[1] == CueTaskPair(
        "arrow left", "LEFT LEG MI"
    )


def test_first_error_focus_reaches_the_paradigm(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.paradigm_editor.set_rows((("", "REST"),))
    window.editor.submit()
    assert form.focus_first_error() is form.paradigm_editor.table


def test_unconfigured_paradigm_saves(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.paradigm_editor.add_row()  # a blank row is ignored
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.paradigm == ()


# --- other widgets ------------------------------------------------------------------


def test_layout_choices_offer_the_known_layouts(qtbot: QtBot) -> None:
    # Final weekly MVP: the editable combo became the search/create picker.
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.layout_picker.open_popup()
    picks = [name for _label, action, name in form.layout_picker.popup.items()]
    assert picks == list(KNOWN_LAYOUTS)
    form.layout_picker.choose("Mentalab32Ch")
    assert form.raw().layout == "Mentalab32Ch"


@pytest.mark.parametrize(
    ("text", "state", "stored"),
    [
        ("", "Not recorded", None),
        ("-", "None (checked)", ()),
        ("FZ, CP2, C3", "3 electrode(s)", ("FZ", "CP2", "C3")),
    ],
)
def test_bad_electrodes_input_states(
    qtbot: QtBot, text: str, state: str, stored: tuple[str, ...] | None
) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.bad_electrodes.set_text(text)
    assert form.bad_electrodes.state.text() == state
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.bad_electrodes == stored


def test_bad_electrodes_none_button(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.bad_electrodes.none_button.click()
    assert form.raw().bad_electrodes == "-"


@pytest.mark.parametrize("typed", ["25/04/2026", "25042026", "25-04-2026"])
def test_date_formats_are_normalized_on_focus_out(qtbot: QtBot, typed: str) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    qtbot.keyClicks(form.date_input.line_edit, typed)
    form.date_input.line_edit.editingFinished.emit()
    assert form.date_input.text() == "25-04-2026"


def test_slash_date_is_accepted_without_focus_out(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.date_input.line_edit.setText("28/06/2026")
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.date == dt.date(2026, 6, 28)


def test_invalid_pilot_is_red_with_format_guidance(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.line_edits["pilot"].setText("P3")
    form.line_edits["pilot"].editingFinished.emit()
    assert form.field_state("pilot") == "error"
    assert "p3 or p18" in form.field_message("pilot")
    assert window.editor.submit().experiment is None


# --- results ------------------------------------------------------------------------


def test_results_keep_precision_and_zero(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_details(SAMPLE_IDS["partial"])
    details = window.details
    precision = details.result_inputs["best_precision"]
    epochs = details.result_inputs["number_of_epochs"]
    assert isinstance(precision, QLineEdit)
    assert isinstance(epochs, OptionalNumberInput)
    precision.setText("0.653061224490")
    epochs.set_optional(0)
    details.save_results()
    saved = details.experiment
    assert saved is not None
    assert saved.results.best_precision == 0.653061224490
    assert saved.results.number_of_epochs == 0
    assert saved.results.best_recall is None
    assert precision.text() == "0.65306122449"  # same float, shortest form


# --- theme and layout (phase 3 visual refinement) -------------------------------------


def test_theme_toggle_switches_light_and_dark(qtbot: QtBot) -> None:
    from polari_app.gui.style import DARK, LIGHT, apply_style, current_theme

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    apply_style(app, LIGHT)
    window = make_window(qtbot)
    window.show_details(SAMPLE_IDS["four_cue_training"])
    window.toggle_theme()
    try:
        assert current_theme() is DARK
        assert DARK.background in app.styleSheet()
        assert app.palette().color(QPalette.ColorRole.Window).name() == DARK.background
        assert window.theme_button.text().endswith("Light")
        # Data on the page is untouched by a theme switch.
        assert window.details.experiment == window.controller.get(
            SAMPLE_IDS["four_cue_training"]
        )
    finally:
        window.toggle_theme()
    assert current_theme() is LIGHT


def test_storage_state_has_a_light_and_text(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_details(SAMPLE_IDS["partial"])
    assert window.details.storage_label.text().startswith("Local only")
    assert window.details.storage_led.toolTip() == window.details.storage_label.text()


def test_form_stacks_columns_in_a_narrow_window(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    window.resize(1400, 900)
    qtbot.waitUntil(lambda: not form.single_column)
    window.resize(960, 700)
    qtbot.waitUntil(lambda: form.single_column)
    purpose = form.text_edits["purpose"]
    assert purpose.height() == purpose.maximumHeight()  # not squeezed
