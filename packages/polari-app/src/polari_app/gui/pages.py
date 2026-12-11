"""The three screens: Experiment overview, editor (new/edit) and details."""

import datetime as dt
from uuid import UUID

import numpy as np
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from polari_app.acquisition.session import is_partial_label
from polari_app.controller import ExperimentController, SaveOutcome
from polari_app.experiment.models import (
    CueTaskPair,
    Experiment,
    ExperimentDetails,
    FieldError,
    RawResults,
)
from polari_app.experiment.validation import (
    IMPEDANCE_FIELDS,
    LABELS,
    METRIC_FIELDS,
    FormReport,
    check_warnings,
    format_date,
    join_list,
    number_text,
)
from polari_app.gui.experiment_form import ExperimentForm
from polari_app.gui.signal_preview import WaveformView
from polari_app.gui.style import (
    current_theme,
    refresh_style,
    section_label,
    set_validation_state,
    storage_color,
)
from polari_app.gui.widgets import (
    Banner,
    FieldMessage,
    OptionalNumberInput,
    RowHover,
    StatusLed,
    led_icon,
)


def _page_header(title: str, subtitle: str = "") -> tuple[QLabel, QLabel]:
    title_label = QLabel(title)
    title_label.setObjectName("PageTitle")
    subtitle_label = QLabel(subtitle)
    subtitle_label.setObjectName("PageSubtitle")
    return title_label, subtitle_label


def _storage_text(experiment: Experiment) -> str:
    return "Local only" if experiment.local_only else "Uploaded"


def _card(title: str = "", hint: str = "") -> tuple[QFrame, QVBoxLayout]:
    """A rounded panel with an optional title, like the form sections."""
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(18, 14, 18, 16)
    layout.setSpacing(10)
    if title:
        heading = section_label(title, "CardTitle")
        layout.addWidget(heading)
    if hint:
        note = QLabel(hint)
        note.setObjectName("Hint")
        note.setWordWrap(True)
        layout.addWidget(note)
    return card, layout


def _chip(text: str = "") -> QLabel:
    chip = QLabel(text)
    chip.setObjectName("Chip")
    return chip


def _paradigm_summary(details: ExperimentDetails) -> str:
    if not details.paradigm:
        return "—"
    return f"{len(details.paradigm)} cues · {' / '.join(details.tasks)}"


def _paradigm_text(pairs: tuple[CueTaskPair, ...]) -> str:
    return "\n".join(f"{i}.  {p.cue}  →  {p.task}" for i, p in enumerate(pairs, 1))


def summary_text(report: FormReport) -> tuple[str, str]:
    """Banner kind and text for a form report."""
    n_errors, n_warnings = len(report.errors), len(report.warnings)
    if n_errors:
        names = list(dict.fromkeys(LABELS.get(e.field, e.field) for e in report.errors))
        text = (
            f"{n_errors} problem(s) must be fixed before saving: "
            f"{', '.join(names)} (red fields)."
        )
        if n_warnings:
            text += f" {n_warnings} warning(s) (amber fields) can be kept."
        return "error", text
    if n_warnings:
        return "warning", (
            f"{n_warnings} warning(s): saving is allowed, but please check the "
            "amber fields."
        )
    return "success", "All fields are valid."


# --- Overview -----------------------------------------------------------------


