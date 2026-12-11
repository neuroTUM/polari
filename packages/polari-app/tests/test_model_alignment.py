"""Phase 3: Notion-shaped fixtures, schema v2 -> v3 migration, revisions."""

import datetime as dt
import json
from dataclasses import replace
from uuid import UUID

import pytest
from polari_app.controller import ExperimentController
from polari_app.experiment import (
    CueTaskPair,
    Experiment,
    check_warnings,
    experiment_from_json,
    experiment_to_json,
    validate,
)
from polari_app.experiment.models import RawExperiment
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import SAMPLE_IDS, sample_experiments
from polari_app.experiment.validation import parse_form, to_raw
from polari_app.experiment.vocabulary import KNOWN_LAYOUTS, PARADIGM_TEMPLATES

NOW = dt.datetime(2026, 11, 25, 10, 0, tzinfo=dt.UTC)
FIXED_ID = UUID("123e4567-e89b-12d3-a456-426614174000")


def sample(name: str) -> Experiment:
    by_id = {e.id: e for e in sample_experiments()}
    return by_id[SAMPLE_IDS[name]]


def as_raw(experiment: Experiment) -> RawExperiment:
    """The form input that describes the stored details (as the GUI does)."""
    return to_raw(experiment.details)


# --- fixtures ------------------------------------------------------------------


@pytest.mark.parametrize("name", SAMPLE_IDS)
def test_to_raw_is_the_inverse_of_validate(name: str) -> None:
    details = sample(name).details
    assert validate(to_raw(details)) == details


@pytest.mark.parametrize("name", SAMPLE_IDS)
def test_every_fixture_is_valid_and_survives_json(name: str) -> None:
    experiment = sample(name)
    assert validate(as_raw(experiment)) == experiment.details
    assert experiment_from_json(experiment_to_json(experiment)) == experiment


def test_fixtures_survive_the_repository() -> None:
    repository = InMemoryExperimentRepository(sample_experiments())
    for experiment in sample_experiments():
        assert repository.get(experiment.id) == experiment


def test_fixtures_have_no_warnings() -> None:
    for experiment in sample_experiments():
        assert check_warnings(experiment.details, NOW.date()) == []


def test_fixture_shapes_match_the_notion_examples() -> None:
    four = sample("four_cue_training").details
    assert len(four.paradigm) == 4
    assert sample("three_cue_hands_bad_electrodes").details.bad_electrodes == (
        "F3",
        "C3",
        "P3",
    )
    legs = sample("three_cue_legs_mentalab").details
    assert legs.layout == "Mentalab32Ch"
    assert legs.tasks == ("REST", "LEFT LEG MI", "RIGHT LEG MI")
    reversed_ = sample("reversed_order").details
    assert reversed_.cues == ("circle", "arrow right", "arrow left")
    assert reversed_.tasks == ("REST", "RIGHT HAND MI", "LEFT HAND MI")
    partial = sample("partial").details
    assert (partial.paradigm, partial.bad_electrodes) == ((), None)
    zeros = sample("demo_zeros")
    assert (zeros.details.total_runs, zeros.details.sequence_length) == (0, 0)
    assert zeros.results.best_accuracy == 0.0
    assert zeros.details.timings == "0"
    trained = sample("four_cue_training").results
    assert trained.best_accuracy == 0.612345678901


def test_vocabulary_matches_notion_values() -> None:
    assert KNOWN_LAYOUTS == ("bci_layout", "Mentalab32Ch")
    for rows in PARADIGM_TEMPLATES.values():
        result = validate(parse_form(MINIMAL | {"paradigm": rows}))
        assert not isinstance(result, list)
        assert result.paradigm == tuple(CueTaskPair(c, t) for c, t in rows)


MINIMAL: dict[str, object] = {
    "title": "t",
    "pilot": "p1",
    "purpose": "p",
    "tiredness": "1",
    "date": "01-01-2026",
}


# --- migration v2 -> v3 ----------------------------------------------------------


