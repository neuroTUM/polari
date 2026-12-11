"""Small reusable widgets: banners, field messages, date, number and list inputs."""

import datetime as dt
import re
from dataclasses import dataclass

from PySide6.QtCore import QDate, QEvent, QObject, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QTextCharFormat,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QCalendarWidget,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSlider,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QToolButton,
    QWidget,
    QWidgetAction,
)

from polari_app.experiment.models import FieldError
from polari_app.experiment.validation import (
    NONE_MARKER,
    format_date,
    normalize_date_text,
    split_list,
)
from polari_app.gui.style import ERROR_ICON, WARNING_ICON, current_theme, refresh_style


def _paint_dot(painter: QPainter, rect: QRectF, color: QColor) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(color.darker(140))
    painter.setBrush(color)
    painter.drawEllipse(rect)


class StatusLed(QWidget):
    """A small round status light, as in the playground's ex11 health panel.

    The colour comes from the caller (see ``style.storage_color``); the
    tooltip carries the meaning, so colour is never the only signal.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color = QColor("#888888")
        self.setFixedSize(14, 14)

    def set_state(self, color: QColor, meaning: str) -> None:
        self._color = QColor(color)
        self.setToolTip(meaning)
        self.setAccessibleName(meaning)
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        _paint_dot(
            painter, QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), self._color
        )


def led_icon(color: QColor, size: int = 12) -> QIcon:
    """The same status light as an icon, e.g. for table cells."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    _paint_dot(painter, QRectF(1, 1, size - 2, size - 2), color)
    painter.end()
    return QIcon(pixmap)


class RowHover(QObject):
    """Highlights the whole row under the mouse in a table (cells alone
    would only highlight one cell). Colours come from the current theme."""

    def __init__(self, table: QTableWidget) -> None:
        super().__init__(table)
        self._table = table
        self.row = -1
        table.setMouseTracking(True)
        table.viewport().installEventFilter(self)
        table.setItemDelegate(_HoverDelegate(self, table))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.MouseMove and isinstance(event, QMouseEvent):
            row = self._table.rowAt(int(event.position().y()))
            if row != self.row:
                self.row = row
                self._table.viewport().update()
        elif event.type() == QEvent.Type.Leave and self.row != -1:
            self.row = -1
            self._table.viewport().update()
        return False


class _HoverDelegate(QStyledItemDelegate):
    def __init__(self, hover: RowHover, parent: QWidget) -> None:
        super().__init__(parent)
        self._hover = hover

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: ANN001
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        if selected and brush is not None:
            # The style sheet forces one colour on selected text; an item with
            # its own colour (e.g. a "Partial" status) keeps it instead.
            painter.save()
            painter.fillRect(option.rect, QColor(current_theme().accent_soft))
            painter.setPen(brush.color())
            painter.setFont(option.font)
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
            painter.drawText(option.rect.adjusted(8, 0, -8, 0), align, text)
            painter.restore()
            return
        if index.row() == self._hover.row and not selected:
            painter.fillRect(option.rect, QColor(current_theme().surface_alt))
        super().paint(painter, option, index)


class Banner(QLabel):
    """A coloured message strip at the top of a page. Hidden when empty."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setWordWrap(True)
        self.hide()

    def show_message(self, kind: str, text: str) -> None:
        """``kind`` is "error", "warning" or "success"."""
        icon = {"error": ERROR_ICON, "warning": WARNING_ICON}.get(kind, "✔")
        self.setProperty("kind", kind)
        self.setText(f"{icon}  {text}")
        refresh_style(self)
        self.show()

    def clear_message(self) -> None:
        self.setText("")
        self.hide()


class FieldMessage(QLabel):
    """Error or warning text shown under one input. Hidden when empty."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FieldMessage")
        self.setWordWrap(True)
        self.hide()

    @property
    def severity(self) -> str:
        return str(self.property("severity") or "")

    def show_issues(self, issues: tuple[FieldError, ...]) -> None:
        if not issues:
            self.setProperty("severity", "")
            self.setText("")
            self.hide()
            return
        # Errors come first, so the strongest severity decides the colour.
        severity = "warning" if issues[0].is_warning else "error"
        lines = [
            f"{WARNING_ICON if i.is_warning else ERROR_ICON} {i.message}"
            for i in issues
        ]
        self.setProperty("severity", severity)
        self.setText("\n".join(lines))
        refresh_style(self)
        self.show()


