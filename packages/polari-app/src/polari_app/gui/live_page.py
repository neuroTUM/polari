"""Live acquisition workspace ("polari-explore" on the whiteboard).

One page of the main window, always bound to one experiment:

    Experiment details ──Open live session──► LivePage
        preview (synthetic) ──Start recording──► recording
        ──Stop recording──► recording attached to the experiment (exactly once)
        ──back──► Experiment details (recording list refreshed)

Layout and look follow the JS UI concept's workspace: a left panel with the
electrode map, a selection read-out and the channel list, and the sweep
waveform on the right; map, list and traces share one selection. Everything
is simulated and labelled as such.

The page owns one QTimer. It runs only while the page is shown and a session
is open; every tick reads the samples that are due by the wall clock (capped
at one second), so the sweep keeps real time without a worker thread.
Tests call ``pump(n)`` to step the session deterministically.
"""

import time
from collections.abc import Callable
from uuid import UUID

import numpy as np
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from polari_app.acquisition.session import (
    FinishedRecording,
    LiveSession,
    SessionError,
    SessionState,
)
from polari_app.controller import ExperimentController
from polari_app.experiment.models import Experiment
from polari_app.gui.electrode_map import ElectrodeMap
from polari_app.gui.signal_preview import DEFAULT_WINDOW_S, WaveformView
from polari_app.gui.style import refresh_style, section_label, spaced
from polari_app.gui.widgets import Banner

FRAME_MS = 33
"""Redraw interval (about 30 frames per second)."""
MAX_CATCH_UP_S = 1.0
"""After a stall, at most this much signal is generated at once."""
LEVEL_EVERY_FRAMES = 6
"""The map levels are recomputed about five times a second."""
WINDOWS_S = (5.0, 10.0, 20.0)
GAINS = (0.5, 1.0, 2.0, 4.0)

ConfirmStop = Callable[[QWidget], bool]
"""Asks whether a running recording may be stopped and attached. True = yes."""
ConfirmDiscard = Callable[[QWidget, str], bool]
"""Asks whether recordings that are not attached may be dropped. True = yes."""
STARVED_WARNING_S = 1.0
"""Signal time without any data after which "no data" is shown."""


