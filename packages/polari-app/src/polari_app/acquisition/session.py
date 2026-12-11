"""A live session: one experiment, one signal source, recordings. No Qt.

The session is runtime state only; nothing here is saved. It is driven from
the outside by ``advance(n)`` (the GUI calls it from a timer with the number
of samples that are due), so tests can step it deterministically.

Data flow per ``advance``::

    source.next_packet(n) ──► returned to the caller (the live view draws it)
                         └──► RecordingCollector (only while recording)

The view keeps its own bounded sweep buffer; the collector keeps every
sample from "Start recording" to "Stop recording" and nothing from before.
"""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from uuid import UUID, uuid4

import numpy as np

from polari_app.experiment.models import Recording
from polari_app.signals.montage import Montage
from polari_app.signals.synthetic import EegLikeSource

DEFAULT_SAMPLE_RATE_HZ = 250.0
MAX_RECORDING_S = 600.0
"""MVP limit per simulated recording (10 min). At 250 Hz and 32 channels the
float32 samples take about 19 MB; the recording is finished automatically
when the limit is reached."""


class SampleSource(Protocol):
    """What the session needs from a signal source (synthetic now, a device later).

    ``next_packet(n)`` asks for up to ``n`` samples per channel and returns:

    * a ``(channel_count, k)`` array with ``0 <= k <= n``. ``k < n`` means only
      ``k`` samples were available (``k == 0``: nothing available right now);
    * ``None``: a packet of ``n`` samples was lost (time moved on without data);
    * an exception: the source failed. The session stops using it.

    The short-packet case was added in December phase 1; existing sources that
    always return ``n`` samples or ``None`` still satisfy the contract.
    """

    @property
    def channel_count(self) -> int: ...

    @property
    def samples_sent(self) -> int: ...

    def next_packet(self, sample_count: int) -> np.ndarray | None: ...


@dataclass(frozen=True, slots=True)
class LiveSettings:
    """How live sessions are created. Defaults are what users get.

    Tests and development measurements change these (e.g. 32 channels at
    1000 Hz, a 0.2 s recording limit, packet loss, a failing source). The
    higher rates are synthetic stress settings, not supported hardware.
    """

    sample_rate_hz: float = DEFAULT_SAMPLE_RATE_HZ
    max_recording_s: float = MAX_RECORDING_S
    seed: int = 0
    packet_loss: float = 0.0
    channel_count: int | None = None
    """None: channels come from the experiment's layout; a number: a generic
    simulation montage with that many channels."""
    source_factory: Callable[[Montage, LiveSettings], SampleSource] | None = None
    """None: the synthetic ``EegLikeSource``."""


class SessionState(StrEnum):
    INACTIVE = "inactive"
    """Not started yet, or closed."""
    PREVIEW = "preview"
    """Signal is shown; nothing is kept."""
    PAUSED = "paused"
    """Preview frozen (only possible while not recording)."""
    RECORDING = "recording"
    """Signal is shown and every sample is collected."""
    FAILED = "failed"
    """The source raised or sent a malformed packet; the session is stopped.
    A new session (reopening the live page) starts with a new source."""


class SessionError(Exception):
    """An action that is not allowed in the current state. Meant for the user."""


def check_packet(packet: np.ndarray, channel_count: int, requested: int) -> str:
    """Why a packet is unusable, or "" if it is fine."""
    if not isinstance(packet, np.ndarray) or packet.ndim != 2:
        return "packet is not a 2-D array"
    if packet.shape[0] != channel_count:
        return f"packet has {packet.shape[0]} channels, expected {channel_count}"
    if packet.shape[1] > requested:
        return f"packet has {packet.shape[1]} samples, at most {requested} were asked"
    if not np.issubdtype(packet.dtype, np.number):
        return f"packet has non-numeric dtype {packet.dtype}"
    return ""


PARTIAL_SUFFIX = "-partial"


def is_partial_label(file_name: str) -> bool:
    """True for a recording that ended early (source failure).

    The Recording schema has no "partial" field, so this reads the label
    ``_finish`` writes. A durable flag would need a schema decision.
    """
    return file_name.endswith(PARTIAL_SUFFIX)


@dataclass(frozen=True, slots=True)
class FinishedRecording:
    """A completed recording: the metadata for the experiment plus the samples."""

    experiment_id: UUID
    recording: Recording
    samples: np.ndarray
    """``(channels, samples)`` float32; lost samples are NaN."""
    labels: tuple[str, ...]
    lost_samples: int
    hit_limit: bool
    interrupted: str = ""
    """Why the recording ended early (source failure), or "" if it ended
    normally. An interrupted recording is never attached automatically."""

    @property
    def complete(self) -> bool:
        return not self.interrupted


