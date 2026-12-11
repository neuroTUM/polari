"""Multi-channel waveform view, used live (sweep) and for recorded samples.

One widget for both places, built on pyqtgraph:

* **Sweep mode** (live session), adapted from the JS UI concept's
  ``WaveformViewer.tsx``: a fixed time window (default 10 s) that is
  written left to right. A write cursor marks "now"; just ahead of it a
  short erase gap separates new from old samples, and the previous sweep
  stays visible but faded. The buffer is a fixed ``channels × window``
  array, so memory does not grow with the session length.
* **Static mode** (Recordings tab): shows collected samples from the start,
  with horizontal panning.

Channels are stacked top to bottom with their names on the left axis. The
selected channel gets a highlighted band and a thicker trace in the accent
colour; clicking a trace selects its channel (``channel_clicked``). Lost
samples are NaN and drawn as gaps, never as a straight line.
"""

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from polari_app.gui.style import current_theme, mono_font

DEFAULT_WINDOW_S = 10.0
ERASE_GAP_S = 0.3
ROW_SCALE = 0.24
"""Display units -> row heights at gain 1 (as in the concept)."""
ROW_LIMIT = 0.48
"""Traces are clipped to just under half a row so rows never overlap."""
OLD_SWEEP_ALPHA = 0.36
MIN_LABEL_PX = 13
"""Rows shorter than this show only every n-th channel name."""


