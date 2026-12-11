"""Phase 2 GUI tests: form-to-model consistency, red/amber states, tiredness,
focus, editing, and regressions for Qt defects found in the MVP.

Updated in phase 3 for the cue/task editor, the bad-electrodes input and the
rules that became errors (worst < best impedance)."""

import datetime as dt
from dataclasses import replace

from polari_app.controller import ExperimentController
from polari_app.experiment import (
    ExperimentDetails,
    new_experiment,
    parse_form,
    validate,
)
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import sample_experiments
from polari_app.gui.experiment_form import ExperimentForm
from polari_app.gui.main_window import MainWindow
from polari_app.gui.pages import OverviewPage
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot
from shiboken6 import Shiboken

NOW = dt.datetime(2026, 11, 24, 10, 0, tzinfo=dt.UTC)


def make_window(qtbot: QtBot, experiments=None) -> MainWindow:
    repository = InMemoryExperimentRepository(
        sample_experiments() if experiments is None else experiments
    )
    window = MainWindow(ExperimentController(repository, clock=lambda: NOW))
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window


def type_into(qtbot: QtBot, form: ExperimentForm, name: str, text: str) -> None:
    edit = form.line_edits[name]
    qtbot.keyClicks(edit, text)
    edit.editingFinished.emit()


def fill_required(qtbot: QtBot, form: ExperimentForm) -> None:
    type_into(qtbot, form, "title", "Synthetic GUI test")
    type_into(qtbot, form, "pilot", "p9")
    qtbot.keyClicks(form.text_edits["purpose"], "Created by a test.")
    qtbot.keyClicks(form.date_input.line_edit, "20112026")
    form.date_input.line_edit.editingFinished.emit()
    qtbot.keyClick(form.tiredness, Qt.Key.Key_Right)  # explicit choice: 1


# --- untouched and partially filled forms ------------------------------------------