def v2_file(**details: object) -> dict[str, object]:
    base: dict[str, object] = {
        "title": "Old v2",
        "pilot": "p3",
        "purpose": "Synthetic v2 file",
        "tiredness": 2,
        "date": "14-11-2026",
        "experimenter": "",
        "notes": "",
        "substances": "",
        "layout": "bci_layout",
        "ref_impedance": 0.44,
        "ref_impedance_2": None,
        "best_impedance": 2.93,
        "worst_impedance": 9.63,
        "bad_electrodes": [],
        "cues": ["circle", "arrow left"],
        "tasks": ["REST", "LEFT HAND MI"],
        "timings": "5",
        "sequence_length": 32,
        "total_runs": 4,
        "total_trials": None,
        "play_game": True,
        "upload_to_storage": False,
    }
    return {
        "schema_version": 2,
        "id": str(FIXED_ID),
        "revision": 3,
        "created_at": "2026-11-14T10:00:00+00:00",
        "updated_at": "2026-11-14T11:00:00+00:00",
        "local_only": True,
        "details": base | details,
        "results": {
            "number_of_epochs": None,
            "best_accuracy": 0.633013879709,
            "best_precision": None,
            "best_f1_score": None,
            "best_recall": None,
            "general_assessment": "",
        },
        "recordings": [],
        "comments": [],
    }


def test_v2_lists_become_pairs_in_order() -> None:
    loaded = experiment_from_json(json.dumps(v2_file()))
    assert not isinstance(loaded, list), loaded
    assert loaded.details.paradigm == (
        CueTaskPair("circle", "REST"),
        CueTaskPair("arrow left", "LEFT HAND MI"),
    )
    assert loaded.revision == 3  # loading never bumps the revision
    assert loaded.results.best_accuracy == 0.633013879709


def test_v2_empty_bad_electrodes_load_as_not_recorded() -> None:
    loaded = experiment_from_json(json.dumps(v2_file()))
    assert not isinstance(loaded, list)
    assert loaded.details.bad_electrodes is None


def test_v2_named_bad_electrodes_are_kept() -> None:
    loaded = experiment_from_json(json.dumps(v2_file(bad_electrodes=["F3", "C3"])))
    assert not isinstance(loaded, list)
    assert loaded.details.bad_electrodes == ("F3", "C3")


def test_v2_file_is_saved_as_v3() -> None:
    loaded = experiment_from_json(json.dumps(v2_file()))
    assert not isinstance(loaded, list)
    saved = json.loads(experiment_to_json(loaded))
    assert saved["schema_version"] == 3
    assert saved["details"]["paradigm"][1] == {
        "cue": "arrow left",
        "task": "LEFT HAND MI",
    }
    assert experiment_from_json(json.dumps(saved)) == loaded


def test_v2_mismatched_lists_are_reported_not_guessed() -> None:
    data = v2_file(cues=["circle", "arrow left", "arrow right"])
    result = experiment_from_json(json.dumps(data))
    assert isinstance(result, list)
    assert [e.field for e in result] == ["details.cues"]
    assert "3 cue(s) but 2 task(s)" in result[0].message


def test_v2_empty_lists_give_an_empty_paradigm() -> None:
    loaded = experiment_from_json(json.dumps(v2_file(cues=[], tasks=[])))
    assert not isinstance(loaded, list)
    assert loaded.details.paradigm == ()


def test_v2_file_breaking_a_stricter_rule_is_reported() -> None:
    # Pilot "anna" was allowed (with a warning) in v2. It is an error now,
    # so the file is reported instead of silently renamed.
    result = experiment_from_json(json.dumps(v2_file(pilot="anna")))
    assert isinstance(result, list)
    assert [e.field for e in result] == ["details.pilot"]


def test_v2_malformed_cue_list_is_reported() -> None:
    result = experiment_from_json(json.dumps(v2_file(cues="circle, arrow left")))
    assert isinstance(result, list)
    assert [e.field for e in result] == ["details.cues"]


# --- revisions ---------------------------------------------------------------------


def make_controller() -> ExperimentController:
    return ExperimentController(
        InMemoryExperimentRepository(sample_experiments()), clock=lambda: NOW
    )


@pytest.mark.parametrize("name", SAMPLE_IDS)
def test_saving_a_fixture_unchanged_keeps_its_revision(name: str) -> None:
    c = make_controller()
    stored = sample(name)
    outcome = c.edit_details(stored.id, as_raw(stored))
    assert outcome.unchanged
    assert c.get(stored.id) == stored


def test_reordering_pairs_is_a_real_change() -> None:
    c = make_controller()
    stored = sample("three_cue_hands_bad_electrodes")
    rows = tuple((p.cue, p.task) for p in reversed(stored.details.paradigm))
    outcome = c.edit_details(stored.id, replace(as_raw(stored), paradigm=rows))
    assert outcome.experiment is not None
    assert outcome.experiment.revision == stored.revision + 1


def test_zero_to_unset_is_a_real_change() -> None:
    c = make_controller()
    stored = sample("demo_zeros")
    outcome = c.edit_details(stored.id, replace(as_raw(stored), total_runs=""))
    assert outcome.experiment is not None
    assert outcome.experiment.details.total_runs is None
    assert not outcome.unchanged
