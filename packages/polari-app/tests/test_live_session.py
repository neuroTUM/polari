"""Final weekly MVP, phases 2/3: live session, simulated recordings, electrode map.

The session is stepped with ``pump(n)`` / ``advance(n)`` instead of waiting
for the timer, so nothing here depends on wall-clock timing.
"""

import dataclasses
import datetime as dt
from uuid import uuid4

import numpy as np
import pytest
from polari_app.acquisition.session import (
    LiveSession,
    RecordingCollector,
    RecordingSampleStore,
    SessionError,
    SessionState,
    StoredSamples,
)
from polari_app.controller import ExperimentController
from polari_app.experiment import experiment_from_json, experiment_to_json
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import SAMPLE_IDS, sample_experiments
from polari_app.gui.main_window import MainWindow
from polari_app.signals.montage import (
    POSITIONS_10_20,
    Geometry,
    generic_montage,
    montage_for_layout,
)
from polari_app.signals.synthetic import EegLikeSource
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCloseEvent
from pytestqt.qtbot import QtBot

NOW = dt.datetime(2026, 11, 25, 10, 0, tzinfo=dt.UTC)


def make_window(qtbot: QtBot, answer: bool = True) -> tuple[MainWindow, list[int]]:
    """A window whose "stop the recording?" question answers ``answer``."""
    asked: list[int] = []

    def confirm(_parent: object) -> bool:
        asked.append(1)
        return answer

    repository = InMemoryExperimentRepository(sample_experiments())
    window = MainWindow(
        ExperimentController(repository, clock=lambda: NOW), confirm_stop=confirm
    )
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.overview.state != "loading")
    return window, asked


def open_live(window: MainWindow, name: str = "partial") -> None:
    window.show_details(SAMPLE_IDS[name])
    window.details.live_button.click()
    assert window.current_page == "live"


# --- montage -------------------------------------------------------------------------


def test_known_layouts_use_labelled_illustrative_positions() -> None:
    small = montage_for_layout("bci_layout")
    big = montage_for_layout("Mentalab32Ch")
    assert small.geometry == big.geometry == Geometry.ILLUSTRATIVE
    assert small.channel_count == 8
    assert big.channel_count == 32
    assert set(big.labels) == set(POSITIONS_10_20)
    assert "not configured" in big.note


@pytest.mark.parametrize("layout", ["", "Lab cap 24", "mentalab32ch "])
def test_unknown_layouts_get_the_generic_montage(layout: str) -> None:
    montage = montage_for_layout(layout)
    assert montage.geometry == Geometry.GENERIC
    assert montage.labels[0] == "Ch1"  # never invented 10-20 names
    assert "not a real layout" in montage.note


# --- synthetic source ------------------------------------------------------------


def test_source_is_deterministic_and_channels_differ() -> None:
    montage = montage_for_layout("bci_layout")
    positions = tuple((e.label, e.x, e.y) for e in montage.electrodes)
    a = EegLikeSource(positions, seed=3).next_packet(500)
    b = EegLikeSource(positions, seed=3).next_packet(500)
    assert a is not None
    assert b is not None
    assert np.array_equal(a, b)
    assert a.shape == (8, 500)
    rms = np.sqrt(np.mean(a**2, axis=1))
    assert np.ptp(rms) > 0.05  # channels are distinguishable


def test_lost_packets_keep_time_moving() -> None:
    source = EegLikeSource((("C3", -0.4, 0.0),), packet_loss=1.0)
    assert source.next_packet(25) is None
    assert source.samples_sent == 25


# --- session (no Qt) -----------------------------------------------------------------


def session(max_recording_s: float = 600.0) -> LiveSession:
    montage = montage_for_layout("bci_layout")
    return LiveSession(uuid4(), montage, seed=1, max_recording_s=max_recording_s)


def test_preview_does_not_collect() -> None:
    s = session()
    s.start()
    for _ in range(50):
        s.advance(10)
    assert s.state == SessionState.PREVIEW
    assert s.recorded_samples == 0
    assert s.stop_recording() is None


def test_recording_collects_only_after_start() -> None:
    s = session()
    s.start()
    s.advance(300)  # before the recording: not kept
    s.start_recording(NOW)
    packets = [s.advance(10) for _ in range(25)]
    finished = s.stop_recording()
    assert finished is not None
    expected = np.concatenate([p for p in packets if p is not None], axis=1)
    assert finished.samples.shape == (8, 250)
    assert np.allclose(finished.samples, expected.astype(np.float32))
    r = finished.recording
    assert (r.duration_s, r.sample_rate_hz, r.channel_count) == (1.0, 250.0, 8)
    assert r.started_at == NOW
    assert finished.labels == montage_for_layout("bci_layout").labels