class OverviewPage(QWidget):
    """List of experiments with loading, empty and list states."""

    open_requested = Signal(UUID)
    new_requested = Signal()

    COLUMNS = (
        "Title",
        "Date",
        "Pilot",
        "Layout",
        "Paradigm",
        "Best accuracy",
        "Recordings",
        "Storage",
        "Rev.",
    )

    def __init__(self, controller: ExperimentController) -> None:
        super().__init__()
        self._controller = controller
        self._ids: list[UUID] = []
        self._search_text: list[str] = []

        title, subtitle = _page_header(
            "Experiments", "All sessions, newest first. Synthetic in-memory data."
        )
        self.new_button = QPushButton("+  New Experiment")
        self.new_button.setObjectName("Primary")
        self.new_button.clicked.connect(self.new_requested)
        self.open_button = QPushButton("Open")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self._open_selected)
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Filter by title, pilot, layout or task")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Filter experiments")
        self.search.textChanged.connect(self._apply_filter)
        self.count_label = QLabel()
        self.count_label.setObjectName("Hint")

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)
        header.addWidget(self.open_button)
        header.addWidget(self.new_button)

        self.loading_label = QLabel("Loading experiments…")
        self.loading_label.setObjectName("EmptyState")
        self.loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        empty = QWidget()
        empty_layout = QVBoxLayout(empty)
        empty_layout.addStretch(1)
        self.empty_label = QLabel(
            "No experiments yet.\nCreate the first one to get started."
        )
        self.empty_label.setObjectName("EmptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_button = QPushButton("+  New Experiment")
        empty_button.setObjectName("Primary")
        empty_button.clicked.connect(self.new_requested)
        empty_layout.addWidget(self.empty_label)
        empty_layout.addWidget(empty_button, 0, Qt.AlignmentFlag.AlignCenter)
        empty_layout.addStretch(1)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        header_view = self.table.horizontalHeader()
        header_view.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        header_view.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.cellDoubleClicked.connect(lambda row, _col: self._open_row(row))
        self.table.itemSelectionChanged.connect(
            lambda: self.open_button.setEnabled(bool(self.table.selectedItems()))
        )
        self.table.activated.connect(lambda index: self._open_row(index.row()))
        # Qt on macOS does not emit `activated` for Return/Enter, so handle
        # the keys here for every platform (and consume them: no double open).
        self.table.installEventFilter(self)
        self.row_hover = RowHover(self.table)
        self.no_match_label = QLabel(self.table.viewport())
        self.no_match_label.setObjectName("EmptyState")
        self.no_match_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_match_label.hide()

        self.states = QStackedWidget()
        self.states.addWidget(self.loading_label)
        self.states.addWidget(empty)
        self.states.addWidget(self.table)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 22, 28, 18)
        layout.addLayout(header)
        layout.addSpacing(12)
        tools = QHBoxLayout()
        tools.addWidget(self.search, 1)
        tools.addWidget(self.count_label)
        layout.addLayout(tools)
        layout.addSpacing(8)
        layout.addWidget(self.states, 1)

    @property
    def state(self) -> str:
        """ "loading", "empty" or "list"."""
        return ("loading", "empty", "list")[self.states.currentIndex()]

    def refresh(self) -> None:
        """Show the loading state, then load on the next event loop turn.

        The in-memory store answers at once; a network store would load in
        a worker and call ``_populate`` when done.
        """
        self.states.setCurrentWidget(self.loading_label)
        # With `self` as context, the call is dropped if the page is deleted.
        QTimer.singleShot(0, self, self._populate)

    def _populate(self) -> None:
        experiments = self._controller.list_experiments()
        self._ids = [e.id for e in experiments]
        self._search_text = []
        self.table.setRowCount(len(experiments))
        for row, experiment in enumerate(experiments):
            d = experiment.details
            accuracy = experiment.results.best_accuracy
            values = (
                d.title,
                format_date(d.date),
                d.pilot,
                d.layout or "—",
                _paradigm_summary(d),
                "—" if accuracy is None else f"{accuracy:.3f}",
                str(len(experiment.recordings)),
                _storage_text(experiment),
                str(experiment.revision),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 4 and d.paradigm:
                    item.setToolTip(_paradigm_text(d.paradigm))
                if column == 5 and accuracy is not None:
                    item.setToolTip(repr(accuracy))  # full precision
                if column == 7:
                    item.setData(Qt.ItemDataRole.UserRole, experiment.local_only)
                    item.setIcon(led_icon(storage_color(experiment.local_only)))
                self.table.setItem(row, column, item)
            self._search_text.append(
                " ".join((d.title, d.pilot, d.layout, *d.tasks, *d.cues)).lower()
            )
        self.states.setCurrentIndex(2 if experiments else 1)
        self.open_button.setEnabled(False)
        self._apply_filter()

    def apply_theme(self) -> None:
        """Re-draw the storage lights in the new theme's colours."""
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 7)
            if item is not None:
                local = bool(item.data(Qt.ItemDataRole.UserRole))
                item.setIcon(led_icon(storage_color(local)))

    def _apply_filter(self) -> None:
        needle = self.search.text().strip().lower()
        shown = 0
        for row, text in enumerate(self._search_text):
            hidden = bool(needle) and needle not in text
            self.table.setRowHidden(row, hidden)
            shown += not hidden
        # A hidden row must not stay selected: "Open" would open something
        # the user can no longer see.
        selected = self.table.selectionModel().selectedRows()
        if selected and self.table.isRowHidden(selected[0].row()):
            self.table.clearSelection()
        total = len(self._search_text)
        self.count_label.setText(
            f"{total} experiment(s)" if shown == total else f"{shown} of {total} shown"
        )
        # An empty filtered list says why, instead of looking like no data.
        no_match = total > 0 and shown == 0
        if no_match:
            self.no_match_label.setText(
                f"No experiment matches “{self.search.text().strip()}”.\n"
                "Clear the filter to see all experiments."
            )
            self.no_match_label.setGeometry(self.table.viewport().rect())
        self.no_match_label.setVisible(no_match)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().resizeEvent(event)
        self.no_match_label.setGeometry(self.table.viewport().rect())

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if (
            watched is self.table
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            self._open_selected()
            return True
        return super().eventFilter(watched, event)

    def _open_selected(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self._open_row(rows[0].row())

    def _open_row(self, row: int) -> None:
        if 0 <= row < len(self._ids):
            self.open_requested.emit(self._ids[row])


# --- Editor (new and edit) ----------------------------------------------------


class EditorPage(QWidget):
    """Create a new experiment or edit the configuration of an existing one."""

    saved = Signal(object)  # SaveOutcome with an experiment
    cancelled = Signal()

    def __init__(self, controller: ExperimentController) -> None:
        super().__init__()
        self._controller = controller
        self._editing: UUID | None = None
        self._loaded: ExperimentDetails | None = None
        """The configuration the edit form was opened with (stale-edit check)."""
        self._submitted = False

        self.back_button = QPushButton("←  Back")
        self.back_button.setObjectName("Ghost")
        self.back_button.clicked.connect(self.cancelled)
        self.title_label, self.subtitle_label = _page_header("New Experiment")
        hint = QLabel("Fields marked * are required.")
        hint.setObjectName("RequiredHint")

        self.banner = Banner()
        self.form = ExperimentForm(
            controller.known_pilots(),
            known_layouts=controller.known_layouts,
            remember_layout=controller.remember_layout,
        )
        self.form.changed.connect(self._live_check)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll = scroll
        container = QWidget()
        self._form_layout = QVBoxLayout(container)
        self._form_layout.setContentsMargins(0, 0, 8, 0)
        self._form_layout.addWidget(self.form)
        scroll.setWidget(container)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancelled)
        self.submit_button = QPushButton("Create experiment")
        self.submit_button.setObjectName("Primary")
        self.submit_button.setDefault(True)
        self.submit_button.clicked.connect(self.submit)
        footer = QHBoxLayout()
        footer.addWidget(hint)
        footer.addStretch(1)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.submit_button)

        top = QHBoxLayout()
        top.addWidget(self.back_button)
        top.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 14, 28, 16)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addWidget(self.title_label)
        layout.addWidget(self.subtitle_label)
        layout.addWidget(self.banner)
        layout.addWidget(scroll, 1)
        layout.addLayout(footer)

    @property
    def editing(self) -> UUID | None:
        """Id of the experiment being edited, or None for a new one."""
        return self._editing

    def start_new(self) -> None:
        self._editing = None
        self._loaded = None
        self._reset_form()
        self.title_label.setText("New Experiment")
        self.subtitle_label.setText("Stored locally first; nothing is uploaded.")
        self.submit_button.setText("Create experiment")

    def start_edit(self, experiment: Experiment) -> None:
        self._editing = experiment.id
        self._loaded = experiment.details
        self._reset_form()
        self.form.set_details(experiment.details)
        self.title_label.setText("Edit configuration")
        self.subtitle_label.setText(
            f"{experiment.details.title} · saving creates revision "
            f"{experiment.revision + 1}"
        )
        self.submit_button.setText("Save changes")
        self._live_check()

    def submit(self) -> SaveOutcome:
        self._submitted = True
        self.form.reveal_all()
        raw = self.form.raw()
        if self._editing is None:
            outcome = self._controller.create(raw)
        else:
            outcome = self._controller.edit_details(self._editing, raw, self._loaded)
        self.form.show_report(outcome.report)
        if outcome.failure:
            self.banner.show_message("error", f"Not saved: {outcome.failure}")
        elif outcome.experiment is None:
            self.banner.show_message(*summary_text(outcome.report))
            first = self.form.focus_first_error()
            if first is not None:
                self._scroll.ensureWidgetVisible(first)
        else:
            self.saved.emit(outcome)
        return outcome

    def _reset_form(self) -> None:
        # A fresh form is simpler and safer than clearing every widget.
        old = self.form
        self.form = ExperimentForm(
            self._controller.known_pilots(),
            known_layouts=self._controller.known_layouts,
            remember_layout=self._controller.remember_layout,
        )
        self.form.changed.connect(self._live_check)
        self._form_layout.replaceWidget(old, self.form)
        # Hide and detach at once; deleteLater only runs on the next loop turn.
        old.hide()
        old.setParent(None)
        old.deleteLater()
        self._submitted = False
        self.banner.clear_message()

    def _live_check(self) -> None:
        report = self._controller.check(self.form.raw())
        self.form.show_report(report)
        if self._submitted:
            self.banner.show_message(*summary_text(report))