class ChannelAxis(pg.AxisItem):
    """Left axis that shows channel names at the row centres."""

    def __init__(self) -> None:
        super().__init__("left")
        self.labels: tuple[str, ...] = ()
        self.setStyle(tickLength=0, autoExpandTextSpace=False)
        self.setWidth(58)
        self.setTickFont(mono_font(11, bold=True))

    def tickValues(self, minVal, maxVal, size):  # noqa: N802, N803 (pyqtgraph API)
        count = len(self.labels)
        if count == 0:
            return [(1.0, [])]
        # Thin the names out when rows get too short to read them (small views).
        row_px = size / count
        step = max(1, -(-int(MIN_LABEL_PX) // max(1, int(row_px))))
        return [(1.0, [float(count - 1 - i) for i in range(0, count, step)])]

    def tickStrings(self, values, scale, spacing):  # noqa: N802 (pyqtgraph API)
        count = len(self.labels)
        names = []
        for value in values:
            index = count - 1 - round(value)
            names.append(self.labels[index] if 0 <= index < count else "")
        return names


class WaveformView(QWidget):
    """Stacked channel traces; sweep (live) or static (recorded)."""

    channel_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.axis = ChannelAxis()
        self.plot = pg.PlotWidget(axisItems={"left": self.axis})
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        item = self.plot.getPlotItem()
        assert item is not None
        item.setLabel("bottom", "t (s)")
        item.getAxis("bottom").setTickFont(mono_font(10))
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.showGrid(x=True, y=False, alpha=0.25)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.plot)
        # Status over the traces (NO DATA / SOURCE STOPPED). It is a label on
        # top of the plot, so it never changes the drawn or recorded data.
        self.overlay = QLabel(self.plot)
        self.overlay.setObjectName("WaveOverlay")
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.overlay.hide()

        self.labels: tuple[str, ...] = ()
        self.sample_rate_hz = 250.0
        self.window_s = DEFAULT_WINDOW_S
        self.gain = 1.0
        self.selected: str | None = None
        self.static = False
        self._buffer = np.zeros((0, 0), dtype=np.float32)
        self._written = 0
        self._new_curves: list[pg.PlotDataItem] = []
        self._old_curves: list[pg.PlotDataItem] = []
        self._band = pg.LinearRegionItem(
            orientation="horizontal", movable=False, brush=(0, 0, 0, 0)
        )
        self._band.setZValue(-10)
        for line in self._band.lines:
            line.setPen(pg.mkPen(None))
        self._cursor = pg.InfiniteLine(angle=90, movable=False)
        self._cursor.setZValue(20)
        scene = self.plot.scene()
        assert isinstance(scene, pg.GraphicsScene)  # PlotWidget always uses one
        scene.sigMouseClicked.connect(self._clicked)
        self.apply_theme()

    # --- status overlay -----------------------------------------------------

    def set_overlay(self, text: str, kind: str = "warning") -> None:
        """Show ``text`` over the traces ("" hides it); kind: warning | error."""
        if not text:
            self.overlay.hide()
            return
        self.overlay.setText(text)
        self.overlay.setProperty("kind", kind)
        self.overlay.style().unpolish(self.overlay)
        self.overlay.style().polish(self.overlay)
        self.overlay.adjustSize()
        self._place_overlay()
        self.overlay.show()
        self.overlay.raise_()

    def _place_overlay(self) -> None:
        size = self.overlay.sizeHint()
        x = max(8, (self.plot.width() - size.width()) // 2)
        self.overlay.setGeometry(x, 14, size.width(), size.height())

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().resizeEvent(event)
        self._place_overlay()

    # --- setup ------------------------------------------------------------------

    @property
    def window_samples(self) -> int:
        return int(round(self.window_s * self.sample_rate_hz))

    @property
    def cursor_index(self) -> int:
        """Where the next sample is written in the sweep buffer."""
        n = self.window_samples
        return self._written % n if n else 0

    @property
    def buffer(self) -> np.ndarray:
        return self._buffer

    def configure(
        self, labels: tuple[str, ...], sample_rate_hz: float, window_s: float
    ) -> None:
        """Start an empty sweep for these channels (also used to reset)."""
        self.static = False
        self.labels = labels
        self.sample_rate_hz = sample_rate_hz
        self.window_s = window_s
        self._buffer = np.full(
            (len(labels), self.window_samples), np.nan, dtype=np.float32
        )
        self._written = 0
        self._rebuild()
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.getViewBox().setXRange(0, window_s, padding=0)
        self.plot.addItem(self._cursor)
        self.redraw()

    def set_window(self, window_s: float) -> None:
        """Change the sweep length (5/10/20 s, as in Mentalab Explore)."""
        if window_s != self.window_s and not self.static:
            self.configure(self.labels, self.sample_rate_hz, window_s)

    def set_gain(self, gain: float) -> None:
        self.gain = gain
        self.redraw()

    def set_selected(self, label: str | None) -> None:
        if label == self.selected:
            return
        self.selected = label if label in self.labels else None
        self._style_curves()
        self._place_band()

    # --- data -------------------------------------------------------------------

    def push(self, packet: np.ndarray | None, sample_count: int) -> None:
        """Write one packet at the cursor (None = lost: written as NaN)."""
        n = self.window_samples
        if self.static or n == 0 or sample_count <= 0:
            return
        if packet is None:
            packet = np.full((len(self.labels), sample_count), np.nan)
        for start in range(0, sample_count, n):
            chunk = packet[:, start : start + n]
            index = self._written % n
            first = min(chunk.shape[1], n - index)
            self._buffer[:, index : index + first] = chunk[:, :first]
            rest = chunk.shape[1] - first
            if rest:
                self._buffer[:, :rest] = chunk[:, first:]
            self._written += chunk.shape[1]

    def recent(self, seconds: float) -> np.ndarray:
        """The last ``seconds`` of samples per channel (for the map levels)."""
        n = self.window_samples
        count = min(int(seconds * self.sample_rate_hz), n, self._written)
        if count == 0:
            return np.empty((len(self.labels), 0), dtype=np.float32)
        end = self.cursor_index
        indices = np.arange(end - count, end) % n
        return self._buffer[:, indices]

    def show_static(
        self, labels: tuple[str, ...], sample_rate_hz: float, samples: np.ndarray
    ) -> None:
        """Show recorded samples from t = 0, pannable to the right."""
        self.static = True
        self.labels = labels
        self.sample_rate_hz = sample_rate_hz
        self._buffer = np.asarray(samples, dtype=np.float32)
        self._written = self._buffer.shape[1]
        self._rebuild()
        duration = self._buffer.shape[1] / sample_rate_hz
        self.plot.setMouseEnabled(x=True, y=False)
        view = self.plot.getViewBox()
        view.setLimits(xMin=0, xMax=max(duration, 0.1))
        view.setXRange(0, min(duration, self.window_s) or 0.1, padding=0)
        self.redraw()

    # --- drawing ----------------------------------------------------------------

    def _rebuild(self) -> None:
        self.plot.clear()
        self.axis.labels = self.labels
        count = len(self.labels)
        self._new_curves, self._old_curves = [], []
        for _ in range(count):
            for curves in (self._new_curves, self._old_curves):
                curve = pg.PlotDataItem(connect="finite")
                curve.setDownsampling(auto=True, method="peak")
                curve.setClipToView(True)
                self.plot.addItem(curve)
                curves.append(curve)
        self.plot.addItem(self._band)
        view = self.plot.getViewBox()
        view.setYRange(-0.5, max(count, 1) - 0.5, padding=0.01)
        self.axis.picture = None
        self.axis.update()
        self._style_curves()
        self._place_band()

    def _rows(self, data: np.ndarray) -> np.ndarray:
        count = len(self.labels)
        offsets = (count - 1 - np.arange(count))[:, None].astype(np.float32)
        rows = np.clip(data * (ROW_SCALE * self.gain), -ROW_LIMIT, ROW_LIMIT)
        return rows + offsets

    def redraw(self) -> None:
        if not self.labels:
            return
        rate = self.sample_rate_hz
        if self.static:
            t = np.arange(self._buffer.shape[1]) / rate
            rows = self._rows(self._buffer)
            for i, curve in enumerate(self._new_curves):
                curve.setData(t, rows[i])
            for curve in self._old_curves:
                curve.setData([], [])
            self._cursor.hide()
            return
        n = self.window_samples
        cursor = self.cursor_index
        gap = int(ERASE_GAP_S * rate)
        t = np.arange(n) / rate
        rows = self._rows(self._buffer)
        wrapped = self._written > n
        old_start = min(n, cursor + gap)
        for i in range(len(self.labels)):
            self._new_curves[i].setData(t[:cursor], rows[i, :cursor])
            if wrapped and old_start < n:
                self._old_curves[i].setData(t[old_start:], rows[i, old_start:])
            else:
                self._old_curves[i].setData([], [])
        self._cursor.show()
        self._cursor.setValue(cursor / rate)

    def apply_theme(self) -> None:
        theme = current_theme()
        self.plot.setBackground(theme.plot_background)
        item = self.plot.getPlotItem()
        assert item is not None
        for name in ("left", "bottom"):
            axis = item.getAxis(name)
            axis.setPen(pg.mkPen(theme.plot_grid))
            axis.setTextPen(pg.mkPen(theme.plot_axis))
        self._cursor.setPen(pg.mkPen(theme.cursor, width=2))
        self._style_curves()
        self._place_band()

    def _style_curves(self) -> None:
        theme = current_theme()
        for i, label in enumerate(self.labels):
            selected = label == self.selected
            color = QColor(theme.accent if selected else theme.trace)
            width = 1.6 if selected else 1.0
            self._new_curves[i].setPen(pg.mkPen(color, width=width))
            faded = QColor(color)
            faded.setAlphaF(0.5 if selected else OLD_SWEEP_ALPHA)
            self._old_curves[i].setPen(pg.mkPen(faded, width=width))
            self._new_curves[i].setZValue(5 if selected else 1)

    def _place_band(self) -> None:
        if self.selected is None or self.selected not in self.labels:
            self._band.hide()
            return
        index = self.labels.index(self.selected)
        center = len(self.labels) - 1 - index
        self._band.setRegion((center - 0.5, center + 0.5))
        color = QColor(current_theme().accent)
        color.setAlphaF(0.09)
        self._band.setBrush(color)
        self._band.show()

    def channel_at(self, y: float) -> str | None:
        """The channel whose row contains view coordinate ``y``."""
        count = len(self.labels)
        index = count - 1 - round(y)
        return self.labels[index] if 0 <= index < count else None

    def _clicked(self, event) -> None:  # pyqtgraph mouse event
        view = self.plot.getViewBox()
        point = view.mapSceneToView(QPointF(event.scenePos()))
        label = self.channel_at(point.y())
        if label is not None:
            self.channel_clicked.emit(label)