def test_lost_packets_are_recorded_as_nan() -> None:
    montage = generic_montage(4)
    source = EegLikeSource(
        tuple((e.label, e.x, e.y) for e in montage.electrodes), packet_loss=1.0
    )
    s = LiveSession(uuid4(), montage, source=source)
    s.start()
    s.start_recording(NOW)
    s.advance(20)
    finished = s.stop_recording()
    assert finished is not None
    assert finished.lost_samples == 20
    assert np.isnan(finished.samples).all()


def test_second_start_and_second_stop_are_refused() -> None:
    s = session()
    s.start()
    s.start_recording(NOW)
    with pytest.raises(SessionError):
        s.start_recording(NOW)
    assert s.stop_recording() is not None
    assert s.stop_recording() is None  # no duplicate


def test_pause_is_refused_while_recording() -> None:
    s = session()
    s.start()
    s.start_recording(NOW)
    with pytest.raises(SessionError):
        s.pause()
    s.stop_recording()
    s.pause()
    assert s.advance(10) is None  # paused: nothing generated
    with pytest.raises(SessionError):
        s.start_recording(NOW)


def test_recording_stops_at_the_size_limit_exactly_once() -> None:
    s = session(max_recording_s=0.2)  # 50 samples
    s.start()
    s.start_recording(NOW)
    for _ in range(10):
        s.advance(8)
    assert s.state == SessionState.PREVIEW  # finished by itself, preview goes on
    finished = s.take_finished()
    assert finished is not None
    assert finished.hit_limit
    assert finished.samples.shape[1] == 50
    assert s.take_finished() is None


def test_collector_is_bounded() -> None:
    collector = RecordingCollector(2, max_samples=30)
    for _ in range(10):
        collector.append(np.ones((2, 8)), 8)
    assert collector.sample_count == 30
    assert collector.samples().shape == (2, 30)


def test_sample_store_drops_oldest_beyond_its_budget() -> None:
    store = RecordingSampleStore(max_bytes=1000)
    ids = [uuid4() for _ in range(3)]
    for recording_id in ids:
        samples = np.zeros((2, 50), dtype=np.float32)  # 400 bytes
        store.put(recording_id, StoredSamples(("a", "b"), 250.0, samples))
    assert store.get(ids[0]) is None
    assert store.get(ids[2]) is not None
    assert store.total_bytes <= 1000


# --- controller --------------------------------------------------------------------


def controller() -> ExperimentController:
    repository = InMemoryExperimentRepository(sample_experiments())
    return ExperimentController(repository, clock=lambda: NOW)


def record(c: ExperimentController, experiment_id, samples: int = 100):  # noqa: ANN001, ANN201
    s = c.open_live_session(experiment_id)
    assert s is not None
    s.start()
    s.start_recording(NOW)
    s.advance(samples)
    finished = s.stop_recording()
    assert finished is not None
    return finished


def test_attach_is_exactly_once_and_keeps_metadata() -> None:
    c = controller()
    experiment_id = SAMPLE_IDS["partial"]
    before = c.get(experiment_id)
    assert before is not None
    finished = record(c, experiment_id)
    first = c.attach_recording(finished)
    again = c.attach_recording(finished)
    after = c.get(experiment_id)
    assert after is not None
    assert first.experiment is not None
    assert again.unchanged
    assert after.recordings == (*before.recordings, finished.recording)
    assert after.revision == before.revision + 1
    assert after.details == before.details  # configuration untouched
    assert after.results == before.results
    stored = c.samples.get(finished.recording.id)
    assert stored is not None
    assert np.array_equal(stored.samples, finished.samples)


def test_recording_goes_to_the_session_experiment_only() -> None:
    c = controller()
    finished = record(c, SAMPLE_IDS["partial"])
    c.attach_recording(finished)
    for name, experiment_id in SAMPLE_IDS.items():
        experiment = c.get(experiment_id)
        assert experiment is not None
        ids = {r.id for r in experiment.recordings}
        assert (finished.recording.id in ids) == (name == "partial")


