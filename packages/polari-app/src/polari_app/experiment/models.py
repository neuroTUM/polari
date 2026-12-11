"""Data models for an experiment.

An experiment goes through three shapes:

* ``RawExperiment``: what the "New Experiment" form gives us, plain strings
  (and real ``bool`` values for checkboxes).
* ``ExperimentDetails``: the same form after ``validate`` checked it.
* ``Experiment``: a stored experiment, the details plus id, revision,
  timestamps, recordings, comments and results.

``RawResults``/``ExperimentResults`` hold the results that are filled in after
a session (training metrics, general assessment).

All models are frozen. To change one, build a new object (see ``lifecycle``).
"""

import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

SCHEMA_VERSION = 3
"""Version of the stored JSON layout. Bump it when the layout changes.

* Version 2 added the Notion configuration fields to ``details`` and the
  ``results`` object.
* Version 3 replaced the two lists ``cues``/``tasks`` with one list of
  cue/task pairs (``paradigm``) and made ``bad_electrodes`` nullable, so
  "not recorded" (``null``) and "none" (``[]``) are different values.

Older files can still be loaded (see ``serialization.SUPPORTED_SCHEMA_VERSIONS``).
"""


class Severity(StrEnum):
    """How bad a ``FieldError`` is.

    ``ERROR`` blocks saving. ``WARNING`` is shown to the user but saving is
    still allowed.
    """

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class FieldError:
    """One problem with one field, phrased so the user knows how to fix it.

    ``validate`` only returns errors. Warnings use the same class with
    ``severity=Severity.WARNING`` (see ``validation.check_warnings``).
    """

    field: str
    message: str
    severity: Severity = Severity.ERROR

    @property
    def is_warning(self) -> bool:
        return self.severity is Severity.WARNING

    def __str__(self) -> str:
        return f"{self.field}: {self.message}"


@dataclass(frozen=True, slots=True)
class CueTaskPair:
    """One row of the paradigm: the cue shown to the pilot and the task it means.

    The mapping is specific to each experiment (one experiment pairs
    "arrow left" with LEFT HAND MI, another with LEFT LEG MI), so there is
    no global cue -> task table.
    """

    cue: str
    task: str


@dataclass(frozen=True, slots=True)
class RawExperiment:
    """Unchecked form input.

    Every value is the text the user typed, except checkboxes, which are
    already real ``bool`` values, and ``paradigm``, which holds the typed
    (cue, task) rows of the paradigm editor in order. ``bad_electrodes`` is
    comma-separated text the way Notion shows it: empty means "not
    recorded", a lone ``-`` means "none".
    """

    title: str = ""
    pilot: str = ""
    purpose: str = ""
    tiredness: str = ""
    experimenter: str = ""
    date: str = ""
    notes: str = ""
    # Fields from the Notion "Experiment" database (schema version 2).
    substances: str = ""
    layout: str = ""
    ref_impedance: str = ""
    ref_impedance_2: str = ""
    best_impedance: str = ""
    worst_impedance: str = ""
    bad_electrodes: str = ""
    paradigm: tuple[tuple[str, str], ...] = ()
    timings: str = ""
    sequence_length: str = ""
    total_runs: str = ""
    total_trials: str = ""
    play_game: bool = False
    upload_to_storage: bool = False


@dataclass(frozen=True, slots=True)
class ExperimentDetails:
    """Checked form input: the fields a user can edit.

    The Notion fields are all optional and default to "not set" (``None``,
    an empty string or an empty tuple), so older code and files that only
    know the first seven fields keep working.

    Missing and zero are different: ``total_runs=None`` means "not
    recorded", ``total_runs=0`` is an explicit zero. The same holds for
    ``bad_electrodes``: ``None`` is "not recorded", ``()`` is "checked, none".
    An empty ``paradigm`` means the paradigm is not configured yet.
    """

    title: str
    pilot: str
    purpose: str
    tiredness: int
    date: dt.date
    experimenter: str = ""
    notes: str = ""
    substances: str = ""
    layout: str = ""
    ref_impedance: float | None = None
    ref_impedance_2: float | None = None
    best_impedance: float | None = None
    worst_impedance: float | None = None
    bad_electrodes: tuple[str, ...] | None = None
    paradigm: tuple[CueTaskPair, ...] = ()
    timings: str = ""
    sequence_length: int | None = None
    total_runs: int | None = None
    total_trials: int | None = None
    play_game: bool = False
    upload_to_storage: bool = False

    @property
    def cues(self) -> tuple[str, ...]:
        """The cues in paradigm order (Notion's "Cues" property)."""
        return tuple(pair.cue for pair in self.paradigm)

    @property
    def tasks(self) -> tuple[str, ...]:
        """The tasks in paradigm order (Notion's "Tasks" property)."""
        return tuple(pair.task for pair in self.paradigm)


@dataclass(frozen=True, slots=True)
class RawResults:
    """Unchecked input of the results section, as typed text."""

    number_of_epochs: str = ""
    best_accuracy: str = ""
    best_precision: str = ""
    best_f1_score: str = ""
    best_recall: str = ""
    general_assessment: str = ""


@dataclass(frozen=True, slots=True)
class ExperimentResults:
    """Results filled in after the session (training metrics, assessment).

    Kept apart from ``ExperimentDetails`` so configuration and derived
    results are not mixed. Every field is optional; ``None`` means "not
    recorded" and ``0``/``0.0`` is an explicit zero.
    """

    number_of_epochs: int | None = None
    best_accuracy: float | None = None
    best_precision: float | None = None
    best_f1_score: float | None = None
    best_recall: float | None = None
    general_assessment: str = ""

    @property
    def is_empty(self) -> bool:
        return self == ExperimentResults()


@dataclass(frozen=True, slots=True)
class Comment:
    """A comment in the experiment's comments section."""

    author: str
    created_at: dt.datetime
    text: str


@dataclass(frozen=True, slots=True)
class Recording:
    """One recording of an experiment. An experiment can have many."""

    id: UUID
    file_name: str
    started_at: dt.datetime
    duration_s: float
    sample_rate_hz: float
    channel_count: int
    marker_stream: str = ""


@dataclass(frozen=True, slots=True)
class Experiment:
    """A stored experiment.

    ``local_only`` is True while the experiment exists only on this computer
    and becomes False once it is uploaded. ``revision`` counts the edits, so
    the storage layer can notice when two people edited the same experiment.
    """

    id: UUID
    details: ExperimentDetails
    revision: int
    created_at: dt.datetime
    updated_at: dt.datetime
    local_only: bool = True
    recordings: tuple[Recording, ...] = ()
    comments: tuple[Comment, ...] = ()
    results: ExperimentResults = field(default_factory=ExperimentResults)
