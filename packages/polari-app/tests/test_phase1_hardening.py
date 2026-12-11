"""December phase 1: failure paths, source scenarios, recording integrity, lifecycle.

Each test names the behaviour it protects. Tests marked "regression" failed
against the pre-hardening backup (2026-12-08); the others pin behaviour that
already existed but had no test.
"""

import dataclasses
import datetime as dt
from collections.abc import Callable, Sequence
from uuid import uuid4

import numpy as np
import pytest
from polari_app.acquisition.session import (
    LiveSession,
    LiveSettings,
    RecordingSampleStore,
    SessionError,
    SessionState,
    check_packet,
)
from polari_app.controller import ExperimentController
from polari_app.experiment import Experiment, RawResults
from polari_app.experiment.repository import (
    InMemoryExperimentRepository,
    RepositoryError,
)
from polari_app.experiment.samples import SAMPLE_IDS, sample_experiments
from polari_app.experiment.validation import to_raw
from polari_app.gui.main_window import MainWindow
from polari_app.signals.montage import Montage, generic_montage, montage_for_layout
from polari_app.signals.synthetic import EegLikeSource
from PySide6.QtWidgets import QLineEdit
from pytestqt.qtbot import QtBot

NOW = dt.datetime(2026, 12, 8, 10, 0, tzinfo=dt.UTC)
PARTIAL = SAMPLE_IDS["partial"]


# --- test doubles --------------------------------------------------------------


class FlakyRepository(InMemoryExperimentRepository):
    """The in-memory store with switchable failures (fault injection)."""

    def __init__(self, experiments: list[Experiment] | None = None) -> None:
        self.fail_add = False
        self.fail_update = False
        self.updates = 0
        super().__init__(experiments)

    def add(self, experiment: Experiment) -> None:
        if self.fail_add:
            raise RepositoryError("simulated storage failure")
        super().add(experiment)

    def update(self, experiment: Experiment) -> None:
        if self.fail_update:
            raise RepositoryError("simulated storage failure")
        super().update(experiment)
        self.updates += 1


class ScriptedSource:
    """A source that plays a script of per-call behaviours, then streams.

    Script items: an int k (return k samples of a ramp), None (lost packet),
    an Exception (raise it), or an array (return it as is).
    """

    def __init__(self, channels: int, script: Sequence[object] | None = None) -> None:
        self.channels = channels
        self.script = list(script or [])
        self.sent = 0

    @property
    def channel_count(self) -> int:
        return self.channels

    @property
    def samples_sent(self) -> int:
        return self.sent

    def _ramp(self, k: int) -> np.ndarray:
        values = np.arange(self.sent, self.sent + k, dtype=np.float64)
        self.sent += k
        return np.tile(values, (self.channels, 1)) + np.arange(self.channels)[:, None]

    def next_packet(self, sample_count: int) -> np.ndarray | None:
        step = self.script.pop(0) if self.script else sample_count
        if isinstance(step, BaseException):
            raise step
        if step is None:
            self.sent += sample_count
            return None
        if isinstance(step, np.ndarray):
            return step
        assert isinstance(step, int)
        return self._ramp(min(step, sample_count))


def scripted(
    script: Sequence[object],
) -> Callable[[Montage, LiveSettings], ScriptedSource]:
    def factory(montage: Montage, _settings: LiveSettings) -> ScriptedSource:
        return ScriptedSource(montage.channel_count, list(script))

    return factory


def make_window(
    qtbot: QtBot,
    settings: LiveSettings | None = None,
    answers: dict[str, bool] | None = None,
) -> tuple[MainWindow, FlakyRepository, list[str]]:
    answers = answers if answers is not None else {}
    asked: list[str] = []

    def confirm_stop(_parent: object) -> bool:
        asked.append("stop")
        return answers.get("stop", True)

    def confirm_discard(_parent: object, _text: str) -> bool:
        asked.append("discard")
        return answers.get("discard", True)

    repository = FlakyRepository(sample_experiments())
    controller = ExperimentController(
        repository, clock=lambda: NOW, live_settings=settings
    )
    window = MainWindow(controller, confirm_stop, confirm_discard)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window, repository, asked


def fill_new(window: MainWindow) -> None:
    form = window.editor.form
    form.line_edits["title"].setText("Phase 1 failure test")
    form.line_edits["pilot"].setText("p31")
    form.text_edits["purpose"].setPlainText("Synthetic.")
    form.date_input.set_text("01-12-2026")
    form.tiredness_input.set_value(4)


# --- repository and controller failures -----------------------------------------


