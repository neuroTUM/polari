"""Electrode positions for the live view. Pure Python, no Qt.

No layout in this project has verified electrode coordinates yet. The
positions below are *illustrative*: rough top-down 10-20 positions, the
same kind the PySide6 playground (``ex08_head_map.py``) and the JS UI concept
(``src/data/channels.ts``) use. They are labelled as such wherever they are
shown, and a layout nobody has described gets a clearly named generic
simulation montage instead of invented 10-20 names.

Coordinates: unit head circle, x to the right, y towards the nose (+1).
"""

import math
from dataclasses import dataclass
from enum import StrEnum

from polari_app.experiment.vocabulary import KNOWN_LAYOUTS


class Geometry(StrEnum):
    ILLUSTRATIVE = "illustrative"
    """Rough 10-20 positions; the real headset geometry is not configured."""
    GENERIC = "generic"
    """Evenly spaced simulation positions; no relation to any headset."""


@dataclass(frozen=True, slots=True)
class Electrode:
    label: str
    x: float
    y: float

    @property
    def region(self) -> str:
        """Lobe-style region name from a 10-20 label (generic ones: "—")."""
        prefixes = (
            ("Fp", "Frontopolar"),
            ("AF", "Anterior frontal"),
            ("FC", "Fronto-central"),
            ("CP", "Centro-parietal"),
            ("PO", "Parieto-occipital"),
            ("F", "Frontal"),
            ("T", "Temporal"),
            ("C", "Central"),
            ("P", "Parietal"),
            ("O", "Occipital"),
        )
        for prefix, name in prefixes:
            if self.label.startswith(prefix):
                return name
        return "—"

    @property
    def hemisphere(self) -> str:
        last = self.label[-1:]
        if last == "z":
            return "Midline"
        if last.isdigit() and self.region != "—":
            return "Left" if int(last) % 2 == 1 else "Right"
        return "—"


@dataclass(frozen=True, slots=True)
class Montage:
    name: str
    geometry: Geometry
    electrodes: tuple[Electrode, ...]
    note: str
    """Shown next to the map: what these positions are and what they are not."""

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(e.label for e in self.electrodes)

    @property
    def channel_count(self) -> int:
        return len(self.electrodes)


# Rough 10-20 positions, as in the playground's ex08 (y towards the nose).
# fmt: off
POSITIONS_10_20: dict[str, tuple[float, float]] = {
    "Fp1": (-0.25, 0.76), "Fp2": (0.25, 0.76), "AF3": (-0.27, 0.58),
    "AF4": (0.27, 0.58), "F7": (-0.65, 0.47), "F3": (-0.33, 0.42),
    "Fz": (0.0, 0.40), "F4": (0.33, 0.42), "F8": (0.65, 0.47),
    "FC5": (-0.55, 0.20), "FC1": (-0.18, 0.20), "FC2": (0.18, 0.20),
    "FC6": (0.55, 0.20), "T7": (-0.80, 0.0), "C3": (-0.40, 0.0),
    "Cz": (0.0, 0.0), "C4": (0.40, 0.0), "T8": (0.80, 0.0),
    "CP5": (-0.55, -0.20), "CP1": (-0.18, -0.20), "CP2": (0.18, -0.20),
    "CP6": (0.55, -0.20), "P7": (-0.65, -0.47), "P3": (-0.33, -0.42),
    "Pz": (0.0, -0.40), "P4": (0.33, -0.42), "P8": (0.65, -0.47),
    "PO3": (-0.27, -0.58), "PO4": (0.27, -0.58), "O1": (-0.25, -0.76),
    "Oz": (0.0, -0.80), "O2": (0.25, -0.76),
}
# fmt: on

# Which illustrative channels each known layout shows. The channel sets are
# assumptions for the simulation (8 channels for bci_layout, as in the JS
# concept; 32 for Mentalab32Ch, as its name says), not confirmed hardware facts.
LAYOUT_CHANNELS: dict[str, tuple[str, ...]] = {
    "bci_layout": ("Fz", "C3", "Cz", "C4", "P3", "Pz", "P4", "Oz"),
    "Mentalab32Ch": tuple(POSITIONS_10_20),
}
assert set(LAYOUT_CHANNELS) == set(KNOWN_LAYOUTS)

GENERIC_CHANNEL_COUNT = 8
ILLUSTRATIVE_NOTE = (
    "Illustrative 10–20 positions for the simulation. The real {layout} "
    "geometry is not configured."
)
CUSTOM_NOTE = "Custom layout — electrode geometry not configured."
NO_LAYOUT_NOTE = "No layout set — electrode geometry not configured."
GENERIC_NOTE = "Generic simulation montage: evenly spaced channels, not a real layout."


def layout_geometry_note(layout: str) -> str:
    """One line about what is known of a layout's electrode geometry."""
    name = layout.strip()
    if not name:
        return NO_LAYOUT_NOTE
    if name in LAYOUT_CHANNELS:
        return ILLUSTRATIVE_NOTE.format(layout=name)
    return CUSTOM_NOTE


def montage_for_layout(layout: str) -> Montage:
    """The montage the live view uses for an experiment's layout."""
    name = layout.strip()
    labels = LAYOUT_CHANNELS.get(name)
    if labels is not None:
        electrodes = tuple(Electrode(n, *POSITIONS_10_20[n]) for n in labels)
        return Montage(
            name,
            Geometry.ILLUSTRATIVE,
            electrodes,
            ILLUSTRATIVE_NOTE.format(layout=name),
        )
    return generic_montage()


def generic_montage(count: int = GENERIC_CHANNEL_COUNT) -> Montage:
    """``Ch1``..``ChN`` on a ring: a stand-in that cannot be mistaken for 10-20."""
    electrodes = tuple(
        Electrode(
            f"Ch{i + 1}",
            round(0.6 * math.sin(2 * math.pi * i / count), 4),
            round(0.6 * math.cos(2 * math.pi * i / count), 4),
        )
        for i in range(count)
    )
    return Montage("Generic simulation", Geometry.GENERIC, electrodes, GENERIC_NOTE)