def test_attached_recording_survives_json_without_samples() -> None:
    c = controller()
    finished = record(c, SAMPLE_IDS["demo_zeros"])
    outcome = c.attach_recording(finished)
    assert outcome.experiment is not None
    text = experiment_to_json(outcome.experiment)
    assert "samples" not in text  # raw samples stay out of the metadata JSON
    loaded = experiment_from_json(text)
    assert not isinstance(loaded, list)
    assert loaded.recordings[-1] == finished.recording


def test_attach_to_a_deleted_experiment_fails_clearly() -> None:
    c = controller()
    finished = record(c, SAMPLE_IDS["partial"])
    orphan = dataclasses.replace(finished, experiment_id=uuid4())
    outcome = c.attach_recording(orphan)
    assert outcome.experiment is None
    assert "no longer exists" in outcome.failure


# --- GUI ------------------------------------------------------------------------------


def test_opening_the_live_session_shows_the_experiment(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window, "three_cue_legs_mentalab")
    live = window.live
    experiment = window.controller.get(SAMPLE_IDS["three_cue_legs_mentalab"])
    assert experiment is not None
    assert live.session is not None
    assert live.session.experiment_id == experiment.id
    assert live.title_label.text() == experiment.details.title
    assert live.context_chips["pilot"].text() == f"Pilot {experiment.details.pilot}"
    assert live.context_chips["layout"].text() == "Mentalab32Ch"
    assert live.channel_list.count() == 32
    assert live.timer.isActive()
    assert "not configured" in live.geometry_note.text()


