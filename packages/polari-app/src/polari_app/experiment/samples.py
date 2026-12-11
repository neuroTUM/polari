"""Synthetic sample experiments for the GUI demo and tests.

The experiments copy the *shape* of records in the Notion database (which
fields are filled, zero values, cue/task orders, layouts) but every title,
pilot id, date, number and text is made up. No real participant or session
data.

``SAMPLE_IDS`` names each sample so tests can pick a specific shape.
"""

import datetime as dt
from uuid import UUID

from polari_app.experiment.lifecycle import (
    add_comment,
    add_recording,
    new_experiment,
    set_results,
)
from polari_app.experiment.models import (
    Comment,
    CueTaskPair,
    Experiment,
    ExperimentDetails,
    ExperimentResults,
    Recording,
)

_TZ = dt.UTC


def _pairs(*rows: tuple[str, str]) -> tuple[CueTaskPair, ...]:
    return tuple(CueTaskPair(cue, task) for cue, task in rows)


HANDS_LEGS = _pairs(
    ("circle", "REST"),
    ("arrow left", "LEFT HAND MI"),
    ("arrow right", "RIGHT HAND MI"),
    ("arrow down", "LEGS MI"),
)
HANDS = _pairs(
    ("circle", "REST"), ("arrow left", "LEFT HAND MI"), ("arrow right", "RIGHT HAND MI")
)
HANDS_REVERSED = _pairs(
    ("circle", "REST"), ("arrow right", "RIGHT HAND MI"), ("arrow left", "LEFT HAND MI")
)
LEGS = _pairs(
    ("circle", "REST"), ("arrow left", "LEFT LEG MI"), ("arrow right", "RIGHT LEG MI")
)
ARMS_LEGS = _pairs(
    ("circle", "REST"), ("arrow up", "ARMS MI"), ("arrow down", "LEGS MI")
)

SAMPLE_IDS = {
    "four_cue_training": UUID("00000000-0000-4000-8000-000000000001"),
    "three_cue_hands_bad_electrodes": UUID("00000000-0000-4000-8000-000000000002"),
    "three_cue_legs_mentalab": UUID("00000000-0000-4000-8000-000000000003"),
    "reversed_order": UUID("00000000-0000-4000-8000-000000000004"),
    "arms_legs_mentalab": UUID("00000000-0000-4000-8000-000000000005"),
    "partial": UUID("00000000-0000-4000-8000-000000000006"),
    "demo_zeros": UUID("00000000-0000-4000-8000-000000000007"),
}


def _at(day: dt.date, hour: int) -> dt.datetime:
    return dt.datetime(day.year, day.month, day.day, hour, 0, tzinfo=_TZ)


def sample_experiments() -> list[Experiment]:
    """Seven synthetic experiments, one per shape seen in Notion."""
    return [
        _four_cue_training(),
        _three_cue_hands(),
        _three_cue_legs(),
        _reversed_order(),
        _arms_legs(),
        _partial(),
        _demo_zeros(),
    ]


def _four_cue_training() -> Experiment:
    """Four cues, hands + legs, fully filled in, with a recording and results."""
    day = dt.date(2026, 11, 2)
    created = _at(day, 9)
    experiment = new_experiment(
        ExperimentDetails(
            title="Synthetic MI training A",
            pilot="p7",
            purpose="Demo data: four-class motor imagery training session.",
            tiredness=3,
            date=day,
            experimenter="Demo Experimenter",
            substances="1 coffee (synthetic)",
            layout="bci_layout",
            ref_impedance=0.5,
            ref_impedance_2=0.3,
            best_impedance=2.1,
            worst_impedance=8.4,
            bad_electrodes=(),
            paradigm=HANDS_LEGS,
            timings="5",
            sequence_length=32,
            total_runs=4,
            total_trials=3,
            play_game=True,
            upload_to_storage=True,
        ),
        created,
        SAMPLE_IDS["four_cue_training"],
    )
    experiment = add_recording(
        experiment,
        Recording(
            id=UUID("00000000-0000-4000-8000-0000000000a1"),
            file_name="run_1/synthetic.xdf",
            started_at=created + dt.timedelta(minutes=20),
            duration_s=300.0,
            sample_rate_hz=250.0,
            channel_count=32,
            marker_stream="SyntheticMarkerStream",
        ),
        created + dt.timedelta(minutes=26),
    )
    experiment = set_results(
        experiment,
        ExperimentResults(
            number_of_epochs=50,
            best_accuracy=0.612345678901,
            best_precision=0.6431,
            best_f1_score=0.70112,
            best_recall=0.7543,
            general_assessment="Demo text: session went as planned.",
        ),
        created + dt.timedelta(hours=2),
    )
    return add_comment(
        experiment,
        Comment("Demo Experimenter", created + dt.timedelta(hours=2), "Synthetic."),
    )


