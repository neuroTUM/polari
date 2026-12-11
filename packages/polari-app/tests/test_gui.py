"""Headless GUI tests (pytest-qt, QT_QPA_PLATFORM=offscreen).

They drive the real widgets and check the real model and store, not mocks.
"""

import datetime as dt
from dataclasses import replace

import numpy as np
import pytest
from polari_app.controller import ExperimentController
from polari_app.experiment.models import Experiment, RawExperiment
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import sample_experiments
from polari_app.experiment.validation import to_raw
from polari_app.gui.main_window import MainWindow
from polari_app.gui.signal_preview import WaveformView
from polari_app.gui.widgets import OptionalNumberInput
from polari_app.signals.synthetic import SyntheticEeg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit, QTableWidget
from pytestqt.qtbot import QtBot

NOW = dt.datetime(2026, 11, 14, 10, 0, tzinfo=dt.UTC)


def make_window(qtbot: QtBot, empty: bool = False) -> MainWindow:
    repository = InMemoryExperimentRepository([] if empty else sample_experiments())
    window = MainWindow(ExperimentController(repository, clock=lambda: NOW))
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window


def cell_text(table: QTableWidget, row: int, column: int = 0) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def open_sample(window: MainWindow, title: str) -> None:
    if window.current_page != "overview":
        window.show_overview()
        window.overview._populate()
    table = window.overview.table
    rows = [r for r in range(table.rowCount()) if cell_text(table, r) == title]
    assert rows, title
    table.selectRow(rows[0])
    window.overview.open_button.click()
    assert window.current_page == "details"


def with_layout(experiment: Experiment, layout: str) -> RawExperiment:
    return replace(to_raw(experiment.details), layout=layout)


def fill_required(window: MainWindow, qtbot: QtBot) -> None:
    form = window.editor.form
    qtbot.keyClicks(form.line_edits["title"], "Synthetic GUI test")
    qtbot.keyClicks(form.line_edits["pilot"], "p9")
    qtbot.keyClicks(form.text_edits["purpose"], "Created by a test.")
    qtbot.keyClicks(form.date_input.line_edit, "13112026")
    form.date_input.line_edit.editingFinished.emit()
    form.tiredness.setValue(4)


# --- startup and navigation ---------------------------------------------------


