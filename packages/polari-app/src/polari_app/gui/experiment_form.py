"""The experiment configuration form, used for "New Experiment" and "Edit".

The form only collects input and shows a ``FormReport``. It never decides
itself whether a value is valid: that is the job of
``polari_app.experiment.validation``.
"""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from polari_app.experiment.models import ExperimentDetails, RawExperiment
from polari_app.experiment.validation import (
    BOOL_FIELDS,
    COUNT_FIELDS,
    IMPEDANCE_FIELDS,
    LABELS,
    REQUIRED_FIELDS,
    FormReport,
    bad_electrodes_text,
    format_date,
    normalize_date_text,
    number_text,
)
from polari_app.experiment.vocabulary import (
    KNOWN_LAYOUTS,
    find_layout,
    normalize_layout_name,
)
from polari_app.gui.cue_task_editor import CueTaskEditor
from polari_app.gui.layout_picker import LayoutPicker
from polari_app.gui.style import section_label, set_validation_state
from polari_app.gui.widgets import (
    BadElectrodesInput,
    DateInput,
    FieldMessage,
    OptionalNumberInput,
    TirednessInput,
)

TEXT_FIELDS = (
    "title",
    "pilot",
    "experimenter",
    "substances",
    *IMPEDANCE_FIELDS,
    "timings",
)
PLAIN_TEXT_FIELDS = ("purpose", "notes")
SPIN_FIELDS = COUNT_FIELDS
CHECK_FIELDS = BOOL_FIELDS

PLACEHOLDERS = {
    "title": "e.g. MI training 3",
    "pilot": "p + digits, e.g. p3 or p18",
    "experimenter": "Optional",
    "substances": "Optional, e.g. 1 cup of coffee",
    "timings": "Optional, e.g. 5  or  1, 3, 3",
    "purpose": "What is this experiment for?",
    "notes": "Optional notes",
}
NUMBER_PLACEHOLDER = "Not measured  ·  e.g. 2.93"
HELP = {
    "pilot": "Lowercase 'p' followed by digits, as in Notion (p3, p18). "
    "p03 and p3 are different ids. Used in folder names.",
    "ref_impedance_2": "Second reference impedance from Notion. The full "
    "property name is cut off there ('Ref Impedance ...'); to be confirmed.",
    "worst_impedance": "Must not be lower than Best Impedance.",
    "timings": "Stored exactly as typed: the format and unit of Timings are "
    "not defined yet.",
    "upload_to_storage": "Records the intent only. This MVP does not upload.",
    "play_game": "Records the intent only.",
    "tiredness": "Required. Type 0–10 or move the slider; 0 is only saved if "
    "you choose it.",
    "layout": "Search the known layouts or create a new name.",
}
SECTION_HINTS = {
    "General": "Who, what and when.",
    "Session": "The pilot's state at the start.",
    "Electrode setup": "Impedances as measured; leave empty if not measured.",
    "Paradigm": "Each cue shown to the pilot and the task it means, in order.",
    "Options": "",
}
SINGLE_COLUMN_BELOW = 1060
"""Form width (px) below which the two columns are stacked."""
WIDE_FIELDS = ("paradigm",)
"""Fields that use the full card width, with the card title as their label."""


@dataclass
class _Field:
    widget: QWidget
    """The widget that turns red or amber."""
    message: FieldMessage