def test_preview_alone_attaches_nothing(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    before = window.controller.get(SAMPLE_IDS["partial"])
    open_live(window)
    for _ in range(100):
        window.live.pump(8)
    assert window.live.request_back()
    assert window.controller.get(SAMPLE_IDS["partial"]) == before
    assert window.current_page == "details"


def test_record_stop_attach_and_view(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    live = window.live
    live.pump(100)
    live.record_button.click()  # start
    assert live.session is not None
    assert live.session.recording
    for _ in range(25):
        live.pump(10)
    assert live.stats["samples"].text() == "250"
    live.record_button.click()  # stop
    assert not live.session.recording
    assert "attached" in live.banner.text()
    experiment = window.controller.get(SAMPLE_IDS["partial"])
    assert experiment is not None
    recording = experiment.recordings[-1]
    assert recording.duration_s == 1.0
    live.back_button.click()
    assert window.current_page == "details"
    assert window.details.tabs.currentIndex() == 2  # Recordings
    table = window.details.recordings_table
    assert table.rowCount() == len(experiment.recordings)
    last = table.item(table.rowCount() - 1, 0)
    assert last is not None
    assert last.text() == recording.file_name
    assert window.details.recording_view.labels == live.waveform.labels


def test_repeated_recordings_under_one_experiment(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    before = window.controller.get(SAMPLE_IDS["partial"])
    assert before is not None
    open_live(window)
    live = window.live
    for _ in range(3):
        assert live.start_recording()
        live.pump(50)
        assert live.stop_recording() is not None
        assert live.stop_recording() is None  # repeated stop: nothing more
    after = window.controller.get(SAMPLE_IDS["partial"])
    assert after is not None
    assert len(after.recordings) == len(before.recordings) + 3
    assert len({r.id for r in after.recordings}) == len(after.recordings)
    assert live.stats["count"].text() == "3"


def test_leaving_while_recording_asks_and_can_be_cancelled(qtbot: QtBot) -> None:
    window, asked = make_window(qtbot, answer=False)
    open_live(window)
    window.live.start_recording()
    window.live.pump(40)
    assert not window.live.request_back()
    assert asked == [1]
    assert window.current_page == "live"
    assert window.live.session is not None
    assert window.live.session.recording  # still recording


def test_leaving_while_recording_saves_after_yes(qtbot: QtBot) -> None:
    window, asked = make_window(qtbot, answer=True)
    open_live(window)
    window.live.start_recording()
    window.live.pump(40)
    assert window.live.request_back()
    assert asked == [1]
    experiment = window.controller.get(SAMPLE_IDS["partial"])
    assert experiment is not None
    assert experiment.recordings[-1].duration_s == 40 / 250
    assert window.current_page == "details"
    assert not window.live.timer.isActive()


def test_closing_the_window_during_recording(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot, answer=False)
    open_live(window)
    window.live.start_recording()
    window.live.pump(20)
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted()  # "Cancel": keep running
    window.live.confirm_stop = lambda _p: True
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()
    assert window.live.session is None
    assert not window.live.timer.isActive()
    experiment = window.controller.get(SAMPLE_IDS["partial"])
    assert experiment is not None
    assert experiment.recordings[-1].duration_s == 20 / 250


def test_reopening_does_not_start_a_second_loop(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    first = window.live.session
    window.live.request_back()
    open_live(window, "demo_zeros")
    assert window.live.session is not first
    assert window.live.session is not None
    assert window.live.session.experiment_id == SAMPLE_IDS["demo_zeros"]
    assert window.live.timer.isActive()
    # One QTimer per page, connected once: reopening reuses it.
    assert window.live.timer.receivers("2timeout()") == 1


def test_timer_stops_when_the_page_is_hidden(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    window.hide()
    assert not window.live.timer.isActive()


def test_waveform_buffer_is_bounded(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    for _ in range(200):  # 40 s at 250 Hz
        window.live.pump(50)
    assert window.live.waveform.buffer.shape == (8, 2500)


def test_pause_freezes_and_resume_continues(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    live = window.live
    live.pump(20)
    live.pause_button.click()
    streamed = live.session.samples_streamed if live.session else 0
    live.pump(20)
    assert live.session is not None
    assert live.session.samples_streamed == streamed
    assert not live.record_button.isEnabled()
    live.pause_button.click()
    live.pump(20)
    assert live.session.samples_streamed == streamed + 20


# --- selection -------------------------------------------------------------------


def test_map_click_selects_everywhere(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    live = window.live
    center = live.electrode_map.electrode_center("C3")
    assert center is not None
    qtbot.mouseClick(
        live.electrode_map, Qt.MouseButton.LeftButton, pos=center.toPoint()
    )
    assert live.selected_channel == "C3"
    assert live.waveform.selected == "C3"
    assert live.electrode_map.selected == "C3"
    current = live.channel_list.currentItem()
    assert current is not None
    assert current.data(Qt.ItemDataRole.UserRole) == "C3"
    assert "C3" in live.readout.text()
    qtbot.mouseClick(
        live.electrode_map, Qt.MouseButton.LeftButton, pos=center.toPoint()
    )
    assert live.selected_channel is None  # second click clears


def test_list_and_waveform_select_the_map(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    live = window.live
    item = live.channel_list.item(5)
    assert item is not None
    live.channel_list.itemClicked.emit(item)
    assert live.electrode_map.selected == item.data(Qt.ItemDataRole.UserRole)
    live.waveform.channel_clicked.emit("Fz")
    assert live.electrode_map.selected == "Fz"
    assert live.waveform.channel_at(len(live.waveform.labels) - 1) == "Fz"


def test_arrow_keys_and_escape(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    live = window.live
    qtbot.keyClick(live, Qt.Key.Key_Down)
    assert live.selected_channel == "Fz"
    qtbot.keyClick(live, Qt.Key.Key_Down)
    assert live.selected_channel == "C3"
    qtbot.keyClick(live, Qt.Key.Key_Up)
    assert live.selected_channel == "Fz"
    qtbot.keyClick(live, Qt.Key.Key_Escape)
    assert live.selected_channel is None


def test_bad_electrodes_are_marked_on_the_map(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    experiment = window.controller.get(SAMPLE_IDS["three_cue_hands_bad_electrodes"])
    assert experiment is not None
    open_live(window, "three_cue_hands_bad_electrodes")
    bad = window.live.electrode_map.bad
    assert bad  # e.g. F3, C3, P3 in the fixture
    stored = {b.casefold() for b in experiment.details.bad_electrodes or ()}
    assert {b.casefold() for b in bad} <= stored


def test_map_levels_follow_the_signal(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    for _ in range(12):
        window.live.pump(25)
    levels = window.live.electrode_map.levels
    assert set(levels) == set(window.live.waveform.labels)
    assert max(levels.values()) == pytest.approx(1.0)


def test_map_hover_does_not_crash(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    center = window.live.electrode_map.electrode_center("Cz")
    assert center is not None
    qtbot.mouseMove(window.live.electrode_map, center.toPoint())
    qtbot.mouseMove(window.live.electrode_map, QPoint(2, 2))


def test_theme_switch_in_the_live_page(qtbot: QtBot) -> None:
    window, _asked = make_window(qtbot)
    open_live(window)
    window.live.pump(100)
    window.toggle_theme()
    window.live.pump(10)
    window.toggle_theme()
    assert window.current_page == "live"