class RecordingCollector:
    """Collects packets up to a fixed number of samples per channel."""

    def __init__(self, channel_count: int, max_samples: int) -> None:
        if max_samples < 1:
            raise ValueError("max_samples must be at least 1")
        self._channels = channel_count
        self._max = max_samples
        self._chunks: list[np.ndarray] = []
        self._count = 0
        self.lost = 0

    @property
    def sample_count(self) -> int:
        return self._count

    @property
    def full(self) -> bool:
        return self._count >= self._max

    def append(self, packet: np.ndarray | None, sample_count: int) -> None:
        """Add one packet; a lost packet (None) is kept as NaN so time stays right."""
        room = self._max - self._count
        if room <= 0:
            return
        take = min(sample_count, room)
        if packet is None:
            chunk = np.full((self._channels, take), np.nan, dtype=np.float32)
            self.lost += take
        else:
            chunk = np.asarray(packet[:, :take], dtype=np.float32)
        self._chunks.append(chunk)
        self._count += take

    def samples(self) -> np.ndarray:
        if not self._chunks:
            return np.empty((self._channels, 0), dtype=np.float32)
        return np.concatenate(self._chunks, axis=1)


class LiveSession:
    """Runtime state of the live view for exactly one experiment."""

    def __init__(
        self,
        experiment_id: UUID,
        montage: Montage,
        sample_rate_hz: float = DEFAULT_SAMPLE_RATE_HZ,
        source: SampleSource | None = None,
        max_recording_s: float = MAX_RECORDING_S,
        seed: int = 0,
    ) -> None:
        self.experiment_id = experiment_id
        """Fixed for the life of the session: recordings can only go here."""
        self.montage = montage
        self.sample_rate_hz = sample_rate_hz
        self.source: SampleSource = source or EegLikeSource(
            tuple((e.label, e.x, e.y) for e in montage.electrodes),
            sample_rate_hz=sample_rate_hz,
            seed=seed,
        )
        if self.source.channel_count != montage.channel_count:
            raise ValueError("source and montage have different channel counts")
        self.max_recording_samples = int(max_recording_s * sample_rate_hz)
        self.state = SessionState.INACTIVE
        self.lost_samples = 0
        """Samples of packets the source reported lost (``None``)."""
        self.unavailable_samples = 0
        """Samples asked for but not delivered (short packets)."""
        self.skipped_samples = 0
        """Signal time the caller chose not to request (e.g. after a GUI stall)."""
        self.failure = ""
        """Why the source stopped (state FAILED), else ""."""
        self.recordings_made = 0
        self._starved = 0
        self._collector: RecordingCollector | None = None
        self._recording_started: dt.datetime | None = None
        self._finished_by_limit: FinishedRecording | None = None

    # --- state ------------------------------------------------------------------

    @property
    def streaming(self) -> bool:
        return self.state in (SessionState.PREVIEW, SessionState.RECORDING)

    @property
    def recording(self) -> bool:
        return self.state == SessionState.RECORDING

    @property
    def samples_streamed(self) -> int:
        return self.source.samples_sent

    @property
    def recorded_samples(self) -> int:
        return self._collector.sample_count if self._collector else 0

    @property
    def recorded_seconds(self) -> float:
        """Duration of the current recording, from the sample count (not the clock)."""
        return self.recorded_samples / self.sample_rate_hz

    @property
    def starved_seconds(self) -> float:
        """How long the source has delivered nothing in a row (signal time)."""
        return self._starved / self.sample_rate_hz

    def note_skipped(self, sample_count: int) -> None:
        """Record signal time that was not requested at all (GUI stall catch-up)."""
        self.skipped_samples += max(0, sample_count)

    def start(self) -> None:
        if self.state == SessionState.INACTIVE:
            self.state = SessionState.PREVIEW

    def pause(self) -> None:
        if self.state == SessionState.RECORDING:
            raise SessionError("Stop the recording before pausing the preview.")
        if self.state == SessionState.PREVIEW:
            self.state = SessionState.PAUSED

    def resume(self) -> None:
        if self.state == SessionState.PAUSED:
            self.state = SessionState.PREVIEW

    # --- signal -----------------------------------------------------------------

    def advance(self, sample_count: int) -> np.ndarray | None:
        """Read up to ``sample_count`` samples per channel.

        Returns the packet (possibly shorter than asked, see ``SampleSource``),
        or None when paused, failed or the packet was lost.

        While recording, the packet is also collected. When the collector is
        full the recording is finished automatically; ``take_finished``
        returns it once. If the source raises or sends a malformed packet the
        session goes to FAILED and a running recording is finished as
        *interrupted* (also via ``take_finished``).
        """
        if not self.streaming or sample_count <= 0:
            return None
        try:
            packet = self.source.next_packet(sample_count)
        except Exception as exc:  # the source is an external boundary
            self._fail(f"{type(exc).__name__}: {exc}")
            return None
        if packet is None:
            self.lost_samples += sample_count
            delivered = sample_count
        else:
            problem = check_packet(packet, self.montage.channel_count, sample_count)
            if problem:
                self._fail(f"malformed packet: {problem}")
                return None
            delivered = packet.shape[1]
            self.unavailable_samples += sample_count - delivered
        self._starved = self._starved + sample_count if delivered == 0 else 0
        if self._collector is not None and delivered:
            self._collector.append(packet, delivered)
            if self._collector.full:
                self._finished_by_limit = self._finish(hit_limit=True)
        return packet

    def _fail(self, reason: str) -> None:
        self.failure = reason
        if self._collector is not None:
            self._finished_by_limit = self._finish(hit_limit=False, interrupted=reason)
        self.state = SessionState.FAILED

    # --- recording --------------------------------------------------------------

    def start_recording(self, now: dt.datetime) -> None:
        if self.state == SessionState.RECORDING:
            raise SessionError("A recording is already running.")
        if self.state == SessionState.FAILED:
            raise SessionError(
                f"The signal source stopped ({self.failure}). Reopen the live session."
            )
        if self.state != SessionState.PREVIEW:
            raise SessionError("Start or resume the live preview first.")
        self._collector = RecordingCollector(
            self.montage.channel_count, self.max_recording_samples
        )
        self._recording_started = now
        self.state = SessionState.RECORDING

    def stop_recording(self) -> FinishedRecording | None:
        """Finish the running recording. None if there is none (e.g. a second Stop).

        The duration comes from the collected samples, not the wall clock.
        """
        if self._collector is None:
            return None
        return self._finish(hit_limit=False)

    def take_finished(self) -> FinishedRecording | None:
        """A recording finished by the size limit or a source failure.

        Handed out exactly once.
        """
        finished, self._finished_by_limit = self._finished_by_limit, None
        return finished

    def close(self) -> FinishedRecording | None:
        """End the session. A running recording is finished and returned."""
        finished = self.stop_recording()
        self.state = SessionState.INACTIVE
        return finished

    def _finish(self, hit_limit: bool, interrupted: str = "") -> FinishedRecording:
        collector, started = self._collector, self._recording_started
        assert collector is not None
        assert started is not None
        self._collector = None
        self._recording_started = None
        self.state = SessionState.PREVIEW
        self.recordings_made += 1
        samples = collector.samples()
        # The Recording schema has no "partial" field; the label says it, so an
        # interrupted recording is never mistaken for a complete one if a user
        # chooses to attach it (see LIVE page). A durable flag is a team decision.
        suffix = PARTIAL_SUFFIX if interrupted else ""
        recording = Recording(
            id=uuid4(),
            file_name=(
                f"sim-{started:%Y%m%d-%H%M%S}-{self.recordings_made:02d}{suffix}"
            ),
            started_at=started,
            duration_s=samples.shape[1] / self.sample_rate_hz,
            sample_rate_hz=self.sample_rate_hz,
            channel_count=self.montage.channel_count,
        )
        return FinishedRecording(
            experiment_id=self.experiment_id,
            recording=recording,
            samples=samples,
            labels=self.montage.labels,
            lost_samples=collector.lost,
            hit_limit=hit_limit,
            interrupted=interrupted,
        )


@dataclass(frozen=True, slots=True)
class StoredSamples:
    labels: tuple[str, ...]
    sample_rate_hz: float
    samples: np.ndarray


class RecordingSampleStore:
    """Raw samples of recordings, kept in memory beside the experiment JSON.

    The experiment only stores the ``Recording`` metadata; the samples are
    looked up here by ``Recording.id``. Bounded: when the total size passes
    ``max_bytes`` the oldest samples are dropped (the metadata stays). A file
    or WebDAV based store can replace this later.
    """

    def __init__(self, max_bytes: int = 256 * 1024 * 1024) -> None:
        self._max_bytes = max_bytes
        self._items: dict[UUID, StoredSamples] = {}

    def put(self, recording_id: UUID, stored: StoredSamples) -> None:
        self._items[recording_id] = stored
        while self.total_bytes > self._max_bytes and len(self._items) > 1:
            oldest = next(iter(self._items))
            del self._items[oldest]

    def get(self, recording_id: UUID) -> StoredSamples | None:
        return self._items.get(recording_id)

    @property
    def total_bytes(self) -> int:
        return sum(item.samples.nbytes for item in self._items.values())

    def __len__(self) -> int:
        return len(self._items)