def ask_stop_recording(parent: QWidget) -> bool:
    answer = QMessageBox.question(
        parent,
        "Recording in progress",
        "A simulated recording is running.\n\n"
        "Stop it now and attach it to this experiment?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    return answer == QMessageBox.StandardButton.Yes


def ask_discard_unattached(parent: QWidget, text: str) -> bool:
    answer = QMessageBox.warning(
        parent,
        "Recordings not attached",
        text + "\n\nLeave anyway and discard them?",
        QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    return answer == QMessageBox.StandardButton.Discard


def format_clock(seconds: float) -> str:
    whole = int(max(0.0, seconds))
    return f"{whole // 60:02d}:{whole % 60:02d}"


def _stat(caption: str) -> tuple[QWidget, QLabel]:
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    label = QLabel(caption.upper())
    label.setObjectName("StatLabel")
    spaced(label, 1.0)
    value = QLabel("–")
    value.setObjectName("Stat")
    layout.addWidget(label)
    layout.addWidget(value)
    return box, value


class LivePage(QWidget):
    back_requested = Signal(object, str)  # experiment id, note for the details page

    def __init__(
        self,
        controller: ExperimentController,
        confirm_stop: ConfirmStop = ask_stop_recording,
        confirm_discard: ConfirmDiscard = ask_discard_unattached,
    ) -> None:
        super().__init__()
        self._controller = controller
        self.confirm_stop = confirm_stop
        self.confirm_discard = confirm_discard
        self.unattached: list[FinishedRecording] = []
        """Finished recordings that are not attached (attach failed, or the
        recording was interrupted). Kept until attached or discarded."""
        self._starved_shown = False
        self.session: LiveSession | None = None
        self.experiment: Experiment | None = None
        self.attached: list[FinishedRecording] = []
        """Recordings attached during the current session (newest last)."""
        self._clock_start = 0.0
        self._delivered = 0
        self._frames = 0

        self.timer = QTimer(self)
        self.timer.setInterval(FRAME_MS)
        self.timer.timeout.connect(self._tick)

        self._build()

    # --- layout -----------------------------------------------------------------

    def _build(self) -> None:
        self.back_button = QPushButton("←  Experiment")
        self.back_button.setObjectName("Ghost")
        self.back_button.clicked.connect(self.request_back)
        self.title_label = QLabel()
        self.title_label.setObjectName("PageTitle")
        self.demo_badge = QLabel("SIMULATED SOURCE")
        self.demo_badge.setObjectName("DemoBadge")
        self.demo_badge.setToolTip(
            "All signals here are generated by the app. No device, LSL stream "
            "or file is involved."
        )
        spaced(self.demo_badge, 1.2)
        self.context_chips = {
            key: QLabel() for key in ("pilot", "id", "layout", "paradigm", "mode")
        }
        for chip in self.context_chips.values():
            chip.setObjectName("Chip")

        top = QHBoxLayout()
        top.addWidget(self.back_button)
        top.addStretch(1)
        titles = QHBoxLayout()
        titles.setSpacing(12)
        titles.addWidget(self.title_label)
        titles.addWidget(self.demo_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        titles.addStretch(1)
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for chip in self.context_chips.values():
            chips.addWidget(chip)
        chips.addStretch(1)

        # control bar
        self.state_pill = QLabel()
        self.state_pill.setObjectName("Pill")
        spaced(self.state_pill, 1.0)
        self.rec_pill = QLabel()
        self.rec_pill.setObjectName("Pill")
        spaced(self.rec_pill, 1.0)
        stats = {
            "elapsed": "Elapsed",
            "rec": "Recorded",
            "samples": "Samples / ch",
            "rate": "Rate",
            "channels": "Channels",
            "lost": "Lost",
            "skipped": "Skipped",
            "count": "Recordings",
        }
        self.stats: dict[str, QLabel] = {}
        bar = QFrame()
        bar.setObjectName("Panel")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(12, 8, 12, 8)
        bar_layout.setSpacing(14)
        bar_layout.addWidget(self.state_pill)
        bar_layout.addWidget(self.rec_pill)
        for key, caption in stats.items():
            box, value = _stat(caption)
            self.stats[key] = value
            bar_layout.addWidget(box)
        bar_layout.addStretch(1)
        self.pause_button = QPushButton("Pause")
        self.pause_button.setToolTip("Freeze the preview (not while recording)")
        self.pause_button.clicked.connect(self.toggle_pause)
        self.record_button = QPushButton("●  Start recording")
        self.record_button.setObjectName("Record")
        self.record_button.clicked.connect(self.toggle_recording)
        self.impedance_button = QPushButton("Impedance check")
        self.markers_button = QPushButton("Event markers")
        for placeholder in (self.impedance_button, self.markers_button):
            placeholder.setEnabled(False)
            placeholder.setToolTip(
                "Placeholder: needs a real device / paradigm runner. "
                "Not part of this MVP."
            )
        # Actions sit in the title row so the status bar never runs out of room.
        for widget in (
            self.impedance_button,
            self.markers_button,
            self.pause_button,
            self.record_button,
        ):
            titles.addWidget(widget)

        self.banner = Banner()
        # Shown only while recordings wait to be attached (see ``unattached``).
        self.attach_button = QPushButton("Attach recording")
        self.attach_button.setObjectName("Primary")
        self.attach_button.clicked.connect(self.attach_unattached)
        self.discard_button = QPushButton("Discard")
        self.discard_button.clicked.connect(self.discard_unattached)
        self.pending_row = QWidget()
        pending = QHBoxLayout(self.pending_row)
        pending.setContentsMargins(0, 0, 0, 0)
        pending.addWidget(self.discard_button)
        pending.addWidget(self.attach_button)
        self.pending_row.hide()
        # One notice line: the message and, when recordings wait, its actions.
        self.notice = QWidget()
        notice = QHBoxLayout(self.notice)
        notice.setContentsMargins(0, 0, 0, 0)
        notice.setSpacing(8)
        notice.addWidget(self.banner, 1)
        notice.addWidget(self.pending_row, 0, Qt.AlignmentFlag.AlignVCenter)

        # left panel: map, read-out, channel list
        side = QFrame()
        side.setObjectName("Panel")
        side.setFixedWidth(300)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(14, 12, 14, 12)
        side_layout.setSpacing(8)
        map_header = QHBoxLayout()
        map_header.addWidget(section_label("Electrode map"))
        map_header.addStretch(1)
        orientation = QLabel("top view · nose up")
        orientation.setObjectName("Hint")
        map_header.addWidget(orientation)
        self.electrode_map = ElectrodeMap()
        self.electrode_map.electrode_clicked.connect(self.toggle_channel)
        self.geometry_note = QLabel()
        self.geometry_note.setObjectName("Hint")
        self.geometry_note.setWordWrap(True)
        self.geometry_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.readout = QLabel()
        self.readout.setObjectName("Readout")
        self.readout.setWordWrap(True)
        self.channel_list = QListWidget()
        self.channel_list.setObjectName("ChannelList")
        self.channel_list.setAccessibleName("Channels")
        self.channel_list.itemClicked.connect(
            lambda item: self.toggle_channel(item.data(Qt.ItemDataRole.UserRole))
        )
        side_layout.addLayout(map_header)
        side_layout.addWidget(self.electrode_map)
        side_layout.addWidget(self.geometry_note)
        side_layout.addWidget(self.readout)
        channels_header = QHBoxLayout()
        channels_header.addWidget(section_label("Channels"))
        channels_header.addStretch(1)
        keys = QLabel("click · ↑/↓ · Esc")
        keys.setObjectName("Hint")
        channels_header.addWidget(keys)
        side_layout.addLayout(channels_header)
        side_layout.addWidget(self.channel_list, 1)

        # right: waveform with its toolbar
        wave_panel = QFrame()
        wave_panel.setObjectName("Panel")
        wave_layout = QVBoxLayout(wave_panel)
        wave_layout.setContentsMargins(12, 10, 12, 10)
        wave_layout.setSpacing(6)
        tools = QHBoxLayout()
        tools.addWidget(section_label("Multichannel EEG"))
        self.selected_chip = QLabel()
        self.selected_chip.setObjectName("Chip")
        tools.addWidget(self.selected_chip)
        tools.addStretch(1)
        tools.addWidget(QLabel("Window"))
        self.window_combo = QComboBox()
        for seconds in WINDOWS_S:
            self.window_combo.addItem(f"{seconds:g} s", seconds)
        self.window_combo.setCurrentIndex(WINDOWS_S.index(DEFAULT_WINDOW_S))
        self.window_combo.currentIndexChanged.connect(
            lambda: self.waveform.set_window(float(self.window_combo.currentData()))
        )
        tools.addWidget(self.window_combo)
        tools.addSpacing(8)
        tools.addWidget(QLabel("Gain"))
        self.gain_buttons: dict[float, QToolButton] = {}
        for gain in GAINS:
            button = QToolButton()
            button.setText(f"×{gain:g}")
            button.setCheckable(True)
            button.setChecked(gain == 1.0)
            button.setObjectName("RowAction")
            button.clicked.connect(lambda _c=False, g=gain: self.set_gain(g))
            self.gain_buttons[gain] = button
            tools.addWidget(button)
        self.waveform = WaveformView()
        self.waveform.channel_clicked.connect(self.toggle_channel)
        self.footer = QLabel()
        self.footer.setObjectName("Hint")
        self.footer.setWordWrap(True)
        wave_layout.addLayout(tools)
        wave_layout.addWidget(self.waveform, 1)
        wave_layout.addWidget(self.footer)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(side)
        body.addWidget(wave_panel, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 12, 24, 14)
        layout.setSpacing(8)
        layout.addLayout(top)
        layout.addLayout(titles)
        layout.addLayout(chips)
        layout.addWidget(bar)
        layout.addWidget(self.notice)
        layout.addLayout(body, 1)

        for widget in (self, self.channel_list, self.waveform.plot):
            widget.installEventFilter(self)

    # --- opening and closing ----------------------------------------------------

    def open_session(self, experiment_id: UUID) -> bool:
        """Start a live preview for one experiment. False if it no longer exists."""
        self.close_session()
        session = self._controller.open_live_session(experiment_id)
        experiment = self._controller.get(experiment_id)
        if session is None or experiment is None:
            return False
        self.session, self.experiment = session, experiment
        self.waveform.set_overlay("")
        self.attached = []
        self.unattached = []
        self._starved_shown = False
        self._show_pending()
        self.banner.clear_message()
        montage = session.montage
        d = experiment.details
        self.title_label.setText(d.title)
        self.context_chips["pilot"].setText(f"Pilot {d.pilot}")
        self.context_chips["id"].setText(f"ID {str(experiment.id)[:8]}")
        self.context_chips["id"].setToolTip(str(experiment.id))
        self.context_chips["layout"].setText(d.layout or "No layout")
        paradigm = " / ".join(f"{p.cue} → {p.task}" for p in d.paradigm)
        self.context_chips["paradigm"].setText(
            f"{len(d.paradigm)} cues" if d.paradigm else "Paradigm not configured"
        )
        self.context_chips["paradigm"].setToolTip(paradigm or "No cue/task pairs")
        self.context_chips["mode"].setText("Simulated acquisition")
        self.electrode_map.set_montage(montage, d.bad_electrodes)
        self.geometry_note.setText(montage.note)
        self.channel_list.clear()
        for index, electrode in enumerate(montage.electrodes, start=1):
            region = "" if electrode.region == "—" else f"   {electrode.region}"
            item = QListWidgetItem(f"{index:>2}  {electrode.label:<4}{region}")
            item.setData(Qt.ItemDataRole.UserRole, electrode.label)
            self.channel_list.addItem(item)
        self.waveform.configure(
            montage.labels,
            session.sample_rate_hz,
            float(self.window_combo.currentData()),
        )
        self.footer.setText(
            f"Source: synthetic generator — no device connected   ·   "
            f"{session.sample_rate_hz:g} Hz   ·   {montage.channel_count} ch   ·   "
            "amplitude in arbitrary display units, not a measurement"
        )
        self.select_channel(None)
        session.start()
        self._clock_start = time.monotonic()
        self._delivered = 0
        self._frames = 0
        if self.isVisible():
            self.timer.start()
        self._update_controls()
        return True

    def close_session(self) -> None:
        """Stop the timer and end the session (call after any recording is saved)."""
        self.timer.stop()
        if self.session is not None:
            finished = self.session.close()
            if finished is not None:  # never lose samples silently
                self._attach(finished)
        self.session = None
        self._update_controls()

    def request_back(self) -> bool:
        """Leave the page. A running recording is only stopped after confirmation."""
        if not self.prepare_to_leave():
            return False
        experiment = self.experiment
        note = self._leave_note()
        self.close_session()
        if experiment is not None:
            self.back_requested.emit(experiment.id, note)
        return True

    def prepare_to_leave(self) -> bool:
        """True if the page may be left (or the app closed) now.

        A running recording is stopped and attached only after asking; if
        recordings could not be attached, leaving drops them only after asking.
        """
        if self.session is not None and self.session.recording:
            if not self.confirm_stop(self):
                return False
            self.stop_recording()
        if self.unattached:
            count = len(self.unattached)
            text = (
                f"{count} recording(s) are not attached to this experiment "
                "(attaching failed or the recording was interrupted)."
            )
            if not self.confirm_discard(self, text):
                return False
            self.unattached = []
            self._show_pending()
        return True

    def _leave_note(self) -> str:
        count = len(self.attached)
        if count == 0:
            return ""
        return f"{count} recording(s) from the live session attached."

    def showEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().showEvent(event)
        if self.session is not None and not self.timer.isActive():
            self._restart_clock()
            self.timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt override)
        # No signal work while the page is not visible.
        self.timer.stop()
        super().hideEvent(event)

    # --- signal -----------------------------------------------------------------

    def _restart_clock(self) -> None:
        if self.session is not None:
            self._clock_start = time.monotonic()
            self._delivered = 0

    def _tick(self) -> None:
        session = self.session
        if session is None:
            self.timer.stop()
            return
        due = int((time.monotonic() - self._clock_start) * session.sample_rate_hz)
        count = due - self._delivered
        cap = int(MAX_CATCH_UP_S * session.sample_rate_hz)
        if count > cap:  # after a stall: skip ahead instead of a burst
            # That signal time is never generated: count it so it is visible.
            session.note_skipped(count - cap)
            self._delivered = due - cap
            count = cap
        self._delivered += max(0, count)
        self.pump(count)

    def pump(self, sample_count: int) -> None:
        """Advance the session by ``sample_count`` samples and redraw."""
        session = self.session
        if session is None or sample_count <= 0 or not session.streaming:
            self._update_stats()
            return
        packet = session.advance(sample_count)
        if session.state == SessionState.FAILED:
            self._source_failed()
            return
        # A short packet carries fewer samples than asked; None is a lost
        # packet of the full size (drawn as a gap).
        delivered = sample_count if packet is None else packet.shape[1]
        if delivered:
            self.waveform.push(packet, delivered)
            self.waveform.redraw()
        finished = session.take_finished()
        if finished is not None:
            self._attach(finished, limit=True)
            self._update_controls()
        self._check_starved()
        self._frames += 1
        if self._frames % LEVEL_EVERY_FRAMES == 0:
            self._update_levels()
        self._update_stats()

    def _source_failed(self) -> None:
        session = self.session
        assert session is not None
        self.timer.stop()
        self.waveform.set_overlay(f"✖  SOURCE STOPPED  ·  {session.failure}", "error")
        finished = session.take_finished()
        if finished is not None:  # interrupted recording: never auto-attached
            self.unattached.append(finished)
            self._show_pending()
            self.banner.show_message(
                "error",
                # The reason is in the overlay and the state pill; this line
                # is about the recording and what to do with it.
                f"Recording {finished.recording.file_name} ended early "
                f"({finished.recording.duration_s:.1f} s, "
                f"{finished.samples.shape[1]} samples) and was NOT attached. "
                "Attach it as a partial recording, or discard it.",
            )
        else:
            self.banner.show_message(
                "error",
                f"The signal source stopped ({session.failure}). "
                "Go back and reopen the live session to continue.",
            )
        self._update_controls()

    def _check_starved(self) -> None:
        session = self.session
        if session is None:
            return
        starved = session.starved_seconds >= STARVED_WARNING_S
        # Shown over the traces (and in the state pill), not as a banner: it
        # is transient and clears itself as soon as data arrives.
        if starved:
            self.waveform.set_overlay(
                f"⚠  NO DATA  ·  {session.starved_seconds:.1f} s without samples  ·  "
                "view and recording continue when data arrives",
                "warning",
            )
        elif self._starved_shown:
            self.waveform.set_overlay("")
        if starved != self._starved_shown:
            self._starved_shown = starved
            self._update_controls()

    def _update_levels(self) -> None:
        recent = self.waveform.recent(1.0)
        if recent.shape[1] == 0:
            return
        with np.errstate(invalid="ignore"):
            rms = np.sqrt(np.nanmean(np.square(recent), axis=1))
        rms = np.nan_to_num(rms)
        top = float(np.max(rms)) or 1.0
        self.electrode_map.set_levels(
            {
                label: float(value / top)
                for label, value in zip(self.waveform.labels, rms, strict=True)
            }
        )

    # --- actions ----------------------------------------------------------------

    def toggle_pause(self) -> None:
        if self.session is None:
            return
        try:
            if self.session.state == SessionState.PAUSED:
                self.session.resume()
                self._restart_clock()
            else:
                self.session.pause()
        except SessionError as exc:
            self.banner.show_message("warning", str(exc))
        self._update_controls()

    def toggle_recording(self) -> None:
        if self.session is not None and self.session.recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self) -> bool:
        if self.session is None:
            return False
        try:
            self.session.start_recording(self._controller.now())
        except SessionError as exc:
            self.banner.show_message("warning", str(exc))
            return False
        self.banner.clear_message()
        self._update_controls()
        return True

    def stop_recording(self) -> FinishedRecording | None:
        """Stop and attach. A second call does nothing (returns None)."""
        if self.session is None:
            return None
        finished = self.session.stop_recording()
        if finished is not None:
            self._attach(finished)
        self._update_controls()
        return finished

    def _attach(self, finished: FinishedRecording, limit: bool = False) -> bool:
        """Attach one recording. On failure it is kept in ``unattached``."""
        outcome = self._controller.attach_recording(finished)
        if outcome.experiment is None:
            # Identity, not ==: the dataclass holds a NumPy array.
            if not any(f is finished for f in self.unattached):
                self.unattached.append(finished)
            self._show_pending()
            self.banner.show_message(
                "error",
                f"Recording {finished.recording.file_name} NOT attached: "
                f"{outcome.failure.rstrip('.')}. Its samples are kept; "
                "try again or discard it.",
            )
            return False
        self.unattached = [f for f in self.unattached if f is not finished]
        self._show_pending()
        self.experiment = outcome.experiment
        if not outcome.unchanged:
            self.attached.append(finished)
        r = finished.recording
        prefix = "Size limit reached: recording stopped and" if limit else "Recording"
        lost = f", {finished.lost_samples} lost" if finished.lost_samples else ""
        self.banner.show_message(
            "success",
            f"{prefix} {r.file_name} ({r.duration_s:.1f} s, "
            f"{finished.samples.shape[1]} samples × {r.channel_count} ch{lost}) "
            f"attached to “{outcome.experiment.details.title}” "
            f"(revision {outcome.experiment.revision}).",
        )
        return True

    def attach_unattached(self) -> None:
        """Try again to attach every waiting recording (oldest first)."""
        for finished in list(self.unattached):
            if not self._attach(finished):
                break
        self._update_controls()

    def discard_unattached(self) -> None:
        count = len(self.unattached)
        self.unattached = []
        self._show_pending()
        self.banner.show_message("warning", f"{count} recording(s) discarded.")
        self._update_controls()

    def _show_pending(self) -> None:
        count = len(self.unattached)
        self.pending_row.setVisible(count > 0)
        partial = any(not f.complete for f in self.unattached)
        label = "Attach partial recording" if partial else "Attach recording"
        self.attach_button.setText(label if count <= 1 else f"{label}s ({count})")

    def set_gain(self, gain: float) -> None:
        for value, button in self.gain_buttons.items():
            button.setChecked(value == gain)
        self.waveform.set_gain(gain)

    def toggle_channel(self, label: str) -> None:
        """Click on the selected channel clears it, as in the concept."""
        self.select_channel(None if label == self.selected_channel else label)

    @property
    def selected_channel(self) -> str | None:
        return self.waveform.selected

    def select_channel(self, label: str | None) -> None:
        """One selection for map, list, traces and read-out."""
        self.waveform.set_selected(label)
        self.electrode_map.set_selected(label)
        self.channel_list.blockSignals(True)
        self.channel_list.clearSelection()
        for row in range(self.channel_list.count()):
            item = self.channel_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == label:
                item.setSelected(True)
                self.channel_list.setCurrentRow(row)
        self.channel_list.blockSignals(False)
        self._update_readout(label)

    def _update_readout(self, label: str | None) -> None:
        montage = self.session.montage if self.session else None
        if label is None or montage is None:
            self.readout.setText(
                "No channel selected. Click a channel in the map, the list or "
                "the waveform — all three highlight together."
            )
            self.readout.setProperty("selected", "false")
            self.selected_chip.setText("—")
        else:
            index = montage.labels.index(label)
            electrode = montage.electrodes[index]
            where = (
                f"{electrode.region} · {electrode.hemisphere}"
                if electrode.region != "—"
                else "Generic simulation channel"
            )
            bad = " · marked bad" if label in self.electrode_map.bad else ""
            self.readout.setText(
                f"<b style='font-size:18px'>{label}</b>&nbsp;&nbsp;{where}<br>"
                f"Trace row {index + 1} of {montage.channel_count} · synthetic{bad}"
            )
            self.readout.setProperty("selected", "true")
            self.selected_chip.setText(label)
        refresh_style(self.readout)

    def step_selection(self, step: int) -> None:
        if self.session is None:
            return
        labels = self.session.montage.labels
        current = self.selected_channel
        if current is None:
            index = 0 if step > 0 else len(labels) - 1
        else:
            index = (labels.index(current) + step) % len(labels)
        self.select_channel(labels[index])

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            key = event.key()
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.step_selection(1 if key == Qt.Key.Key_Down else -1)
                return True
            if key == Qt.Key.Key_Escape:
                self.select_channel(None)
                return True
        return super().eventFilter(watched, event)

    # --- display ----------------------------------------------------------------

    def _update_controls(self) -> None:
        session = self.session
        state = session.state if session else SessionState.INACTIVE
        recording = state == SessionState.RECORDING
        paused = state == SessionState.PAUSED
        pill_text, pill_kind = {
            SessionState.PREVIEW: ("● PREVIEW (SIM)", "live"),
            SessionState.PAUSED: ("❚❚ PAUSED", "paused"),
            SessionState.RECORDING: ("● PREVIEW (SIM)", "live"),
            SessionState.INACTIVE: ("INACTIVE", ""),
            SessionState.FAILED: ("✖ SOURCE STOPPED", "recording"),
        }[state]
        if self._starved_shown and state in (
            SessionState.PREVIEW,
            SessionState.RECORDING,
        ):
            pill_text, pill_kind = "⚠ NO DATA", "paused"
        self.state_pill.setText(pill_text)
        self.state_pill.setProperty("kind", pill_kind)
        refresh_style(self.state_pill)
        self.record_button.setText(
            "■  Stop recording" if recording else "●  Start recording"
        )
        self.record_button.setObjectName("StopRecord" if recording else "Record")
        refresh_style(self.record_button)
        failed = state == SessionState.FAILED
        self.record_button.setEnabled(session is not None and not paused and not failed)
        self.pause_button.setText("Resume" if paused else "Pause")
        self.pause_button.setEnabled(
            session is not None and not recording and not failed
        )
        self.back_button.setToolTip(
            "Stops the recording (after asking) and returns to the experiment"
            if recording
            else "Back to the experiment"
        )
        self._update_stats()

    def _update_stats(self) -> None:
        session = self.session
        if session is None:
            for value in self.stats.values():
                value.setText("–")
            self.rec_pill.setText("NOT RECORDING")
            return
        rate = session.sample_rate_hz
        self.stats["elapsed"].setText(format_clock(session.samples_streamed / rate))
        self.stats["rec"].setText(format_clock(session.recorded_seconds))
        self.stats["samples"].setText(
            f"{session.recorded_samples:,}" if session.recording else "–"
        )
        self.stats["rate"].setText(f"{rate:g} Hz")
        self.stats["channels"].setText(str(session.montage.channel_count))
        self.stats["lost"].setText(f"{session.lost_samples / rate:.1f} s")
        self.stats["skipped"].setText(f"{session.skipped_samples / rate:.1f} s")
        self.stats["count"].setText(str(len(self.attached)))
        if session.recording:
            text, kind = f"● REC {format_clock(session.recorded_seconds)}", "recording"
        elif self.unattached:
            partial = any(not f.complete for f in self.unattached)
            text = "PARTIAL · NOT ATTACHED" if partial else "NOT ATTACHED"
            kind = "paused"
        else:
            text, kind = "NOT RECORDING", ""
        self.rec_pill.setText(text)
        if self.rec_pill.property("kind") != kind:
            self.rec_pill.setProperty("kind", kind)
            refresh_style(self.rec_pill)

    def apply_theme(self) -> None:
        self.waveform.apply_theme()
        self.waveform.redraw()
        self.electrode_map.update()