@dataclass(frozen=True, slots=True)
class DayStyle:
    """How one calendar day is drawn (see ``ThemedCalendar.day_style``)."""

    text: str
    background: str | None
    outline: str | None
    bold: bool


class ThemedCalendar(QCalendarWidget):
    """A calendar that takes every colour from the current ``Theme``.

    Root cause of the old look: ``QCalendarWidget`` paints Saturday/Sunday
    with red default text formats, fills its navigation bar with the palette
    Highlight colour, and the global ``QWidget {color}`` rule also overrode the
    dimmed colour Qt uses for days of other months. Days are therefore painted
    here (``paintCell``) from the theme at paint time, so a theme switch can
    never bring platform defaults back; the navigation bar is styled by
    object name in ``style.py``. Weekends get no special colour: they carry
    no meaning in this application.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(
            QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader
        )
        self.setHorizontalHeaderFormat(
            QCalendarWidget.HorizontalHeaderFormat.ShortDayNames
        )
        self.refresh_theme()

    def refresh_theme(self) -> None:
        """Header and weekday text formats in theme colours (no red weekends)."""
        t = current_theme()
        # Weekday formats also colour the day-name header; days themselves
        # are painted in paintCell, so this only makes the header neutral.
        neutral = QTextCharFormat()
        neutral.setForeground(QColor(t.text_faint))
        neutral.setFontWeight(QFont.Weight.DemiBold)
        for day in Qt.DayOfWeek:
            self.setWeekdayTextFormat(day, neutral)
        self.setHeaderTextFormat(neutral)
        self.update()

    def day_style(self, date: QDate) -> DayStyle:
        t = current_theme()
        in_month = date.month() == self.monthShown() and date.year() == self.yearShown()
        selected = date == self.selectedDate()
        today = date == QDate.currentDate()
        text = t.text if in_month else t.text_faint
        if selected:
            return DayStyle(t.text, t.accent_soft, t.accent, True)
        return DayStyle(text, None, t.border_strong if today else None, today)

    def paintCell(self, painter: QPainter, rect: QRect, date: QDate) -> None:  # noqa: N802
        style = self.day_style(date)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cell = QRectF(rect).adjusted(2, 2, -2, -2)
        if style.background or style.outline:
            painter.setBrush(QColor(style.background or "#00000000"))
            pen = (
                QPen(QColor(style.outline))
                if style.outline
                else QPen(Qt.PenStyle.NoPen)
            )
            painter.setPen(pen)
            painter.drawRoundedRect(cell, 5, 5)
        font = painter.font()
        font.setBold(style.bold)
        painter.setFont(font)
        painter.setPen(QColor(style.text))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(date.day()))
        painter.restore()


class DateInput(QWidget):
    """Text entry, a calendar popup and a "Today" button.

    ``23122024`` and ``23/12/2024`` are turned into ``23-12-2024`` when the
    field loses focus (``normalize_date_text``). The text is checked by the
    domain validation, not here, so invalid dates can still be typed and get
    a clear error.
    """

    edited = Signal()
    """The user finished typing or picked a date."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.line_edit = QLineEdit()
        self.line_edit.setPlaceholderText("DD-MM-YYYY or DD/MM/YYYY")
        # Generous limit: a hard 10 would silently cut a pasted " 25/04/2026 "
        # to "25/04/202". Surrounding spaces are stripped by normalize_date_text.
        self.line_edit.setMaxLength(40)
        self.line_edit.setToolTip("Type e.g. 23-12-2024, 23/12/2024 or 23122024")
        self.line_edit.setAccessibleName("Date")

        self.calendar = ThemedCalendar()
        menu = QMenu(self)
        menu.setObjectName("CalendarMenu")
        action = QWidgetAction(menu)
        action.setDefaultWidget(self.calendar)
        menu.addAction(action)
        self._menu = menu

        self.calendar_button = QToolButton()
        self.calendar_button.setObjectName("CalendarButton")
        self.calendar_button.setText("Calendar")
        self.calendar_button.setToolTip("Pick a date")
        self.calendar_button.setAccessibleName("Pick a date")
        self.calendar_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.calendar_button.setMenu(menu)

        self.today_button = QPushButton("Today")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line_edit, 1)
        layout.addWidget(self.calendar_button)
        layout.addWidget(self.today_button)

        self.line_edit.editingFinished.connect(self._normalize)
        self.calendar.clicked.connect(self._picked)
        self.today_button.clicked.connect(lambda: self.set_date(dt.date.today()))
        menu.aboutToShow.connect(self._sync_calendar)

    def text(self) -> str:
        return self.line_edit.text()

    def set_text(self, text: str) -> None:
        self.line_edit.setText(text)

    def set_date(self, value: dt.date) -> None:
        self.line_edit.setText(format_date(value))
        self.edited.emit()

    def _normalize(self) -> None:
        normalized = normalize_date_text(self.line_edit.text())
        if normalized != self.line_edit.text():
            self.line_edit.setText(normalized)
        self.edited.emit()

    def _picked(self, date: QDate) -> None:
        self._menu.close()
        self.set_date(dt.date(date.year(), date.month(), date.day()))

    def _sync_calendar(self) -> None:
        self.calendar.refresh_theme()  # the theme may have changed since
        parsed = QDate.fromString(self.line_edit.text(), "dd-MM-yyyy")
        self.calendar.setSelectedDate(
            parsed if parsed.isValid() else QDate.currentDate()
        )


