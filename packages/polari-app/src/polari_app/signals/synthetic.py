"""Synthetic EEG-like data for the live view and simulated recordings.

Pure numpy, no Qt and no hardware. The GUI asks for one packet at a time
from a timer. ``packet_loss`` drops packets at random to show how gaps look.
"""

from dataclasses import dataclass, field

import numpy as np

ALPHA_HZ = 10.0
NOISE_LEVEL = 0.35


@dataclass
class SyntheticEeg:
    """Endless multi-channel signal: a 10 Hz rhythm plus noise per channel."""

    channel_count: int
    sample_rate_hz: float
    packet_loss: float = 0.0
    """Probability (0 to 1) that a packet is lost."""
    seed: int = 0
    _sample: int = field(default=0, init=False)
    _rng: np.random.Generator = field(init=False, repr=False)
    _phase: np.ndarray = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if self.channel_count < 1:
            raise ValueError("channel_count must be at least 1")
        if self.sample_rate_hz <= 0:
            raise ValueError("sample_rate_hz must be positive")
        if not 0.0 <= self.packet_loss <= 1.0:
            raise ValueError("packet_loss must be between 0 and 1")
        self._rng = np.random.default_rng(self.seed)
        self._phase = self._rng.uniform(0, 2 * np.pi, size=(self.channel_count, 1))

    @property
    def samples_sent(self) -> int:
        """Samples per channel produced so far, lost ones included."""
        return self._sample

    def next_packet(self, sample_count: int) -> np.ndarray | None:
        """``(channel_count, sample_count)`` floats, or None if the packet is lost.

        Time always moves on, also for a lost packet, so gaps stay visible.
        """
        start = self._sample
        self._sample += sample_count
        if self._rng.random() < self.packet_loss:
            return None
        t = np.arange(start, start + sample_count) / self.sample_rate_hz
        rhythm = np.sin(2 * np.pi * ALPHA_HZ * t + self._phase)
        noise = self._rng.normal(0.0, NOISE_LEVEL, (self.channel_count, sample_count))
        return rhythm + noise


TAU = 2 * np.pi


@dataclass
class EegLikeSource:
    """Synthetic EEG-*like* traces that differ by electrode position.

    A port of the JS UI concept's sweep engine (``src/sim/engine.ts``) to
    numpy: an alpha rhythm that is stronger towards the back of the head, a
    mu rhythm on C3/C4, some beta, slow drift, low-pass noise and occasional
    blink-like dips on frontal channels. It only exists so that channels look
    different in the live view; it is not a physiological model and the
    amplitudes are arbitrary display units, not microvolts.
    """

    positions: tuple[tuple[str, float, float], ...]
    """``(label, x, y)`` per channel, y towards the nose (see ``montage``)."""
    sample_rate_hz: float = 250.0
    packet_loss: float = 0.0
    seed: int = 0
    _sample: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        if not self.positions:
            raise ValueError("at least one channel is needed")
        if self.sample_rate_hz <= 0:
            raise ValueError("sample_rate_hz must be positive")
        if not 0.0 <= self.packet_loss <= 1.0:
            raise ValueError("packet_loss must be between 0 and 1")
        self._rng = np.random.default_rng(self.seed)
        count = len(self.positions)
        y = np.array([p[2] for p in self.positions])
        posterior = np.clip((-y + 0.1) / 0.9, 0, 1)
        frontal = np.clip((y - 0.25) / 0.55, 0, 1)
        mu = np.array([0.45 if p[0] in ("C3", "C4") else 0.12 for p in self.positions])
        self._alpha_amp = (0.25 + 0.75 * posterior)[:, None]
        self._alpha_hz = (9.5 + self._rng.random(count) * 1.2)[:, None]
        self._mu_amp = mu[:, None]
        self._beta_amp = (0.08 + self._rng.random(count) * 0.06)[:, None]
        self._beta_hz = (18 + self._rng.random(count) * 6)[:, None]
        self._blink_amp = 2.6 * frontal
        self._phases = self._rng.random((6, count, 1)) * TAU
        self._lp1 = np.zeros(count)
        self._lp2 = np.zeros(count)
        self._next_blink = 1.5 + self._rng.random() * 4
        self._blink_start = -10.0

    @property
    def channel_count(self) -> int:
        return len(self.positions)

    @property
    def samples_sent(self) -> int:
        """Samples per channel produced so far, lost ones included."""
        return self._sample

    def next_packet(self, sample_count: int) -> np.ndarray | None:
        """``(channels, sample_count)`` floats, or None if the packet is lost."""
        start = self._sample
        self._sample += sample_count
        t = np.arange(start, start + sample_count) / self.sample_rate_hz
        noise = self._rng.uniform(-1, 1, (self.channel_count, sample_count))
        # The noise filters and blinks keep state, so they also run for a lost
        # packet: the signal after a gap continues as if time went on.
        lp1 = np.empty_like(noise)
        lp2 = np.empty_like(noise)
        for k in range(sample_count):
            self._lp1 += 0.06 * (noise[:, k] - self._lp1)
            self._lp2 += 0.45 * (noise[:, k] - self._lp2)
            lp1[:, k] = self._lp1
            lp2[:, k] = self._lp2
        blink = np.zeros(sample_count)
        for k, tk in enumerate(t):
            if tk >= self._next_blink:
                self._blink_start = tk
                self._next_blink = tk + 4 + self._rng.random() * 5
            bt = tk - self._blink_start
            if bt < 0.4:
                blink[k] = np.sin(np.pi * bt / 0.4) ** 2
        if self._rng.random() < self.packet_loss:
            return None
        p = self._phases
        alpha_env = 0.55 + 0.45 * np.sin(TAU * 0.12 * t + p[0])
        mu_env = 0.5 + 0.5 * np.sin(TAU * 0.19 * t + p[1])
        return (
            self._alpha_amp * alpha_env * np.sin(TAU * self._alpha_hz * t + p[2])
            + self._mu_amp * mu_env * np.sin(TAU * 11.5 * t + p[3])
            + self._beta_amp * np.sin(TAU * self._beta_hz * t + p[4])
            + 0.18 * np.sin(TAU * 6 * t + p[5])
            + 0.3 * np.sin(TAU * 0.33 * t + p[0] * 2)
            + 1.9 * lp1
            + 0.3 * lp2
            + 0.06 * noise
            - self._blink_amp[:, None] * blink
        )
