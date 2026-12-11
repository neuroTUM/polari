"""Editor for the paradigm: an ordered list of cue -> task rows.

Each row has an editable cue box and an editable task box (pre-filled with
the names used in Notion) and buttons to move or remove the row. The editor
only collects text; whether the rows are complete and consistent is decided
by ``polari_app.experiment.validation``.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTableWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from polari_app.experiment.vocabulary import (
    KNOWN_CUES,
    KNOWN_TASKS,
    PARADIGM_TEMPLATES,
)

ROW_HEIGHT = 40


def _combo(items: tuple[str, ...], text: str, placeholder: str) -> QComboBox:
    combo = QComboBox()
    combo.setEditable(True)
    combo.addItems(["", *items])
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    line_edit = combo.lineEdit()
    if line_edit is not None:
        line_edit.setPlaceholderText(placeholder)
    combo.setCurrentText(text)
    if line_edit is not None:
        line_edit.setCursorPosition(0)  # show the start of long names
    return combo


class CueTaskEditor(QWidget):
    """Ordered (cue, task) rows. Emits ``changed`` on every edit."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: list[tuple[QComboBox, QComboBox]] = []

        self.table = QTableWidget(0, 3)
        self.table.setObjectName("PairTable")
        self.table.setHorizontalHeaderLabels(["Cue", "→  Task", ""])
        self.table.setAccessibleName("Cues and tasks")
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.empty_label = QLabel(
            "Not configured. Add a cue → task pair or start from a template."
        )
        self.empty_label.setObjectName("Hint")
        self.empty_label.setWordWrap(True)

        self.add_button = QPushButton("+  Add pair")
        self.add_button.clicked.connect(lambda: self.add_row())
        self.template_button = QToolButton()
        self.template_button.setText("Template")
        self.template_button.setToolTip(
            "Fill in a cue/task combination used in Notion. You can edit it."
        )
        self.template_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.template_button)
        for name, rows in PARADIGM_TEMPLATES.items():
            menu.addAction(name, lambda r=rows: self.set_rows(r, emit=True))
        self.template_button.setMenu(menu)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(lambda: self.set_rows((), emit=True))

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.template_button)
        buttons.addStretch(1)
        buttons.addWidget(self.clear_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.table)
        layout.addWidget(self.empty_label)
        layout.addLayout(buttons)
        self._refresh()

    # --- data -------------------------------------------------------------------

    def rows(self) -> tuple[tuple[str, str], ...]:
        """The typed rows in order, blank rows included (validation skips them)."""
        return tuple(
            (cue.currentText(), task.currentText()) for cue, task in self._rows
        )

    def set_rows(self, rows: tuple[tuple[str, str], ...], emit: bool = False) -> None:
        self.table.setRowCount(0)
        self._rows = []
        for cue, task in rows:
            self._append(cue, task)
        self._refresh()
        if emit:
            self.changed.emit()

    def add_row(self, cue: str = "", task: str = "") -> None:
        self._append(cue, task)
        self._refresh()
        self._rows[-1][0].setFocus()
        self.changed.emit()

    def move_row(self, index: int, offset: int) -> None:
        target = index + offset
        rows = list(self.rows())
        if 0 <= index < len(rows) and 0 <= target < len(rows):
            rows[index], rows[target] = rows[target], rows[index]
            self.set_rows(tuple(rows), emit=True)

    def remove_row(self, index: int) -> None:
        rows = list(self.rows())
        if 0 <= index < len(rows):
            del rows[index]
            self.set_rows(tuple(rows), emit=True)

    # --- widgets ----------------------------------------------------------------

    def _append(self, cue: str, task: str) -> None:
        index = len(self._rows)
        cue_box = _combo(KNOWN_CUES, cue, "cue")
        task_box = _combo(KNOWN_TASKS, task, "task")
        cue_box.setAccessibleName(f"Cue {index + 1}")
        task_box.setAccessibleName(f"Task {index + 1}")
        cue_box.currentTextChanged.connect(self.changed)
        task_box.currentTextChanged.connect(self.changed)

        actions = QWidget()
        row = QHBoxLayout(actions)
        row.setContentsMargins(4, 0, 0, 0)
        row.setSpacing(2)
        for text, tip, slot in (
            ("↑", "Move up", lambda: self.move_row(self._index_of(cue_box), -1)),
            ("↓", "Move down", lambda: self.move_row(self._index_of(cue_box), 1)),
            ("✕", "Remove pair", lambda: self.remove_row(self._index_of(cue_box))),
        ):
            button = QToolButton()
            button.setObjectName("RowAction")
            button.setText(text)
            button.setToolTip(tip)
            button.setAccessibleName(f"{tip} {index + 1}")
            button.clicked.connect(slot)
            row.addWidget(button)

        self.table.insertRow(index)
        self.table.setCellWidget(index, 0, cue_box)
        self.table.setCellWidget(index, 1, task_box)
        self.table.setCellWidget(index, 2, actions)
        self._rows.append((cue_box, task_box))

    def _index_of(self, cue_box: QComboBox) -> int:
        for index, (cue, _task) in enumerate(self._rows):
            if cue is cue_box:
                return index
        return -1

    def _refresh(self) -> None:
        count = len(self._rows)
        self.table.setVisible(count > 0)
        self.empty_label.setVisible(count == 0)
        self.clear_button.setEnabled(count > 0)
        header_height = self.table.horizontalHeader().sizeHint().height()
        self.table.setFixedHeight(header_height + count * ROW_HEIGHT + 4)