WHOLE_NUMBER = re.compile(r"[0-9]+")


class OptionalNumberInput(QWidget):
    """A whole-number field that can be empty ("Not set").

    A text field, not a ``QSpinBox``: a spin box shows "Not set" as its text
    (so typing after it gave "Not set5", which it rejected) and silently drops
    keys it does not accept ("1.5" became "15"). Here the text is kept exactly
    as typed and handed to the domain validation, which reports "1.5", "-3" or
    "abc" as errors. Empty means None; "0" is a real value.

    ``-``/``+`` buttons, the arrow keys and the mouse wheel step the value;
    stepping below 0 clears it. Stepping does nothing while the text is not a
    whole number, so an invalid entry is never turned into another value.
    """

    changed = Signal()
    """The text changed (typed, pasted, stepped or loaded)."""
    edited = Signal()
    """The user finished editing (focus left the field or a step button)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.line_edit = QLineEdit()
        self.line_edit.setObjectName("NumberEdit")
        self.line_edit.setPlaceholderText("Not set")
        self.line_edit.setToolTip(
            "Whole number. Leave empty for 'Not set'; 0 is a value. "
            "Up/Down step the value."
        )
        self.line_edit.installEventFilter(self)
        self.minus_button = self._step_button("−", "Decrease (below 0: Not set)", -1)
        self.plus_button = self._step_button("+", "Increase (from Not set: 0)", 1)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.line_edit, 1)
        layout.addWidget(self.minus_button)
        layout.addWidget(self.plus_button)
        self.setFocusProxy(self.line_edit)
        self.line_edit.textChanged.connect(self.changed)
        self.line_edit.editingFinished.connect(self.edited)

    def _step_button(self, text: str, tip: str, delta: int) -> QToolButton:
        button = QToolButton()
        button.setObjectName("StepButton")
        button.setText(text)
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoRepeat(True)
        button.clicked.connect(lambda: self._step_by_user(delta))
        return button

    def setAccessibleName(self, name: str) -> None:  # noqa: N802 (Qt override)
        super().setAccessibleName(name)
        self.line_edit.setAccessibleName(name)

    # --- value ------------------------------------------------------------------

    def text(self) -> str:
        return self.line_edit.text()

    def text_value(self) -> str:
        """The form text handed to validation: exactly what is typed, trimmed."""
        return self.line_edit.text().strip()

    @property
    def is_set(self) -> bool:
        return bool(self.text_value())

    def set_optional(self, value: int | None) -> None:
        self.line_edit.setText("" if value is None else str(value))

    def step(self, delta: int) -> bool:
        """Step by ``delta``. False (and no change) if the text is not a number."""
        text = self.text_value()
        if not text:
            if delta <= 0:
                return False
            self.line_edit.setText("0")
            return True
        if not WHOLE_NUMBER.fullmatch(text):
            return False
        value = int(text) + delta
        self.line_edit.setText("" if value < 0 else str(value))
        return True

    def _step_by_user(self, delta: int) -> None:
        if self.step(delta):
            self.edited.emit()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self.line_edit:
            key = isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress
            if key and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self._step_by_user(1 if event.key() == Qt.Key.Key_Up else -1)
                return True
            wheel = isinstance(event, QWheelEvent) and self.line_edit.hasFocus()
            if wheel:
                self._step_by_user(1 if event.angleDelta().y() > 0 else -1)
                return True
        return super().eventFilter(watched, event)


class TirednessInput(QWidget):
    """Tiredness 0..10 as a slider plus a number field: one shared value.

    The number field's text is the value that goes to validation. The slider
    only mirrors it, so there is no second value and no update loop:
    typing a valid number moves the slider (with its signals blocked);
    moving the slider writes the number. Until the user chooses, the field is
    empty ("Not set"); a typed "11" or "1.5" stays as typed and is reported
    by the validation instead of being moved to the nearest slider position.
    """

    changed = Signal()

    def __init__(
        self, minimum: int = 0, maximum: int = 10, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self._minimum, self._maximum = minimum, maximum
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setPageStep(1)
        self.slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider.setAccessibleName("Tiredness slider")
        self.slider.setProperty("unset", "true")
        self.number = QLineEdit()
        self.number.setObjectName("TirednessNumber")
        self.number.setPlaceholderText("–")
        self.number.setAccessibleName("Tiredness")
        self.number.setToolTip(f"Whole number from {minimum} to {maximum}.")
        self.number.setFixedWidth(52)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scale_label = QLabel(f"/ {maximum}")
        self.scale_label.setObjectName("Hint")
        self.state_label = QLabel("Not set")
        self.state_label.setObjectName("Hint")
        self.state_label.setMinimumWidth(52)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.number)
        layout.addWidget(self.scale_label)
        layout.addWidget(self.state_label)

        self.number.textChanged.connect(self._number_changed)
        # Any user action on the slider is a choice, also pressing Home at 0
        # (valueChanged alone would not fire then).
        self.slider.valueChanged.connect(self._slider_moved)
        self.slider.actionTriggered.connect(self._slider_moved)
        self.slider.sliderPressed.connect(self._slider_moved)

    def text(self) -> str:
        """The value as form text: "" when not chosen."""
        return self.number.text().strip()

    @property
    def chosen(self) -> bool:
        return bool(self.text())

    def set_value(self, value: int | None) -> None:
        self.number.setText("" if value is None else str(value))

    def _slider_moved(self, *_args: object) -> None:
        # sliderPosition is already updated when actionTriggered fires.
        value = str(self.slider.sliderPosition())
        if self.number.text() != value:
            self.number.setText(value)  # -> _number_changed
        else:
            self._number_changed(value)

    def _number_changed(self, text: str) -> None:
        clean = text.strip()
        in_range = WHOLE_NUMBER.fullmatch(clean) and (
            self._minimum <= int(clean) <= self._maximum
        )
        if in_range:
            self.slider.blockSignals(True)
            self.slider.setValue(int(clean))
            self.slider.blockSignals(False)
        self.slider.setProperty("unset", "false" if in_range else "true")
        refresh_style(self.slider)
        if not clean:
            self.state_label.setText("Not set")
        elif in_range:
            self.state_label.setText("")
        else:
            self.state_label.setText("Invalid")
        self.changed.emit()


class BadElectrodesInput(QWidget):
    """Comma-separated electrode names with Notion's "-" for "none".

    Three states, shown in a hint next to the field: empty = not recorded,
    "-" = checked and none were bad, names = the bad electrodes.
    """

    edited = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.line_edit = QLineEdit()
        self.line_edit.setPlaceholderText("e.g. F3, C3, P3  ·  '-' for none")
        self.line_edit.setAccessibleName("Bad Electrodes")
        self.none_button = QPushButton("None")
        self.none_button.setToolTip("Checked: no bad electrodes (stored as '-').")
        self.none_button.clicked.connect(self._set_none)
        self.state = QLabel()
        self.state.setObjectName("Hint")
        self.state.setMinimumWidth(110)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line_edit, 1)
        layout.addWidget(self.none_button)
        layout.addWidget(self.state)

        self.line_edit.textChanged.connect(self._update_state)
        self.line_edit.editingFinished.connect(self.edited)
        self._update_state()

    def text(self) -> str:
        return self.line_edit.text()

    def set_text(self, text: str) -> None:
        self.line_edit.setText(text)

    def _set_none(self) -> None:
        self.line_edit.setText(NONE_MARKER)
        self.edited.emit()

    def _update_state(self) -> None:
        text = self.line_edit.text().strip()
        items = split_list(text)
        if not text:
            self.state.setText("Not recorded")
        elif items == (NONE_MARKER,):
            self.state.setText("None (checked)")
        elif not items:
            self.state.setText("No names")
        else:
            self.state.setText(f"{len(items)} electrode(s)")