class ExperimentForm(QWidget):
    """Sectioned form. Emits ``changed`` whenever any input changes."""

    changed = Signal()

    def __init__(
        self,
        known_pilots: list[str] | None = None,
        parent: QWidget | None = None,
        known_layouts: Callable[[], list[str]] | None = None,
        remember_layout: Callable[[str], str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._local_layouts = list(KNOWN_LAYOUTS)
        self._fields: dict[str, _Field] = {}
        self._section_fields: dict[str, list[str]] = {}
        self._touched: set[str] = set()
        self._show_all = False

        self.line_edits: dict[str, QLineEdit] = {}
        for name in TEXT_FIELDS:
            edit = QLineEdit()
            edit.setPlaceholderText(PLACEHOLDERS.get(name, NUMBER_PLACEHOLDER))
            edit.setAccessibleName(LABELS[name])
            edit.textChanged.connect(self.changed)
            edit.editingFinished.connect(lambda n=name: self._touch(n))
            self.line_edits[name] = edit
        self.line_edits["title"].setMaxLength(200)
        self.set_known_pilots(known_pilots or [])

        self.text_edits: dict[str, QPlainTextEdit] = {}
        for name in PLAIN_TEXT_FIELDS:
            edit = QPlainTextEdit()
            edit.setPlaceholderText(PLACEHOLDERS[name])
            edit.setAccessibleName(LABELS[name])
            edit.setFixedHeight(72)
            edit.setTabChangesFocus(True)
            edit.textChanged.connect(lambda n=name: self._touch(n))
            self.text_edits[name] = edit

        self.date_input = DateInput()
        self.date_input.edited.connect(lambda: self._touch("date"))
        self.date_input.line_edit.textChanged.connect(self.changed)

        # Slider + number field with one shared value (the field's text). The
        # slider always has a position, so only a user action (or a stored
        # value) counts as a choice; until then the form sends "".
        self.tiredness_input = TirednessInput()
        self.tiredness = self.tiredness_input.slider
        self.tiredness_input.changed.connect(lambda: self._touch("tiredness"))

        self.layout_picker = LayoutPicker(
            known_layouts or (lambda: list(self._local_layouts)),
            remember_layout or self._remember_layout_locally,
        )
        self.layout_picker.changed.connect(lambda: self._touch("layout"))

        self.bad_electrodes = BadElectrodesInput()
        self.bad_electrodes.line_edit.textChanged.connect(self.changed)
        self.bad_electrodes.edited.connect(lambda: self._touch("bad_electrodes"))

        self.paradigm_editor = CueTaskEditor()
        self.paradigm_editor.changed.connect(lambda: self._touch("paradigm"))

        self.spin_boxes: dict[str, OptionalNumberInput] = {}
        for name in SPIN_FIELDS:
            spin = OptionalNumberInput()
            spin.setAccessibleName(LABELS[name])
            spin.changed.connect(self.changed)
            spin.edited.connect(lambda n=name: self._touch(n))
            self.spin_boxes[name] = spin

        self.check_boxes: dict[str, QCheckBox] = {}
        for name in CHECK_FIELDS:
            box = QCheckBox(LABELS[name])
            box.toggled.connect(lambda _c, n=name: self._touch(n))
            self.check_boxes[name] = box

        self._build_layout()

    # --- layout -----------------------------------------------------------------

    def _build_layout(self) -> None:
        general = self._section(
            "General",
            [
                ("title", self.line_edits["title"]),
                ("date", self.date_input),
                ("pilot", self.line_edits["pilot"]),
                ("experimenter", self.line_edits["experimenter"]),
            ],
        )
        session = self._section(
            "Session",
            [
                ("purpose", self.text_edits["purpose"]),
                ("tiredness", self.tiredness_input),
                ("substances", self.line_edits["substances"]),
                ("notes", self.text_edits["notes"]),
            ],
        )
        setup = self._section(
            "Electrode setup",
            [
                ("layout", self.layout_picker),
                *[(name, self.line_edits[name]) for name in IMPEDANCE_FIELDS],
                ("bad_electrodes", self.bad_electrodes),
            ],
        )
        paradigm = self._section(
            "Paradigm",
            [
                ("paradigm", self.paradigm_editor),
                ("timings", self.line_edits["timings"]),
                ("sequence_length", self.spin_boxes["sequence_length"]),
                ("total_runs", self.spin_boxes["total_runs"]),
                ("total_trials", self.spin_boxes["total_trials"]),
            ],
        )
        options = self._section(
            "Options",
            [(name, self.check_boxes[name]) for name in CHECK_FIELDS],
            checkboxes=True,
        )
        # Highlight the inputs, not the wrapper widgets.
        self._fields["tiredness"].widget = self.tiredness_input.number
        self._fields["layout"].widget = self.layout_picker.button
        for name in SPIN_FIELDS:
            self._fields[name].widget = self.spin_boxes[name].line_edit
        self._fields["date"].widget = self.date_input.line_edit
        self._fields["bad_electrodes"].widget = self.bad_electrodes.line_edit
        self._fields["paradigm"].widget = self.paradigm_editor.table

        left = QVBoxLayout()
        left.setSpacing(16)
        left.addWidget(general)
        left.addWidget(session)
        left.addWidget(options)
        left.addStretch(1)
        right = QVBoxLayout()
        right.setSpacing(16)
        right.addWidget(paradigm)
        right.addWidget(setup)
        right.addStretch(1)
        # Two columns on wide windows, one column on narrow ones (see resizeEvent).
        self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self._columns.setContentsMargins(0, 0, 0, 0)
        self._columns.setSpacing(16)
        self._columns.addLayout(left, 1)
        self._columns.addLayout(right, 1)
        self._left, self._right = left, right

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt override)
        narrow = event.size().width() < SINGLE_COLUMN_BELOW
        direction = (
            QBoxLayout.Direction.TopToBottom
            if narrow
            else QBoxLayout.Direction.LeftToRight
        )
        if self._columns.direction() != direction:
            self._columns.setDirection(direction)
            # Stretch at the end of a column only makes sense side by side.
            for column in (self._left, self._right):
                last = column.itemAt(column.count() - 1)
                if last is not None and last.spacerItem() is not None:
                    column.setStretch(column.count() - 1, 0 if narrow else 1)
            self._columns.invalidate()
            self.updateGeometry()  # the minimum height changes with the direction
        super().resizeEvent(event)

    @property
    def single_column(self) -> bool:
        return self._columns.direction() == QBoxLayout.Direction.TopToBottom

    def _section(
        self,
        title: str,
        rows: list[tuple[str, QWidget]],
        checkboxes: bool = False,
    ) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(18, 14, 18, 16)
        outer.setSpacing(10)
        heading = section_label(title, "CardTitle")
        outer.addWidget(heading)
        if SECTION_HINTS.get(title):
            hint = QLabel(SECTION_HINTS[title])
            hint.setObjectName("Hint")
            outer.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        grid.setColumnMinimumWidth(0, 128)
        grid.setColumnStretch(1, 1)
        self._section_fields[title] = [name for name, _widget in rows]
        for index, (name, widget) in enumerate(rows):
            message = FieldMessage()
            wide = checkboxes or name in WIDE_FIELDS
            if not wide:
                required = name in REQUIRED_FIELDS
                label = QLabel(LABELS[name] + (" *" if required else ""))
                label.setObjectName("RequiredLabel" if required else "FieldLabel")
                label.setBuddy(widget)
                label.setAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
                )
                label.setContentsMargins(0, 7, 0, 0)
                grid.addWidget(label, index * 2, 0)
            if name in HELP:
                widget.setToolTip(HELP[name])
            column, span = (0, 2) if wide else (1, 1)
            grid.addWidget(widget, index * 2, column, 1, span)
            grid.addWidget(message, index * 2 + 1, column, 1, span)
            self._fields[name] = _Field(widget, message)
        outer.addLayout(grid)
        return card

    # --- reading and writing ----------------------------------------------------

    def raw(self) -> RawExperiment:
        """The current input, ready for ``validate``/``assess``."""
        text = {name: edit.text() for name, edit in self.line_edits.items()}
        plain = {name: edit.toPlainText() for name, edit in self.text_edits.items()}
        spins = {name: spin.text_value() for name, spin in self.spin_boxes.items()}
        return RawExperiment(
            **text,
            **plain,
            **spins,
            # Same typing aid as on focus-out, so a submit right after typing
            # "23122024" gives the same result.
            date=normalize_date_text(self.date_input.text()),
            tiredness=self.tiredness_input.text(),
            layout=self.layout_picker.value(),
            bad_electrodes=self.bad_electrodes.text(),
            paradigm=self.paradigm_editor.rows(),
            play_game=self.check_boxes["play_game"].isChecked(),
            upload_to_storage=self.check_boxes["upload_to_storage"].isChecked(),
        )

    def set_details(self, details: ExperimentDetails) -> None:
        """Fill the form with stored values (for editing)."""
        for name, edit in self.line_edits.items():
            value = getattr(details, name)
            edit.setText(number_text(value) if not isinstance(value, str) else value)
        for name, edit in self.text_edits.items():
            edit.setPlainText(getattr(details, name))
        for name, spin in self.spin_boxes.items():
            spin.set_optional(getattr(details, name))
        for name, box in self.check_boxes.items():
            box.setChecked(getattr(details, name))
        self.date_input.set_text(format_date(details.date))
        self.tiredness_input.set_value(details.tiredness)  # a stored value is a choice
        self.layout_picker.set_value(details.layout)
        self.bad_electrodes.set_text(bad_electrodes_text(details.bad_electrodes))
        self.paradigm_editor.set_rows(
            tuple((pair.cue, pair.task) for pair in details.paradigm)
        )
        self._touched = set(self._fields)  # stored values are shown as they are

    def set_known_pilots(self, pilots: list[str]) -> None:
        completer = QCompleter(pilots, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.line_edits["pilot"].setCompleter(completer)

    # --- validation display -----------------------------------------------------

    def reveal_all(self) -> None:
        """Show problems for every field, also untouched ones (after submit)."""
        self._show_all = True

    def show_report(self, report: FormReport) -> None:
        for name, field in self._fields.items():
            visible = self._show_all or name in self._touched
            issues = report.issues_for(name) if visible else ()
            field.message.show_issues(issues)
            state = field.message.severity if issues else ""
            set_validation_state(field.widget, state)
            # Screen readers announce the problem together with the field.
            field.widget.setAccessibleDescription(field.message.text())

    def focus_first_error(self) -> QWidget | None:
        """Move keyboard focus to the first field shown in red, in form order."""
        for name in self._fields_in_form_order():
            field = self._fields[name]
            if field.message.severity == "error":
                target = field.widget
                if name == "paradigm" and self.paradigm_editor.rows():
                    target = self.paradigm_editor.table.cellWidget(0, 0) or target
                target.setFocus(Qt.FocusReason.OtherFocusReason)
                return field.widget
        return None

    def _fields_in_form_order(self) -> list[str]:
        """Left column top to bottom (General, Session, Options), then right."""
        left_sections = ("General", "Session", "Options")
        order = [n for s in left_sections for n in self._section_fields[s]]
        order += [
            n for s in ("Paradigm", "Electrode setup") for n in self._section_fields[s]
        ]
        return order

    @property
    def tiredness_chosen(self) -> bool:
        return self.tiredness_input.chosen

    def _remember_layout_locally(self, name: str) -> str:
        """Used when the form runs without a controller (e.g. in tests)."""
        existing = find_layout(name, self._local_layouts)
        if existing is not None:
            return existing
        clean = normalize_layout_name(name)
        self._local_layouts.append(clean)
        return clean

    def field_state(self, name: str) -> str:
        """ "error", "warning" or "" for one field (used by tests)."""
        return str(self._fields[name].widget.property("validation") or "")

    def field_message(self, name: str) -> str:
        return self._fields[name].message.text()

    def _touch(self, name: str) -> None:
        self._touched.add(name)
        self.changed.emit()