def test_failed_create_keeps_input_and_stays_on_the_form(qtbot: QtBot) -> None:
    window, repository, _ = make_window(qtbot)
    window.show_new()
    fill_new(window)
    repository.fail_add = True
    outcome = window.editor.submit()
    assert outcome.experiment is None
    assert window.current_page == "editor"
    assert "Not saved" in window.editor.banner.text()
    assert window.editor.form.line_edits["title"].text() == "Phase 1 failure test"
    assert len(window.controller.list_experiments()) == 7
    repository.fail_add = False
    assert window.editor.submit().experiment is not None  # retry works


def test_duplicate_identity_is_refused() -> None:
    repository = InMemoryExperimentRepository(sample_experiments())
    stored = repository.get(PARTIAL)
    assert stored is not None
    with pytest.raises(RepositoryError, match="exists"):
        repository.add(dataclasses.replace(stored, revision=9))
    assert repository.get(PARTIAL) == stored


def test_failed_edit_keeps_input_and_revision(qtbot: QtBot) -> None:
    window, repository, _ = make_window(qtbot)
    before = window.controller.get(PARTIAL)
    window.show_edit(PARTIAL)
    window.editor.form.line_edits["experimenter"].setText("Changed")
    repository.fail_update = True
    outcome = window.editor.submit()
    assert outcome.failure
    assert window.current_page == "editor"
    assert window.editor.form.line_edits["experimenter"].text() == "Changed"
    assert window.controller.get(PARTIAL) == before


def test_stale_edit_is_refused_instead_of_overwriting(qtbot: QtBot) -> None:
    # regression: before phase 1 the form silently replaced the newer change.
    window, _repository, _ = make_window(qtbot)
    window.show_edit(PARTIAL)
    form = window.editor.form
    form.line_edits["experimenter"].setText("From the form")
    stored = window.controller.get(PARTIAL)
    assert stored is not None
    elsewhere = dataclasses.replace(stored.details, experimenter="Changed elsewhere")
    other = window.controller.edit_details(PARTIAL, to_raw(elsewhere))
    assert other.experiment is not None
    outcome = window.editor.submit()
    assert outcome.conflict
    assert outcome.experiment is None
    assert form.line_edits["experimenter"].text() == "From the form"
    latest = window.controller.get(PARTIAL)
    assert latest is not None
    assert latest.details.experimenter == "Changed elsewhere"
    assert "changed after you opened" in window.editor.banner.text()


def test_a_recording_meanwhile_is_not_a_config_conflict(qtbot: QtBot) -> None:
    window, _repository, _ = make_window(qtbot)
    window.show_edit(PARTIAL)
    window.editor.form.line_edits["experimenter"].setText("After recording")
    session = window.controller.open_live_session(PARTIAL)
    assert session is not None
    session.start()
    session.start_recording(NOW)
    session.advance(20)
    finished = session.stop_recording()
    assert finished is not None
    assert window.controller.attach_recording(finished).experiment is not None
    outcome = window.editor.submit()
    assert outcome.experiment is not None
    assert outcome.experiment.recordings[-1] == finished.recording  # kept


def test_failed_results_and_comment_keep_input(qtbot: QtBot) -> None:
    window, repository, _ = make_window(qtbot)
    window.show_details(PARTIAL)
    details = window.details
    accuracy = details.result_inputs["best_accuracy"]
    assert isinstance(accuracy, QLineEdit)
    accuracy.setText("0.42")
    repository.fail_update = True
    details.save_results()
    assert "Not saved" in details.results_banner.text()
    assert accuracy.text() == "0.42"
    details.comment_author.setText("A")
    details.comment_text.setText("kept")
    details.add_comment()
    assert "simulated storage failure" in details.comment_message.text()
    assert details.comment_text.text() == "kept"


def test_many_operations_on_one_experiment_keep_everything(qtbot: QtBot) -> None:
    window, _repository, _ = make_window(qtbot)
    c = window.controller
    start = c.get(PARTIAL)
    assert start is not None
    c.edit_results(PARTIAL, RawResults(best_accuracy="0.5"))
    c.add_comment(PARTIAL, "A", "one")
    window.show_live(PARTIAL)
    window.live.start_recording()
    window.live.pump(25)
    window.live.stop_recording()
    c.add_comment(PARTIAL, "B", "two")
    end = c.get(PARTIAL)
    assert end is not None
    assert end.revision == start.revision + 4
    assert end.results.best_accuracy == 0.5
    assert [x.text for x in end.comments][-2:] == ["one", "two"]
    assert len(end.recordings) == len(start.recordings) + 1
    assert end.details == start.details


# --- recording attachment failures -------------------------------------------------


