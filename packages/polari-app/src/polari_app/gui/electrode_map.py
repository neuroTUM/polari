"""Top-down electrode map, adapted from the JS UI concept's ``ElectrodeMap.tsx``.

Drawn with QPainter: head outline with nose and ears, faint reference lines,
one disc per channel with its name, and (for illustrative 10-20 montages)
small dots for the unused standard positions. Each disc is shaded by a level
from 0 to 1 that the live page computes from the recent synthetic signal
(RMS of the last second); it shows that the traces and the map belong
together, it is not a measurement of brain activity or impedance.

The selected channel is filled with the accent colour and gets a halo, like
the selected trace. Channels marked as bad in the experiment get a dashed
red outline. Clicking a disc emits ``electrode_clicked``; hovering shows the
name, region and level in a tooltip.
"""

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from polari_app.gui.style import current_theme, mono_font
from polari_app.signals.montage import POSITIONS_10_20, Geometry, Montage


def _mix(a: QColor, b: QColor, amount: float) -> QColor:
    amount = max(0.0, min(1.0, amount))
    return QColor(
        round(a.red() + (b.red() - a.red()) * amount),
        round(a.green() + (b.green() - a.green()) * amount),
        round(a.blue() + (b.blue() - a.blue()) * amount),
    )


class ElectrodeMap(QWidget):
    electrode_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.montage: Montage | None = None
        self.selected: str | None = None
        self.hovered: str | None = None
        self.bad: frozenset[str] = frozenset()
        self.levels: dict[str, float] = {}
        self.setMouseTracking(True)
        self.setMinimumSize(200, 200)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAccessibleName("Electrode map (illustrative positions)")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 (Qt override)
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 (Qt override)
        return min(width, 300)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt override)
        return QSize(240, 240)

    # --- state ------------------------------------------------------------------

    def set_montage(self, montage: Montage, bad: tuple[str, ...] | None = None) -> None:
        self.montage = montage
        # Case-insensitive: Notion has "FZ" where 10-20 writes "Fz".
        names = {e.label.casefold(): e.label for e in montage.electrodes}
        self.bad = frozenset(
            names[b.casefold()] for b in (bad or ()) if b.casefold() in names
        )
        self.levels = {}
        self.selected = None
        self.update()

    def set_selected(self, label: str | None) -> None:
        if label != self.selected:
            self.selected = label
            self.update()

    def set_levels(self, levels: dict[str, float]) -> None:
        self.levels = levels
        self.update()

    # --- geometry ---------------------------------------------------------------

    def _frame(self) -> tuple[QPointF, float]:
        side = min(self.width(), self.height())
        radius = side * 0.40
        return QPointF(self.width() / 2, self.height() / 2 + side * 0.02), radius

    def _point(self, x: float, y: float) -> QPointF:
        center, radius = self._frame()
        return QPointF(center.x() + x * radius, center.y() - y * radius)

    def _disc_radius(self) -> float:
        _center, radius = self._frame()
        count = self.montage.channel_count if self.montage else 8
        return radius * (0.115 if count <= 8 else 0.082)

    def electrode_at(self, pos: QPointF) -> str | None:
        if self.montage is None:
            return None
        hit = self._disc_radius() * 1.35
        best, best_distance = None, hit
        for e in self.montage.electrodes:
            p = self._point(e.x, e.y)
            distance = math.hypot(p.x() - pos.x(), p.y() - pos.y())
            if distance <= best_distance:
                best, best_distance = e.label, distance
        return best

    def electrode_center(self, label: str) -> QPointF | None:
        """Screen position of one electrode (used by tests to click it)."""
        if self.montage is None:
            return None
        for e in self.montage.electrodes:
            if e.label == label:
                return self._point(e.x, e.y)
        return None

    # --- events -----------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        label = self.electrode_at(event.position())
        if label is not None and event.button() == Qt.MouseButton.LeftButton:
            self.electrode_clicked.emit(label)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        label = self.electrode_at(event.position())
        if label != self.hovered:
            self.hovered = label
            self.update()
        if label is not None and self.montage is not None:
            electrode = next(e for e in self.montage.electrodes if e.label == label)
            level = self.levels.get(label)
            lines = [f"{label}"]
            if electrode.region != "—":
                lines.append(f"{electrode.region} · {electrode.hemisphere}")
            if level is not None:
                lines.append(f"Recent signal level: {level:.2f} (synthetic, relative)")
            if label in self.bad:
                lines.append("Marked as a bad electrode in this experiment")
            QToolTip.showText(event.globalPosition().toPoint(), "\n".join(lines), self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self.hovered = None
        self.update()

    # --- painting ---------------------------------------------------------------

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        t = current_theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center, radius = self._frame()
        line = QPen(QColor(t.head_line), max(1.5, radius * 0.02))
        line.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        # nose and ears behind the head disc
        painter.setPen(line)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        nose = QPainterPath(self._point(-0.13, 0.985))
        nose.lineTo(self._point(0, 1.15))
        nose.lineTo(self._point(0.13, 0.985))
        painter.drawPath(nose)
        for side in (-1, 1):
            ear = QPainterPath(self._point(side * 0.99, 0.16))
            ear.cubicTo(
                self._point(side * 1.1, 0.14),
                self._point(side * 1.12, -0.14),
                self._point(side * 0.99, -0.16),
            )
            painter.drawPath(ear)
        painter.setBrush(QColor(t.head_fill))
        painter.drawEllipse(center, radius, radius)

        # reference lines: midlines and two rings, as in the concept
        grid = QPen(QColor(t.plot_grid), 1)
        painter.setPen(grid)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(self._point(-1, 0), self._point(1, 0))
        painter.drawLine(self._point(0, -1), self._point(0, 1))
        for ring in (0.41, 0.82):
            painter.drawEllipse(center, radius * ring, radius * ring)

        if self.montage is None:
            return
        used = set(self.montage.labels)
        if self.montage.geometry == Geometry.ILLUSTRATIVE:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.border_strong))
            for name, (x, y) in POSITIONS_10_20.items():
                if name not in used:
                    painter.drawEllipse(
                        self._point(x, y), radius * 0.025, radius * 0.025
                    )

        r = self._disc_radius()
        font = mono_font(max(7.0, r * 0.62), bold=True)
        painter.setFont(font)
        accent = QColor(t.accent)
        base, lit = QColor(t.electrode_fill), QColor(t.trace)
        for e in self.montage.electrodes:
            p = self._point(e.x, e.y)
            selected = e.label == self.selected
            hovered = e.label == self.hovered and not selected
            if selected:
                halo = QColor(accent)
                halo.setAlphaF(0.45)
                painter.setPen(QPen(halo, max(1.5, r * 0.18)))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(p, r * 1.45, r * 1.45)
            level = self.levels.get(e.label, 0.0)
            fill = accent if selected else _mix(base, lit, 0.15 + 0.6 * level)
            outline = QColor(t.accent_hover if selected else t.electrode_line)
            if hovered:
                outline = QColor(t.text_muted)
            pen = QPen(outline, max(1.0, r * (0.16 if selected else 0.11)))
            if e.label in self.bad:
                pen = QPen(QColor(t.error_border), max(1.5, r * 0.14))
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(fill)
            painter.drawEllipse(p, r, r)
            painter.setPen(QColor(t.on_accent if selected else t.text))
            painter.drawText(
                QRectF(p.x() - r * 1.6, p.y() - r, r * 3.2, r * 2),
                Qt.AlignmentFlag.AlignCenter,
                e.label,
            )