def _three_cue_hands() -> Experiment:
    """Three cues, hands only, identified bad electrodes, populated results."""
    day = dt.date(2026, 10, 21)
    experiment = new_experiment(
        ExperimentDetails(
            title="Synthetic hand MI B",
            pilot="p21",
            purpose="Demo data: left/right hand motor imagery.",
            tiredness=4,
            date=day,
            layout="bci_layout",
            ref_impedance=2.4,
            ref_impedance_2=0.6,
            best_impedance=1.4,
            worst_impedance=9.9,
            bad_electrodes=("F3", "C3", "P3"),
            paradigm=HANDS,
            timings="1, 3, 3",
            sequence_length=30,
            total_runs=5,
            total_trials=1,
            upload_to_storage=True,
        ),
        _at(day, 10),
        SAMPLE_IDS["three_cue_hands_bad_electrodes"],
    )
    return set_results(
        experiment,
        ExperimentResults(
            number_of_epochs=40,
            best_accuracy=0.5432,
            best_precision=0.6123,
            best_f1_score=0.5011,
            best_recall=0.5432,
            general_assessment="Demo text: practice run for the setup.",
        ),
        _at(day, 13),
    )


def _three_cue_legs() -> Experiment:
    """Three cues, legs, Mentalab32Ch, a wide best/worst impedance range."""
    day = dt.date(2026, 11, 5)
    return new_experiment(
        ExperimentDetails(
            title="Synthetic leg MI C",
            pilot="p22",
            purpose="Demo data: left/right leg motor imagery.",
            tiredness=2,
            date=day,
            substances="tea (synthetic)",
            layout="Mentalab32Ch",
            best_impedance=2.0,
            worst_impedance=120.0,
            bad_electrodes=(),
            paradigm=LEGS,
            timings="5",
            sequence_length=33,
            total_runs=7,
            total_trials=1,
            play_game=True,
            upload_to_storage=True,
        ),
        _at(day, 15),
        SAMPLE_IDS["three_cue_legs_mentalab"],
    )


def _reversed_order() -> Experiment:
    """Right cue listed before left, with the tasks reversed to match."""
    day = dt.date(2026, 7, 3)
    return new_experiment(
        ExperimentDetails(
            title="Synthetic reversed order D",
            pilot="p23",
            purpose="Demo data: same cues as B, listed right before left.",
            tiredness=5,
            date=day,
            paradigm=HANDS_REVERSED,
            timings="1, 3, 3",
            sequence_length=30,
            total_runs=8,
            total_trials=1,
        ),
        _at(day, 11),
        SAMPLE_IDS["reversed_order"],
    )


def _arms_legs() -> Experiment:
    """Arms + legs with up/down cues on Mentalab32Ch."""
    day = dt.date(2026, 11, 12)
    return new_experiment(
        ExperimentDetails(
            title="Synthetic arms and legs E",
            pilot="p24",
            purpose="Demo data: arms versus legs motor imagery.",
            tiredness=6,
            date=day,
            substances="1x coffee (synthetic)",
            layout="Mentalab32Ch",
            best_impedance=35.0,
            worst_impedance=80.0,
            bad_electrodes=(),
            paradigm=ARMS_LEGS,
            timings="5",
            sequence_length=24,
            total_runs=5,
        ),
        _at(day, 14),
        SAMPLE_IDS["arms_legs_mentalab"],
    )


def _partial() -> Experiment:
    """Only the required fields, a layout and two counts: work in progress."""
    day = dt.date(2026, 9, 14)
    return new_experiment(
        ExperimentDetails(
            title="Synthetic draft F",
            pilot="p25",
            purpose="Demo data: paradigm not configured yet.",
            tiredness=1,
            date=day,
            layout="bci_layout",
            sequence_length=16,
            total_runs=4,
            notes="Created from synthetic sample data.",
        ),
        _at(day, 9),
        SAMPLE_IDS["partial"],
    )


def _demo_zeros() -> Experiment:
    """A demo session: explicit zero counts and zero metrics, no paradigm."""
    day = dt.date(2026, 9, 13)
    experiment = new_experiment(
        ExperimentDetails(
            title="Synthetic demo G",
            pilot="p26",
            purpose="Demo data: public demo with the game, no training.",
            tiredness=2,
            date=day,
            layout="bci_layout",
            timings="0",
            sequence_length=0,
            total_runs=0,
            total_trials=0,
            play_game=True,
        ),
        _at(day, 16),
        SAMPLE_IDS["demo_zeros"],
    )
    return set_results(
        experiment,
        ExperimentResults(
            number_of_epochs=0,
            best_accuracy=0.0,
            best_precision=0.0,
            best_f1_score=0.0,
            best_recall=0.0,
            general_assessment="Demo text: loud room, game worked.",
        ),
        _at(day, 18),
    )