def test_failed_attach_keeps_the_recording_for_retry(qtbot: QtBot) -> None:
    # regression: before phase 1 the samples were dropped after the error.
    window, repository, _ = make_window(qtbot)
    window.show_live(PARTIAL)
    live = window.live
    live.start_recording()
    live.pump(50)
    repository.fail_update = True
    finished = live.stop_recording()
    assert finished is not None
    assert len(live.unattached) == 1
    assert live.pending_row.isVisible()
    assert "NOT attached" in live.banner.text()
    assert live.stats["count"].text() == "0"
    repository.fail_update = False
    live.attach_button.click()
    assert live.unattached == []
    assert not live.pending_row.isVisible()
    stored = window.controller.get(PARTIAL)
    assert stored is not None
    assert [r.id for r in stored.recordings].count(finished.recording.id) == 1
    live.attach_unattached()  # nothing left: no duplicate
    stored_again = window.controller.get(PARTIAL)
    assert stored_again is not None
    assert stored_again.revision == stored.revision


def test_leaving_with_unattached_recordings_asks(qtbot: QtBot) -> None:
    window, repository, asked = make_window(qtbot, answers={"discard": False})
    window.show_live(PARTIAL)
    window.live.start_recording()
    window.live.pump(25)
    repository.fail_update = True
    window.live.stop_recording()
    assert not window.live.request_back()  # Cancel: stay, keep the samples
    assert asked == ["discard"]
    assert window.current_page == "live"
    assert len(window.live.unattached) == 1
    window.live.confirm_discard = lambda _p, _t: True
    assert window.live.request_back()
    assert window.current_page == "details"


def test_discard_button_drops_waiting_recordings(qtbot: QtBot) -> None:
    window, repository, _ = make_window(qtbot)
    window.show_live(PARTIAL)
    window.live.start_recording()
    window.live.pump(25)
    repository.fail_update = True
    window.live.stop_recording()
    window.live.discard_button.click()
    assert window.live.unattached == []
    assert "discarded" in window.live.banner.text()


def test_attach_to_a_missing_experiment_is_kept_not_lost(qtbot: QtBot) -> None:
    window, _repository, _ = make_window(qtbot)
    window.show_live(PARTIAL)
    session = window.live.session
    assert session is not None
    session.experiment_id = uuid4()  # the experiment disappeared meanwhile
    window.live.start_recording()
    window.live.pump(10)
    window.live.stop_recording()
    assert len(window.live.unattached) == 1
    assert "no longer exists" in window.live.banner.text()


# --- source scenarios (no Qt) ---------------------------------------------------


def session_with(script: Sequence[object], channels: int = 4) -> LiveSession:
    montage = generic_montage(channels)
    source = ScriptedSource(channels, script)
    session = LiveSession(uuid4(), montage, source=source)
    session.start()
    return session


def test_variable_packet_sizes_are_collected_as_delivered() -> None:
    s = session_with([10, 3, 7, 10])
    s.start_recording(NOW)
    packets = [s.advance(10) for _ in range(4)]
    finished = s.stop_recording()
    assert finished is not None
    widths = [p.shape[1] for p in packets if p is not None]
    assert widths == [10, 3, 7, 10]
    assert finished.samples.shape == (4, 30)
    assert s.unavailable_samples == 10  # 7 + 3 asked but not delivered
    assert s.lost_samples == 0
    # order and channel identity: the ramp continues without gaps per channel
    assert np.array_equal(finished.samples[2], np.arange(30, dtype=np.float32) + 2)


def test_temporary_absence_is_not_packet_loss() -> None:
    s = session_with([0, 0, 0, 5])
    s.advance(100)
    s.advance(100)
    assert s.starved_seconds == pytest.approx(200 / 250)
    s.advance(100)
    s.advance(5)
    assert s.starved_seconds == 0
    assert s.lost_samples == 0
    assert s.unavailable_samples == 300


def test_lost_packets_are_nan_in_the_recording() -> None:
    s = session_with([5, None, 5])
    s.start_recording(NOW)
    for _ in range(3):
        s.advance(5)
    finished = s.stop_recording()
    assert finished is not None
    assert finished.lost_samples == 5
    assert np.isnan(finished.samples[:, 5:10]).all()
    assert not np.isnan(finished.samples[:, :5]).any()


def test_source_exception_interrupts_the_recording() -> None:
    # regression: the exception escaped and the recording later looked complete.
    s = session_with([5, 5, OSError("unplugged")])
    s.start_recording(NOW)
    s.advance(5)
    s.advance(5)
    assert s.advance(5) is None
    assert s.state == SessionState.FAILED
    assert "OSError: unplugged" in s.failure
    finished = s.take_finished()
    assert finished is not None
    assert not finished.complete
    assert finished.recording.file_name.endswith("-partial")
    assert finished.samples.shape[1] == 10
    assert s.take_finished() is None
    assert s.stop_recording() is None
    with pytest.raises(SessionError, match="source stopped"):
        s.start_recording(NOW)


