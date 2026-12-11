"""Search-or-create field for the layout name (like Obsidian's Ctrl+O).

Clicking the field (or pressing Enter/Space/Down, or starting to type on it)
opens a popup with a search box and a list:

* existing names that contain the search text, best match first;
* "Create layout “…”" when no existing name matches exactly, ignoring case
  and extra spaces (so "mentalab32ch" selects "Mentalab32Ch" instead of
  creating a near-duplicate);
* "Clear layout" when a layout is set (the field is optional).

Up/Down move through the list, Enter picks, Esc closes. The picker only
collects the name; whether it is acceptable is decided by the validation.
"""

from collections.abc import Callable
from typing import cast

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from polari_app.experiment.vocabulary import (
    find_layout,
    normalize_layout_name,
    search_layouts,
)
from polari_app.signals.montage import layout_geometry_note

ACTION = Qt.ItemDataRole.UserRole
"""Item data: ("pick", name), ("create", name) or ("clear", "")."""
PLACEHOLDER = "Not set  ·  click to search or create"


class LayoutPopup(QFrame):
    """The floating search box and result list."""

    chosen = Signal(str, str)  # action, name

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("PickerPopup")
        self.search = QLineEdit()
        self.search.setObjectName("PickerSearch")
        self.search.setPlaceholderText("Search or type a new layout name")
        self.search.setAccessibleName("Search layouts")
        self.list = QListWidget()
        self.list.setObjectName("PickerList")
        self.list.setAccessibleName("Layouts")
        self.hint = QLabel("↑↓ to move · Enter to choose · Esc to close")
        self.hint.setObjectName("Hint")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        layout.addWidget(self.hint)
        self.search.installEventFilter(self)
        self.list.itemActivated.connect(self._activate)
        self.list.itemClicked.connect(self._activate)
        self._known: list[str] = []
        self._current = ""
        self.search.textChanged.connect(self._fill)

    def open_for(self, known: list[str], current: str, text: str = "") -> None:
        self._known, self._current = known, current
        self.search.setText(text)
        self._fill()

    def items(self) -> list[tuple[str, str, str]]:
        """(label, action, name) for each row, top to bottom (for tests)."""
        rows = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            action, name = item.data(ACTION)
            rows.append((item.text(), action, name))
        return rows

    def _fill(self) -> None:
        query = self.search.text()
        self.list.clear()
        for name in search_layouts(query, self._known):
            suffix = "   ✓ current" if name == self._current else ""
            self._add(f"{name}{suffix}", "pick", name)
        clean = normalize_layout_name(query)
        if clean and find_layout(clean, self._known) is None:
            self._add(f"+  Create layout “{clean}”", "create", clean)
        if self._current:
            self._add("✕  Clear layout (Not set)", "clear", "")
        if self.list.count() == 0:
            self.list.addItem("No layouts. Type a name to create one.")
            self.list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        else:
            self.list.setCurrentRow(0)

    def _add(self, label: str, action: str, name: str) -> None:
        item = QListWidgetItem(label)
        item.setData(ACTION, (action, name))
        self.list.addItem(item)

    def activate_current(self) -> None:
        item = self.list.currentItem()
        if item is not None and item.data(ACTION) is not None:
            self._activate(item)

    def _activate(self, item: QListWidgetItem) -> None:
        data = item.data(ACTION)
        if data is None:
            return
        action, name = cast(tuple[str, str], data)
        self.hide()
        self.chosen.emit(action, name)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if (
            watched is self.search
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
        ):
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                step = 1 if key == Qt.Key.Key_Down else -1
                row = max(0, min(self.list.count() - 1, self.list.currentRow() + step))
                self.list.setCurrentRow(row)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.activate_current()
                return True
            if key == Qt.Key.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(watched, event)


class LayoutPicker(QWidget):
    """The form field: shows the chosen name and opens ``LayoutPopup``."""

    changed = Signal()

    def __init__(
        self,
        known_layouts: Callable[[], list[str]],
        remember_layout: Callable[[str], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._known_layouts = known_layouts
        self._remember_layout = remember_layout
        self._value = ""
        self.button = QPushButton()
        self.button.setObjectName("PickerField")
        self.button.setAccessibleName("Layout")
        self.button.clicked.connect(lambda: self.open_popup())
        self.button.installEventFilter(self)
        self.geometry_label = QLabel()
        self.geometry_label.setObjectName("Hint")
        self.geometry_label.setWordWrap(True)
        self.popup = LayoutPopup(self)
        self.popup.chosen.connect(self._chosen)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.button, 1)
        layout.addLayout(row)
        layout.addWidget(self.geometry_label)
        self.setFocusProxy(self.button)
        self._show()

    def value(self) -> str:
        return self._value

    def set_value(self, name: str) -> None:
        """Show a stored value exactly as stored (never renamed)."""
        self._value = name
        self._show()
        self.changed.emit()

    def open_popup(self, text: str = "") -> None:
        self.popup.open_for(self._known_layouts(), self._value, text)
        width = max(self.button.width(), 320)
        rows = max(1, self.popup.list.count())
        self.popup.resize(width, min(300, 96 + rows * 34))
        self.popup.move(self.button.mapToGlobal(QPoint(0, self.button.height() + 2)))
        self.popup.show()
        self.popup.search.setFocus()

    def choose(self, query: str) -> None:
        """Programmatic equivalent of typing ``query`` and pressing Enter."""
        self.open_popup(query)
        self.popup.activate_current()

    def _chosen(self, action: str, name: str) -> None:
        if action == "create":
            name = self._remember_layout(name)
        elif action == "clear":
            name = ""
        self.set_value(name)
        self.button.setFocus()

    def _show(self) -> None:
        self.button.setText(f"{self._value}   ▾" if self._value else PLACEHOLDER)
        self.button.setProperty("empty", "false" if self._value else "true")
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)
        self.geometry_label.setText(layout_geometry_note(self._value))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if (
            watched is self.button
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
        ):
            key, text = event.key(), event.text()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
                self.open_popup()
                return True
            if text and text.isprintable() and not text.isspace():
                self.open_popup(text)  # start searching with the typed key
                return True
        return super().eventFilter(watched, event)