# --- Details ------------------------------------------------------------------


def _value_text(key: str, value: object) -> tuple[str, str]:
    """Display text and the text to show when the value is missing."""
    if key == "bad_electrodes":
        if value is None:
            return "", "Not recorded"
        assert isinstance(value, tuple)
        return (join_list(value) if value else "None (checked)"), ""
    if key == "paradigm":
        assert isinstance(value, tuple)
        return _paradigm_text(value), "Not configured"
    if value is None and key in IMPEDANCE_FIELDS:
        return "", "Not measured"
    if value is None or value == "":
        return "", "Not set"
    if isinstance(value, float):
        return number_text(value), ""
    if isinstance(value, bool):
        return ("Yes" if value else "No"), ""
    if isinstance(value, dt.date):
        return format_date(value), ""
    if isinstance(value, tuple):
        return join_list(value), "Not set"
    return str(value), ""


class _ValueGrid(QFrame):
    """Read-only "label: value" rows in a card."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 16)
        heading = section_label(title, "CardTitle")
        outer.addWidget(heading)
        self._grid = QGridLayout()
        self._grid.setColumnMinimumWidth(0, 150)
        self._grid.setColumnStretch(1, 1)
        self._grid.setVerticalSpacing(8)
        self._grid.setHorizontalSpacing(14)
        outer.addLayout(self._grid)
        self.values: dict[str, QLabel] = {}

    def add_row(self, key: str, label: str) -> None:
        row = self._grid.rowCount()
        name = QLabel(label)
        name.setObjectName("FieldLabel")
        value = QLabel()
        value.setObjectName("ValueLabel")
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._grid.addWidget(name, row, 0, Qt.AlignmentFlag.AlignTop)
        self._grid.addWidget(value, row, 1)
        self.values[key] = value

    def set_value(self, key: str, text: str, missing: str = "Not set") -> None:
        label = self.values[key]
        label.setText(text or missing)
        label.setProperty("empty", "false" if text else "true")
        refresh_style(label)  # re-apply the "empty" style


CONFIG_SECTIONS = {
    "General": ("title", "date", "pilot", "experimenter"),
    "Session": ("purpose", "tiredness", "substances", "notes"),
    "Electrode setup": (
        "layout",
        "ref_impedance",
        "ref_impedance_2",
        "best_impedance",
        "worst_impedance",
        "bad_electrodes",
    ),
    "Paradigm": (
        "paradigm",
        "timings",
        "sequence_length",
        "total_runs",
        "total_trials",
    ),
    "Options": ("play_game", "upload_to_storage"),
}


def _input_of(widget: QWidget) -> QWidget:
    """The widget that shows the red frame (the text field of a number input)."""
    return widget.line_edit if isinstance(widget, OptionalNumberInput) else widget


RECORDINGS_TAB = 2
RESULT_INT_FIELDS = ("number_of_epochs",)
RESULT_FLOAT_FIELDS = METRIC_FIELDS


class DetailsPage(QWidget):
    back_requested = Signal()
    edit_requested = Signal(UUID)
    live_requested = Signal(UUID)

    def __init__(self, controller: ExperimentController) -> None:
        super().__init__()
        self._controller = controller
        self._experiment: Experiment | None = None

        self.back_button = QPushButton("←  Experiments")
        self.back_button.setObjectName("Ghost")
        self.back_button.clicked.connect(self.back_requested)
        self.edit_button = QPushButton("Edit configuration")
        self.edit_button.clicked.connect(self._edit)
        self.live_button = QPushButton("▶  Open live session")
        self.live_button.setObjectName("Primary")
        self.live_button.setToolTip(
            "Simulated live signal for this experiment; recordings are attached here."
        )
        self.live_button.clicked.connect(self._open_live)
        self.title_label, _ = _page_header("")
        self.banner = Banner()

        top = QHBoxLayout()
        top.addWidget(self.back_button)
        top.addStretch(1)
        top.addWidget(self.edit_button)
        top.addWidget(self.live_button)

        self.storage_led = StatusLed()
        self.chips = {key: _chip() for key in ("pilot", "date", "layout", "revision")}
        self.storage_label = QLabel()
        self.storage_label.setObjectName("Hint")
        meta = QHBoxLayout()
        meta.setSpacing(8)
        for chip in self.chips.values():
            meta.addWidget(chip)
        meta.addSpacing(6)
        meta.addWidget(self.storage_led)
        meta.addWidget(self.storage_label)
        meta.addStretch(1)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._build_configuration_tab(), "Configuration")
        self.tabs.addTab(self._build_results_tab(), "Results")
        self.tabs.addTab(self._build_recordings_tab(), "Recordings")
        self.tabs.addTab(self._build_comments_tab(), "Comments")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 14, 28, 16)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addWidget(self.title_label)
        layout.addLayout(meta)
        layout.addWidget(self.banner)
        layout.addWidget(self.tabs, 1)

    # --- tabs -------------------------------------------------------------------

    def _build_configuration_tab(self) -> QWidget:
        self.warning_banner = Banner()
        self.config_grids: dict[str, _ValueGrid] = {}
        columns = QHBoxLayout()
        columns.setSpacing(16)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(16)
        right.setSpacing(16)
        for title, keys in CONFIG_SECTIONS.items():
            grid = _ValueGrid(title)
            for key in keys:
                grid.add_row(key, LABELS[key])
            self.config_grids[title] = grid
            (left if title in ("General", "Session", "Options") else right).addWidget(
                grid
            )
        self.record_grid = _ValueGrid("Record")
        for key, label in (
            ("id", "Id"),
            ("revision", "Revision"),
            ("created_at", "Created"),
            ("updated_at", "Last changed"),
            ("storage", "Storage"),
        ):
            self.record_grid.add_row(key, label)
        left.addWidget(self.record_grid)
        left.addStretch(1)
        right.addStretch(1)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        return self._scrolling(self.warning_banner, columns)

    def _build_results_tab(self) -> QWidget:
        box, box_layout = _card(
            "Training results",
            "Filled in after the session. Empty means not recorded; 0 is a value.",
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        box_layout.addLayout(grid)
        grid.setColumnMinimumWidth(0, 150)
        grid.setColumnStretch(1, 1)
        self.result_inputs: dict[str, QWidget] = {}
        self.result_messages: dict[str, FieldMessage] = {}
        names = (*RESULT_INT_FIELDS, *RESULT_FLOAT_FIELDS, "general_assessment")
        for row, name in enumerate(names):
            widget: QWidget
            if name in RESULT_INT_FIELDS:
                widget = OptionalNumberInput()
            elif name == "general_assessment":
                widget = QPlainTextEdit()
                widget.setFixedHeight(90)
                widget.setTabChangesFocus(True)
            else:
                widget = QLineEdit()
                widget.setPlaceholderText("Not recorded  ·  fraction 0–1, e.g. 0.63")
            widget.setAccessibleName(LABELS[name])
            label = QLabel(LABELS[name])
            label.setObjectName("FieldLabel")
            message = FieldMessage()
            grid.addWidget(label, row * 2, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(widget, row * 2, 1)
            grid.addWidget(message, row * 2 + 1, 1)
            self.result_inputs[name] = widget
            self.result_messages[name] = message
        self.save_results_button = QPushButton("Save results")
        self.save_results_button.setObjectName("Primary")
        self.save_results_button.clicked.connect(self.save_results)
        self.results_banner = Banner()
        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(self.save_results_button)
        box_layout.addLayout(footer)
        content = QVBoxLayout()
        content.addWidget(box)
        content.addStretch(1)
        return self._scrolling(self.results_banner, content)

    def _build_recordings_tab(self) -> QWidget:
        self.recordings_table = QTableWidget(0, 7)
        self.recordings_table.setHorizontalHeaderLabels(
            [
                "Recording",
                "Started",
                "Duration (s)",
                "Rate (Hz)",
                "Channels",
                "Samples",
                "Status",
            ]
        )
        self.recordings_table.verticalHeader().setVisible(False)
        self.recordings_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.recordings_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.recordings_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        recordings_header = self.recordings_table.horizontalHeader()
        recordings_header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.recordings_hover = RowHover(self.recordings_table)
        recordings_header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        recordings_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.recordings_table.itemSelectionChanged.connect(self._show_selected_samples)
        self.no_recordings = QLabel(
            "No recordings yet. Open the live session to make a simulated recording."
        )
        self.no_recordings.setObjectName("PageSubtitle")
        open_live = QPushButton("▶  Open live session")
        open_live.setObjectName("Primary")
        open_live.clicked.connect(self._open_live)
        recordings, recordings_layout = _card(
            "Recordings",
            "Simulated recordings made in the live session. Their samples are kept "
            "in memory for this run; the experiment stores the metadata.",
        )
        recordings_layout.addWidget(self.no_recordings)
        recordings_layout.addWidget(self.recordings_table)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(open_live)
        recordings_layout.addLayout(row)
        signal, signal_layout = _card("Recorded signal")
        self.samples_note = QLabel()
        self.samples_note.setObjectName("Hint")
        self.samples_note.setWordWrap(True)
        self.recording_view = WaveformView()
        self.recording_view.setMinimumHeight(260)
        signal_layout.addWidget(self.samples_note)
        signal_layout.addWidget(self.recording_view, 1)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(16)
        layout.addWidget(recordings)
        layout.addWidget(signal, 1)
        return page

    def _build_comments_tab(self) -> QWidget:
        self.comment_list = QListWidget()
        self.comment_list.setWordWrap(True)
        self.comment_author = QLineEdit()
        self.comment_author.setPlaceholderText("Author")
        self.comment_text = QLineEdit()
        self.comment_text.setPlaceholderText("Write a comment")
        self.comment_text.returnPressed.connect(self.add_comment)
        add = QPushButton("Add comment")
        add.clicked.connect(self.add_comment)
        self.comment_message = FieldMessage()
        row = QHBoxLayout()
        row.addWidget(self.comment_author, 1)
        row.addWidget(self.comment_text, 3)
        row.addWidget(add)
        add.setObjectName("Primary")
        card, card_layout = _card("Comments")
        card_layout.addWidget(self.comment_list, 1)
        card_layout.addLayout(row)
        card_layout.addWidget(self.comment_message)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.addWidget(card, 1)
        return page

    @staticmethod
    def _scrolling(banner: Banner, content: QHBoxLayout | QVBoxLayout) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 12, 8, 8)
        layout.setSpacing(12)
        layout.addWidget(banner)
        layout.addLayout(content)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        return scroll

    # --- showing an experiment --------------------------------------------------

    @property
    def experiment(self) -> Experiment | None:
        return self._experiment

    def show_experiment(
        self, experiment: Experiment, note: str = "", note_kind: str = "success"
    ) -> None:
        self._experiment = experiment
        d = experiment.details
        self.title_label.setText(d.title)
        self.chips["pilot"].setText(f"Pilot  {d.pilot}")
        self.chips["date"].setText(format_date(d.date))
        self.chips["layout"].setText(d.layout or "No layout")
        self.chips["revision"].setText(f"Revision {experiment.revision}")
        self._show_storage(experiment)
        if note:
            self.banner.show_message(note_kind, note)
        else:
            self.banner.clear_message()

        for title, keys in CONFIG_SECTIONS.items():
            grid = self.config_grids[title]
            for key in keys:
                text, missing = _value_text(key, getattr(d, key))
                if key == "tiredness":
                    text = f"{d.tiredness} / 10"
                grid.set_value(key, text, missing)
        self.record_grid.set_value("id", str(experiment.id))
        self.record_grid.set_value("revision", str(experiment.revision))
        self.record_grid.set_value(
            "created_at", f"{experiment.created_at:%d-%m-%Y %H:%M}"
        )
        self.record_grid.set_value(
            "updated_at", f"{experiment.updated_at:%d-%m-%Y %H:%M}"
        )
        self.record_grid.set_value("storage", _storage_text(experiment))

        warnings = check_warnings(d)
        if warnings:
            lines = "\n".join(f"{LABELS[w.field]}: {w.message}" for w in warnings)
            self.warning_banner.show_message("warning", lines)
        else:
            self.warning_banner.clear_message()

        self._show_results(experiment)
        self._show_recordings(experiment)
        self._show_comments(experiment)

    def _show_storage(self, experiment: Experiment) -> None:
        text = (
            "Local only — not uploaded yet"
            if experiment.local_only
            else "Uploaded to storage"
        )
        self.storage_label.setText(text)
        self.storage_led.set_state(storage_color(experiment.local_only), text)

    def apply_theme(self) -> None:
        self.recording_view.apply_theme()
        self.recording_view.redraw()
        if self._experiment is not None:
            self._show_storage(self._experiment)
            self._show_recordings(self._experiment)  # status colours

    def _show_results(self, experiment: Experiment) -> None:
        results = experiment.results
        for name, widget in self.result_inputs.items():
            value = getattr(results, name)
            if isinstance(widget, OptionalNumberInput):
                widget.set_optional(value)
            elif isinstance(widget, QPlainTextEdit):
                widget.setPlainText(value)
            elif isinstance(widget, QLineEdit):
                widget.setText(number_text(value))  # exact, no rounding
            self.result_messages[name].show_issues(())
            set_validation_state(_input_of(widget), "")
        self.results_banner.clear_message()

    def _show_recordings(self, experiment: Experiment) -> None:
        recordings = experiment.recordings
        self.recordings_table.setRowCount(len(recordings))
        for row, r in enumerate(recordings):
            values = (
                r.file_name,
                f"{r.started_at:%d-%m-%Y %H:%M}",
                f"{r.duration_s:g}",
                f"{r.sample_rate_hz:g}",
                str(r.channel_count),
            )
            for column, value in enumerate(values):
                self.recordings_table.setItem(row, column, QTableWidgetItem(value))
            theme = current_theme()
            stored = self._controller.samples.get(r.id)
            available = "in memory" if stored is not None else "not loaded"
            item = QTableWidgetItem(available)
            item.setData(Qt.ItemDataRole.UserRole, str(r.id))
            if stored is None:
                item.setForeground(QColor(theme.text_faint))
                item.setToolTip(
                    "Only the metadata is stored; samples are not in memory."
                )
            self.recordings_table.setItem(row, 5, item)
            partial = is_partial_label(r.file_name)
            status = QTableWidgetItem(
                "Partial · source stopped" if partial else "Complete"
            )
            status.setForeground(QColor(theme.warning if partial else theme.text_muted))
            if partial:
                status.setToolTip(
                    "The recording ended early because the signal source stopped; "
                    "it was attached on request and holds the samples up to the stop."
                )
            self.recordings_table.setItem(row, 6, status)
        self.recordings_table.setVisible(bool(recordings))
        self.no_recordings.setVisible(not recordings)
        # As tall as its rows (up to five), so the signal below gets the space.
        header = self.recordings_table.horizontalHeader().sizeHint().height()
        rows = self.recordings_table.verticalHeader().defaultSectionSize()
        self.recordings_table.setFixedHeight(
            header + rows * min(5, len(recordings)) + 4
        )
        if recordings:
            self.recordings_table.selectRow(len(recordings) - 1)  # newest
        self._show_selected_samples()

    def _show_selected_samples(self) -> None:
        experiment = self._experiment
        rows = self.recordings_table.selectionModel().selectedRows()
        if experiment is None or not rows or not experiment.recordings:
            self.recording_view.show_static((), 250.0, np.zeros((0, 0)))
            self.samples_note.setText("Select a recording to see its samples.")
            return
        recording = experiment.recordings[rows[0].row()]
        stored = self._controller.samples.get(recording.id)
        if stored is None:
            self.recording_view.show_static((), 250.0, np.zeros((0, 0)))
            self.samples_note.setText(
                f"{recording.file_name}: only the metadata is stored. Its samples "
                "are not in memory (sample data, or recorded in an earlier run)."
            )
            return
        self.recording_view.show_static(
            stored.labels, stored.sample_rate_hz, stored.samples
        )
        self.samples_note.setText(
            f"{recording.file_name} · {stored.samples.shape[1]} samples × "
            f"{len(stored.labels)} ch · synthetic, arbitrary units · drag to pan"
        )

    def _show_comments(self, experiment: Experiment) -> None:
        self.comment_list.clear()
        for c in experiment.comments:
            self.comment_list.addItem(
                f"{c.author} · {c.created_at:%d-%m-%Y %H:%M}\n{c.text}"
            )
        if not experiment.comments:
            self.comment_list.addItem("No comments yet.")

    # --- actions ----------------------------------------------------------------

    def raw_results(self) -> RawResults:
        values: dict[str, str] = {}
        for name, widget in self.result_inputs.items():
            if isinstance(widget, OptionalNumberInput):
                values[name] = widget.text_value()
            elif isinstance(widget, QPlainTextEdit):
                values[name] = widget.toPlainText()
            elif isinstance(widget, QLineEdit):
                values[name] = widget.text()
        return RawResults(**values)

    def save_results(self) -> None:
        if self._experiment is None:
            return
        outcome = self._controller.edit_results(self._experiment.id, self.raw_results())
        self._show_field_errors(outcome.errors)
        if outcome.errors:
            self.results_banner.show_message(
                "error", f"{len(outcome.errors)} problem(s): results not saved."
            )
        elif outcome.failure:
            self.results_banner.show_message("error", f"Not saved: {outcome.failure}")
        elif outcome.unchanged:
            self.results_banner.show_message("success", "No changes to save.")
        elif outcome.experiment is not None:
            self.show_experiment(outcome.experiment)
            self.tabs.setCurrentIndex(1)
            self.results_banner.show_message(
                "success", f"Results saved (revision {outcome.experiment.revision})."
            )

    def _show_field_errors(self, errors: tuple[FieldError, ...]) -> None:
        for name, widget in self.result_inputs.items():
            issues = tuple(e for e in errors if e.field == name)
            self.result_messages[name].show_issues(issues)
            set_validation_state(_input_of(widget), "error" if issues else "")

    def add_comment(self) -> None:
        if self._experiment is None:
            return
        outcome = self._controller.add_comment(
            self._experiment.id, self.comment_author.text(), self.comment_text.text()
        )
        self.comment_message.show_issues(outcome.errors)
        if outcome.failure:
            self.comment_message.show_issues((FieldError("comment", outcome.failure),))
        if outcome.experiment is not None:
            self.comment_text.clear()
            self.show_experiment(outcome.experiment)
            self.tabs.setCurrentIndex(3)

    def _edit(self) -> None:
        if self._experiment is not None:
            self.edit_requested.emit(self._experiment.id)

    def _open_live(self) -> None:
        if self._experiment is not None:
            self.live_requested.emit(self._experiment.id)

    def release(self) -> None:
        """Nothing runs on this page any more; kept for symmetric shutdown."""


__all__ = ["DetailsPage", "EditorPage", "OverviewPage"]