@pytest.mark.parametrize(
    "packet",
    [
        np.zeros((3, 5)),  # wrong channel count
        np.zeros((4, 9)),  # more samples than asked
        np.zeros(5),  # not 2-D
        np.array([["a"] * 5] * 4),  # not numeric
    ],
)
def test_malformed_packets_stop_the_session_safely(packet: np.ndarray) -> None:
    # regression: a wrong shape crashed the waveform and the collector.
    s = session_with([packet])
    s.start_recording(NOW)
    assert s.advance(5) is None
    assert s.state == SessionState.FAILED
    assert "malformed packet" in s.failure
    assert check_packet(packet, 4, 5)


@pytest.mark.parametrize(
    ("channels", "rate"), [(8, 250.0), (32, 250.0), (32, 500.0), (32, 1000.0)]
)
def test_channel_counts_and_rates(channels: int, rate: float) -> None:
    montage = generic_montage(channels)
    source = EegLikeSource(
        tuple((e.label, e.x, e.y) for e in montage.electrodes), sample_rate_hz=rate
    )
    s = LiveSession(uuid4(), montage, sample_rate_hz=rate, source=source)
    s.start()
    s.start_recording(NOW)
    step = int(rate // 25)
    for _ in range(25):  # one second of signal
        s.advance(step)
    finished = s.stop_recording()
    assert finished is not None
    assert finished.samples.shape == (channels, int(rate))
    assert finished.recording.duration_s == pytest.approx(1.0)
    assert finished.recording.sample_rate_hz == rate
    assert finished.labels == montage.labels


def test_repeated_sessions_are_independent() -> None:
    durations = []
    for seed in range(5):
        s = LiveSession(uuid4(), montage_for_layout("bci_layout"), seed=seed)
        s.start()
        s.start_recording(NOW)
        s.advance(seed + 1)
        finished = s.close()
        assert finished is not None
        assert s.state == SessionState.INACTIVE
        durations.append(finished.samples.shape[1])
    assert durations == [1, 2, 3, 4, 5]


def test_sample_store_eviction_is_shown_as_not_loaded(qtbot: QtBot) -> None:
    window, _repository, _ = make_window(qtbot)
    window.controller.samples = RecordingSampleStore(max_bytes=1)
    window.show_live(PARTIAL)
    for _ in range(2):
        window.live.start_recording()
        window.live.pump(25)
        window.live.stop_recording()
    assert len(window.controller.samples) == 1  # the older one was dropped
    window.live.request_back()
    table = window.details.recordings_table
    first_new = table.rowCount() - 2
    table.selectRow(first_new)
    assert "only the metadata is stored" in window.details.samples_note.text()
    table.selectRow(table.rowCount() - 1)
    assert "in memory" not in window.details.samples_note.text()
    assert "samples" in window.details.samples_note.text()


# --- live page: failures, starvation, limits, timing --------------------------------


def test_source_failure_in_the_gui_is_explicit(qtbot: QtBot) -> None:
    settings = LiveSettings(source_factory=scripted([8, 8, RuntimeError("cable")]))
    window, _repository, _ = make_window(qtbot, settings)
    window.show_live(PARTIAL)
    live = window.live
    live.start_recording()
    for _ in range(3):
        live.pump(8)
    assert not live.timer.isActive()
    assert "SOURCE STOPPED" in live.state_pill.text()
    assert "NOT attached" in live.banner.text()
    assert not live.record_button.isEnabled()
    assert live.attach_button.text() == "Attach partial recording"
    before = window.controller.get(PARTIAL)
    assert before is not None
    live.attach_button.click()  # explicit choice to keep the partial data
    after = window.controller.get(PARTIAL)
    assert after is not None
    assert after.recordings[-1].file_name.endswith("-partial")
    assert after.recordings[-1].duration_s == 16 / 250
    assert live.request_back()


def test_source_failure_during_preview_has_nothing_to_attach(qtbot: QtBot) -> None:
    settings = LiveSettings(source_factory=scripted([RuntimeError("boom")]))
    window, _repository, _ = make_window(qtbot, settings)
    window.show_live(PARTIAL)
    window.live.pump(8)
    assert window.live.unattached == []
    assert "reopen the live session" in window.live.banner.text()


def test_no_data_warning_appears_and_clears(qtbot: QtBot) -> None:
    settings = LiveSettings(source_factory=scripted([0] * 12 + [10]))
    window, _repository, _ = make_window(qtbot, settings)
    window.show_live(PARTIAL)
    live = window.live
    for _ in range(12):
        live.pump(25)  # 12 x 0.1 s without data
    assert "NO DATA" in live.state_pill.text()
    # Final MVP: shown over the waveform instead of a separate banner.
    overlay = live.waveform.overlay
    assert overlay.isVisibleTo(live)
    assert "NO DATA" in overlay.text()
    assert overlay.property("kind") == "warning"
    live.pump(10)
    assert "NO DATA" not in live.state_pill.text()
    assert not overlay.isVisibleTo(live)
    assert live.stats["lost"].text() == "0.0 s"


def test_recording_limit_finishes_and_attaches_once(qtbot: QtBot) -> None:
    window, _repository, _ = make_window(qtbot, LiveSettings(max_recording_s=0.2))
    window.show_live(PARTIAL)
    live = window.live
    live.start_recording()
    for _ in range(10):
        live.pump(10)
    session = live.session
    assert session is not None
    assert not session.recording
    assert "Size limit reached" in live.banner.text()
    stored = window.controller.get(PARTIAL)
    assert stored is not None
    assert stored.recordings[-1].duration_s == pytest.approx(0.2)
    assert len(live.attached) == 1


def test_gui_stall_is_counted_as_skipped(qtbot: QtBot) -> None:
    # regression: skipped signal time after a stall was not measurable.
    window, _repository, _ = make_window(qtbot)
    window.show_live(PARTIAL)
    live = window.live
    live._clock_start -= 5.0  # simulate a 5 s stall of the event loop
    live._tick()
    session = live.session
    assert session is not None
    assert session.samples_streamed == 250  # at most 1 s is generated
    assert session.skipped_samples == pytest.approx(1000, abs=10)
    assert live.stats["skipped"].text() == "4.0 s"


def test_display_controls_do_not_touch_recorded_samples(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, _repository, _ = make_window(qtbot)
    window.show_live(SAMPLE_IDS["three_cue_legs_mentalab"])
    live = window.live
    session = live.session
    assert session is not None
    live.start_recording()
    delivered = []
    original = session.advance

    def spy(n: int) -> np.ndarray | None:
        packet = original(n)
        if packet is not None:
            delivered.append(packet.copy())
        return packet

    monkeypatch.setattr(session, "advance", spy)
    actions = [
        lambda: live.set_gain(4.0),
        lambda: live.window_combo.setCurrentIndex(0),
        lambda: live.select_channel("C3"),
        window.toggle_theme,
        lambda: window.resize(1100, 720),
        lambda: live.window_combo.setCurrentIndex(2),
        window.toggle_theme,
    ]
    for action in actions:
        live.pump(10)
        action()
        live.pump(10)
    finished = live.stop_recording()
    assert finished is not None
    expected = np.concatenate(delivered, axis=1).astype(np.float32)
    assert np.array_equal(finished.samples, expected)


def test_repeated_open_and_close_keeps_one_timer(qtbot: QtBot) -> None:
    window, _repository, _ = make_window(qtbot)
    for name in ["partial", "demo_zeros", "four_cue_training"] * 4:
        window.show_live(SAMPLE_IDS[name])
        window.live.pump(10)
        assert window.live.timer.isActive()
        assert window.live.request_back()
        assert not window.live.timer.isActive()
    assert window.live.timer.receivers("2timeout()") == 1
    assert window.live.session is None


def test_cancelled_close_keeps_recording_running(qtbot: QtBot) -> None:
    from PySide6.QtGui import QCloseEvent

    window, _repository, asked = make_window(qtbot, answers={"stop": False})
    window.show_live(PARTIAL)
    window.live.start_recording()
    window.live.pump(10)
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()
    assert asked == ["stop"]
    session = window.live.session
    assert session is not None
    assert session.recording
    window.live.pump(10)
    assert session.recorded_samples == 20


def test_disabled_record_button_does_not_look_ready(qtbot: QtBot) -> None:
    # regression: the #Record style overrode :disabled after a source failure.
    from polari_app.gui.style import current_theme

    settings = LiveSettings(source_factory=scripted([RuntimeError("boom")]))
    window, _repository, _ = make_window(qtbot, settings)
    window.show_live(PARTIAL)
    window.live.pump(8)
    button = window.live.record_button
    assert not button.isEnabled()
    image = button.grab().toImage()
    text_pixels = {
        image.pixelColor(x, y).name()
        for x in range(image.width())
        for y in range(image.height())
    }
    assert current_theme().recording not in text_pixels