def test_startup_shows_sample_list(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    assert window.current_page == "overview"
    assert window.overview.state == "list"
    assert window.overview.table.rowCount() == 7


def test_overview_filter_hides_rows(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    table = window.overview.table
    window.overview.search.setText("leg mi")
    visible = [r for r in range(table.rowCount()) if not table.isRowHidden(r)]
    assert [cell_text(table, r) for r in visible] == ["Synthetic leg MI C"]
    assert window.overview.count_label.text() == "1 of 7 shown"
    window.overview.search.clear()
    assert window.overview.count_label.text() == "7 experiment(s)"


def test_startup_without_data_shows_empty_state(qtbot: QtBot) -> None:
    window = make_window(qtbot, empty=True)
    assert window.overview.state == "empty"


def test_refresh_shows_loading_state_first(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.overview.refresh()
    assert window.overview.state == "loading"
    qtbot.waitUntil(lambda: window.overview.state == "list")


def test_open_details_and_go_back(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.overview.table.selectRow(0)  # newest first
    qtbot.mouseClick(window.overview.open_button, Qt.MouseButton.LeftButton)
    assert window.current_page == "details"
    assert window.details.title_label.text() == "Synthetic arms and legs E"
    qtbot.mouseClick(window.details.back_button, Qt.MouseButton.LeftButton)
    assert window.current_page == "overview"


def test_details_mark_only_unset_values_as_empty(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    open_sample(window, "Synthetic draft F")  # partly filled in
    setup = window.details.config_grids["Electrode setup"].values
    assert setup["layout"].text() == "bci_layout"
    assert setup["layout"].property("empty") == "false"
    assert setup["bad_electrodes"].text() == "Not recorded"
    assert setup["bad_electrodes"].property("empty") == "true"
    paradigm = window.details.config_grids["Paradigm"].values
    assert paradigm["paradigm"].text() == "Not configured"
    assert paradigm["total_trials"].text() == "Not set"


def test_details_show_zero_and_none_differently(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    open_sample(window, "Synthetic demo G")
    paradigm = window.details.config_grids["Paradigm"].values
    assert paradigm["total_runs"].text() == "0"
    assert paradigm["total_runs"].property("empty") == "false"
    results = window.details.result_inputs
    accuracy = results["best_accuracy"]
    epochs = results["number_of_epochs"]
    assert isinstance(accuracy, QLineEdit)
    assert isinstance(epochs, OptionalNumberInput)
    assert accuracy.text() == "0"  # phase 4: same number text as elsewhere
    assert epochs.text_value() == "0"


def test_details_show_pairs_and_bad_electrodes(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    open_sample(window, "Synthetic hand MI B")
    paradigm = window.details.config_grids["Paradigm"].values["paradigm"].text()
    assert "1.  circle  →  REST" in paradigm
    assert "3.  arrow right  →  RIGHT HAND MI" in paradigm
    setup = window.details.config_grids["Electrode setup"].values
    assert setup["bad_electrodes"].text() == "F3, C3, P3"
    open_sample(window, "Synthetic MI training A")
    setup = window.details.config_grids["Electrode setup"].values
    assert setup["bad_electrodes"].text() == "None (checked)"


def test_details_show_stored_warning(qtbot: QtBot) -> None:
    repository = InMemoryExperimentRepository(sample_experiments())
    controller = ExperimentController(repository, clock=lambda: NOW)
    sample = sample_experiments()[0]
    outcome = controller.edit_details(sample.id, with_layout(sample, "Custom64"))
    assert outcome.experiment is not None
    window = MainWindow(controller)
    qtbot.addWidget(window)
    window.show_details(sample.id)
    assert not window.details.warning_banner.isHidden()
    assert "Custom64" in window.details.warning_banner.text()


def test_cancel_new_experiment_returns_to_list(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    qtbot.mouseClick(window.overview.new_button, Qt.MouseButton.LeftButton)
    assert window.current_page == "editor"
    qtbot.mouseClick(window.editor.cancel_button, Qt.MouseButton.LeftButton)
    assert window.current_page == "overview"


# --- create -------------------------------------------------------------------


def test_create_valid_experiment(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    fill_required(window, qtbot)
    form = window.editor.form
    assert form.date_input.text() == "13-11-2026"  # 8 digits were formatted
    form.check_boxes["play_game"].setChecked(True)
    qtbot.mouseClick(window.editor.submit_button, Qt.MouseButton.LeftButton)

    assert window.current_page == "details"
    created = window.details.experiment
    assert created is not None
    assert created.details.title == "Synthetic GUI test"
    assert created.details.date == dt.date(2026, 11, 13)
    assert created.details.tiredness == 4
    assert created.details.play_game is True
    assert window.details.banner.text().endswith("Experiment created.")
    window.show_overview()
    qtbot.waitUntil(lambda: window.overview.state == "list")
    assert window.overview.table.rowCount() == 8


def test_invalid_form_blocks_creation(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    qtbot.keyClicks(form.date_input.line_edit, "31022026")
    form.date_input.line_edit.editingFinished.emit()
    window.editor.submit()

    assert window.current_page == "editor"
    assert form.field_state("title") == "error"
    assert form.field_state("date") == "error"
    assert "real date" in form.field_message("date")
    assert "Title is required." in form.field_message("title")
    assert window.editor.banner.property("kind") == "error"
    assert len(window.controller.list_experiments()) == 7


def test_warning_does_not_block_creation(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    fill_required(window, qtbot)
    form = window.editor.form
    form.layout_picker.choose("Custom64")

    # Amber, not red, before submitting.
    assert form.field_state("layout") == "warning"
    assert "not one of the known layouts" in form.field_message("layout")

    window.editor.submit()
    assert window.current_page == "details"
    assert window.details.banner.property("kind") == "warning"
    created = window.details.experiment
    assert created is not None
    assert created.details.layout == "Custom64"


def test_error_and_warning_are_shown_together(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    window.show_new()
    form = window.editor.form
    form.layout_picker.choose("Custom64")
    window.editor.submit()
    assert form.field_state("layout") == "warning"
    assert form.field_state("title") == "error"
    assert "can be kept" in window.editor.banner.text()


# --- edit ---------------------------------------------------------------------


def test_edit_configuration_creates_new_revision(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    open_sample(window, "Synthetic draft F")
    before = window.details.experiment
    assert before is not None
    qtbot.mouseClick(window.details.edit_button, Qt.MouseButton.LeftButton)
    assert window.current_page == "editor"
    form = window.editor.form
    assert form.line_edits["title"].text() == before.details.title
    form.line_edits["title"].setText("Renamed synthetic baseline")
    window.editor.submit()
    after = window.details.experiment
    assert after is not None
    assert window.current_page == "details"
    assert after.revision == before.revision + 1
    assert after.details.title == "Renamed synthetic baseline"
    assert after.details.date == before.details.date


def test_results_validation_in_details(qtbot: QtBot) -> None:
    window = make_window(qtbot)
    open_sample(window, "Synthetic draft F")
    details = window.details
    accuracy = details.result_inputs["best_accuracy"]
    assert isinstance(accuracy, QLineEdit)
    accuracy.setText("63")  # percent instead of fraction
    details.save_results()
    assert accuracy.property("validation") == "error"
    accuracy.setText("0.63")
    details.save_results()
    assert details.experiment is not None
    assert details.experiment.results.best_accuracy == 0.63
    assert details.results_banner.property("kind") == "success"


# --- synthetic signal ---------------------------------------------------------


@pytest.mark.parametrize(("channels", "loss"), [(4, False), (32, True)])
def test_waveform_view_draws_with_and_without_gaps(
    qtbot: QtBot, channels: int, loss: bool
) -> None:
    # 32 channels with lost packets (NaN gaps) used to crash the old preview.
    # Final weekly MVP: the preview became the shared WaveformView.
    view = WaveformView()
    qtbot.addWidget(view)
    view.resize(900, 500)
    view.show()
    labels = tuple(f"Ch{i + 1}" for i in range(channels))
    view.configure(labels, 250.0, 10.0)
    source = SyntheticEeg(channels, 250.0, packet_loss=0.5 if loss else 0.0)
    for _ in range(400):  # 12.8 s: the sweep wraps around once
        view.push(source.next_packet(8), 8)
    view.redraw()
    qtbot.wait(1)  # let Qt paint
    assert view.buffer.shape == (channels, 2500)  # bounded by the window
    assert view.cursor_index == 3200 % 2500
    assert bool(np.isnan(view.buffer).any()) == loss


def test_synthetic_packet_loss_keeps_time_moving() -> None:
    source = SyntheticEeg(channel_count=2, sample_rate_hz=100, packet_loss=1.0)
    assert source.next_packet(10) is None
    assert source.samples_sent == 10
    clean = SyntheticEeg(channel_count=3, sample_rate_hz=100)
    packet = clean.next_packet(5)
    assert packet is not None
    assert packet.shape == (3, 5)


@pytest.mark.parametrize(
    ("channels", "rate", "loss"), [(0, 1.0, 0.0), (1, 0.0, 0.0), (1, 1.0, 2.0)]
)
def test_synthetic_source_rejects_bad_settings(
    channels: int, rate: float, loss: float
) -> None:
    with pytest.raises(ValueError, match="must"):
        SyntheticEeg(channels, rate, packet_loss=loss)