def test_untouched_form_blocks_and_marks_every_required_field(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    outcome = window.editor.submit()
    form = window.editor.form
    assert outcome.experiment is None
    for name in ("title", "pilot", "purpose", "tiredness", "date"):
        assert form.field_state(name) == "error", name
    assert "Tiredness is required" in form.field_message("tiredness")
    assert form.tiredness_input.state_label.text() == "Not set"
    banner = window.editor.banner.text()
    assert "Title, Pilot, Purpose, Tiredness, Date" in banner


def test_first_error_gets_focus(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.activateWindow()
    window.show_new()
    form = window.editor.form
    type_into(qtbot, form, "title", "Has a title")
    window.editor.submit()
    # Form order is visual order: Date comes before Pilot in "General".
    first = form.focus_first_error()
    assert first is form.date_input.line_edit
    qtbot.waitUntil(lambda: QApplication.focusWidget() is form.date_input.line_edit)


def test_error_message_is_in_the_accessible_description(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    window.editor.submit()
    edit = window.editor.form.line_edits["title"]
    assert "Title is required." in edit.accessibleDescription()


def test_partial_form_marks_only_missing_fields(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    type_into(qtbot, form, "title", "Partial")
    type_into(qtbot, form, "pilot", "p2")
    window.editor.submit()
    assert form.field_state("title") == ""
    assert form.field_state("pilot") == ""
    assert form.field_state("purpose") == "error"


# --- tiredness: untouched vs chosen ----------------------------------------------


def test_untouched_tiredness_is_not_saved_as_zero(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    assert not form.tiredness_chosen
    assert form.raw().tiredness == ""


def test_explicit_zero_tiredness_is_saved(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    qtbot.keyClick(form.tiredness, Qt.Key.Key_Home)  # back to 0 on purpose
    assert form.tiredness.value() == 0
    assert form.tiredness_input.number.text() == "0"
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.tiredness == 0


def test_pressing_the_slider_at_zero_counts_as_a_choice(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.tiredness.sliderPressed.emit()
    assert form.tiredness_chosen
    assert form.raw().tiredness == "0"


def test_edit_form_keeps_stored_tiredness(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    stored = window.controller.list_experiments()[0]
    window.show_edit(stored.id)
    form = window.editor.form
    assert form.tiredness_chosen
    assert form.raw().tiredness == str(stored.details.tiredness)


# --- form-to-model consistency ---------------------------------------------------


def test_every_widget_reaches_the_model(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    texts = {
        "title": "Synthetic full form",
        "pilot": "p4",
        "experimenter": "Tester",
        "substances": "none",
        "ref_impedance": "0.44",
        "ref_impedance_2": "0.2",
        "best_impedance": "2.93",
        "worst_impedance": "9.63",
        "timings": "5",
    }
    for name, text in texts.items():
        form.line_edits[name].setText(text)
    form.bad_electrodes.set_text("-")
    rows = (("circle", "REST"), ("arrow left", "LEFT HAND MI"))
    form.paradigm_editor.set_rows(rows)
    form.text_edits["purpose"].setPlainText("Purpose")
    form.text_edits["notes"].setPlainText("Notes")
    form.date_input.set_text("20112026")  # normalized by raw()
    form.tiredness.setValue(7)
    form.layout_picker.choose("bci_layout")
    form.spin_boxes["sequence_length"].set_optional(32)
    form.spin_boxes["total_runs"].set_optional(4)
    form.check_boxes["upload_to_storage"].setChecked(True)

    outcome = window.editor.submit()
    assert outcome.experiment is not None
    expected = validate(
        parse_form(
            texts
            | {
                "purpose": "Purpose",
                "notes": "Notes",
                "date": "20-11-2026",
                "tiredness": "7",
                "layout": "bci_layout",
                "sequence_length": "32",
                "total_runs": "4",
                "total_trials": "",
                "play_game": False,
                "upload_to_storage": True,
                "bad_electrodes": "-",
                "paradigm": rows,
            }
        )
    )
    assert isinstance(expected, ExperimentDetails)
    assert outcome.experiment.details == expected
    assert outcome.experiment.details.bad_electrodes == ()
    assert outcome.experiment.details.total_trials is None


def test_eight_digit_date_is_normalized_without_focus_out(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.date_input.line_edit.setText("23122024")  # no editingFinished
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.details.date == dt.date(2024, 12, 23)


def test_paradigm_editor_rows_reach_the_raw_form(qtbot: QtBot) -> None:
    form = ExperimentForm()
    qtbot.addWidget(form)
    form.paradigm_editor.set_rows((("circle", "REST"), ("arrow up", "ARMS MI")))
    assert form.raw().paradigm == (("circle", "REST"), ("arrow up", "ARMS MI"))


# --- red / amber -----------------------------------------------------------------


def test_field_goes_red_then_amber_then_clear(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    type_into(qtbot, form, "best_impedance", "3")
    type_into(qtbot, form, "worst_impedance", "-1")
    assert form.field_state("worst_impedance") == "error"
    assert "negative" in form.field_message("worst_impedance")
    form.line_edits["worst_impedance"].setText("1")  # below best: still red
    assert form.field_state("worst_impedance") == "error"
    assert "cannot be lower" in form.field_message("worst_impedance")
    form.line_edits["worst_impedance"].setText("5")
    assert form.field_state("worst_impedance") == ""
    assert form.field_message("worst_impedance") == ""
    form.layout_picker.choose("Custom64")
    assert form.field_state("layout") == "warning"
    assert "⚠" in form.field_message("layout")
    form.layout_picker.choose("Mentalab32Ch")
    assert form.field_state("layout") == ""


def test_red_field_shows_no_warning_built_on_bad_input(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    form.paradigm_editor.set_rows(
        (("circle", "REST"), ("circle", "REST"), ("arrow left", "")), emit=True
    )
    assert form.field_state("paradigm") == "error"
    assert "Row 3 has no task" in form.field_message("paradigm")
    assert "more than once" not in form.field_message("paradigm")


def test_amber_only_form_saves_and_red_form_does_not(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    fill_required(qtbot, form)
    form.layout_picker.choose("Custom64")
    type_into(qtbot, form, "ref_impedance", "abc")
    assert window.editor.submit().experiment is None
    form.line_edits["ref_impedance"].setText("0.4")
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert [w.field for w in outcome.report.warnings] == ["layout"]


# --- editing ---------------------------------------------------------------------


def test_saving_an_unchanged_edit_keeps_the_revision(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    stored = window.controller.list_experiments()[1]
    window.show_edit(stored.id)
    outcome = window.editor.submit()
    assert outcome.unchanged
    assert window.current_page == "details"
    assert window.details.banner.text().endswith("No changes to save.")
    assert window.controller.get(stored.id) == stored


def test_large_stored_count_is_not_clamped_by_the_spin_box(qtbot: QtBot) -> None:
    base = sample_experiments()[2]
    big = new_experiment(replace(base.details, sequence_length=250_000), NOW, base.id)
    window = make_window(qtbot, [big])
    window.show_edit(big.id)
    assert window.editor.form.raw().sequence_length == "250000"
    assert window.editor.submit().unchanged


# --- regressions for Qt defects found in the MVP --------------------------------


def test_overview_deleted_before_loading_finishes(qtbot: QtBot) -> None:
    # Was: RuntimeError "Internal C++ object already deleted" from the
    # QTimer.singleShot callback. pytest-qt fails the test on such errors.
    page = OverviewPage(
        ExperimentController(InMemoryExperimentRepository(sample_experiments()))
    )
    page.refresh()
    Shiboken.delete(page)  # C++ object gone before the timer fires
    qtbot.wait(20)


def test_form_reset_hides_the_old_form_at_once(qtbot: QtBot) -> None:
    # Was: the old form stayed visible until deleteLater ran (overlap).
    window = make_window(qtbot)
    window.show_new()
    old = window.editor.form
    window.show_new()
    assert window.editor.form is not old
    assert not Shiboken.isValid(old) or not old.isVisible()
    assert not Shiboken.isValid(old) or old.parentWidget() is None
