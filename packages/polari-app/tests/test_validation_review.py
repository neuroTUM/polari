"""Severity boundaries, cross-field rules, compatibility and revisions.

Written in phase 2; updated in phase 3 (model alignment) where a rule was
intentionally changed: pilot format, counts >= 0, worst >= best impedance,
cue/task pairs instead of two lists, schema v3.
"""

import datetime as dt
import json
from dataclasses import fields, replace
from uuid import UUID

import pytest
from polari_app.controller import ExperimentController
from polari_app.experiment import (
    Comment,
    ExperimentDetails,
    ExperimentResults,
    FieldError,
    RawExperiment,
    Recording,
    Severity,
    add_comment,
    add_recording,
    assess,
    check_warnings,
    experiment_from_json,
    experiment_to_json,
    new_experiment,
    parse_form,
    set_results,
    validate,
)
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.validation import (
    CONSISTENCY_RULES,
    REQUIRED_FIELDS,
    WARNING_RULES,
)

NOW = dt.datetime(2026, 11, 24, 10, 0, tzinfo=dt.UTC)
TODAY = NOW.date()
FIXED_ID = UUID("123e4567-e89b-12d3-a456-426614174000")

FULL: dict[str, object] = {
    "title": "Synthetic review",
    "pilot": "p3",
    "purpose": "Synthetic test data.",
    "tiredness": "3",
    "date": "20-11-2026",
    "experimenter": "Tester",
    "notes": "n",
    "substances": "none",
    "layout": "bci_layout",
    "ref_impedance": "0.44",
    "ref_impedance_2": "0.2",
    "best_impedance": "2.93",
    "worst_impedance": "9.63",
    "bad_electrodes": "T7, O1",
    "paradigm": (
        ("circle", "REST"),
        ("arrow left", "LEFT HAND MI"),
        ("arrow right", "RIGHT HAND MI"),
        ("arrow down", "LEGS MI"),
    ),
    "timings": "5",
    "sequence_length": "32",
    "total_runs": "4",
    "total_trials": "3",
    "play_game": True,
    "upload_to_storage": True,
}


def report_for(**changes: object):
    return assess(parse_form(FULL | changes), TODAY)


def fields_of(issues: tuple[FieldError, ...] | list[FieldError]) -> list[str]:
    return [i.field for i in issues]


def full_details(**changes: object) -> ExperimentDetails:
    result = validate(parse_form(FULL | changes))
    assert isinstance(result, ExperimentDetails), result
    return result


# --- FormReport invariants ------------------------------------------------------


FORMS = [
    {},
    {"title": ""},
    {"pilot": "anna"},
    {"layout": "Custom64"},
    {"paradigm": (("circle", ""),)},
    {"tiredness": "", "date": "31-02-2026", "best_impedance": "x"},
    {"worst_impedance": "1", "best_impedance": "2"},
]


@pytest.mark.parametrize("changes", FORMS)
def test_report_can_save_exactly_when_there_is_no_error(
    changes: dict[str, object],
) -> None:
    report = report_for(**changes)
    result = validate(parse_form(FULL | changes))
    assert report.can_save == (report.errors == ())
    assert all(e.severity is Severity.ERROR for e in report.errors)
    assert all(w.severity is Severity.WARNING for w in report.warnings)
    if isinstance(result, list):
        assert list(report.errors) == result  # same rules as validate()
        assert report.details is None
    else:
        assert report.details == result


def test_empty_raw_form_has_required_errors_and_no_warnings() -> None:
    report = assess(RawExperiment(), TODAY)
    assert fields_of(report.errors) == list(REQUIRED_FIELDS)
    # Every optional field is empty, which is not suspicious.
    assert report.warnings == ()


def test_partially_filled_form_reports_only_the_missing_fields() -> None:
    report = assess(parse_form({"title": "Only a title", "pilot": "p1"}), TODAY)
    assert fields_of(report.errors) == ["purpose", "tiredness", "date"]


# --- warning rules only see valid inputs -------------------------------------------


ALL_RULES = CONSISTENCY_RULES + WARNING_RULES


def test_rule_severities() -> None:
    assert all(r.severity is Severity.ERROR for r in CONSISTENCY_RULES)
    assert all(r.severity is Severity.WARNING for r in WARNING_RULES)


def test_every_rule_declares_real_fields() -> None:
    names = {f.name for f in fields(ExperimentDetails)}
    for rule in ALL_RULES:
        assert set(rule.inputs) <= names
        assert rule.field in rule.inputs


@pytest.mark.parametrize("rule", ALL_RULES, ids=lambda r: r.field)
def test_rules_read_only_their_declared_inputs(rule) -> None:
    # The rule gets a dict with only its inputs: reading anything else
    # would raise KeyError here.
    details = full_details(layout="Custom64", date="25-11-2026")
    values = {name: getattr(details, name) for name in rule.inputs}
    rule.check(values, TODAY)


def test_invalid_date_never_gives_a_future_date_warning() -> None:
    report = report_for(date="31-02-2099")
    assert fields_of(report.errors) == ["date"]
    assert "date" not in fields_of(report.warnings)


def test_invalid_paradigm_suppresses_the_repeated_pair_warning() -> None:
    rows = (("circle", "REST"), ("circle", "REST"), ("arrow", ""))
    report = report_for(paradigm=rows)
    assert fields_of(report.errors) == ["paradigm"]
    assert report.warnings == ()


@pytest.mark.parametrize("bad", ["best_impedance", "worst_impedance"])
def test_invalid_impedance_suppresses_the_order_error(bad: str) -> None:
    changes: dict[str, object] = {"best_impedance": "9", "worst_impedance": "1"}
    report = report_for(**(changes | {bad: "-1"}))
    assert fields_of(report.errors) == [bad]
    assert report.warnings == ()


def test_warnings_shown_while_unrelated_fields_have_errors() -> None:
    report = report_for(title="", layout="Custom64", date="30-11-2026")
    assert fields_of(report.errors) == ["title"]
    assert fields_of(report.warnings) == ["date", "layout"]


# --- severity boundaries ----------------------------------------------------------


def test_equal_best_and_worst_impedance_is_fine() -> None:
    assert (
        check_warnings(full_details(best_impedance="3", worst_impedance="3"), TODAY)
        == []
    )


def test_worst_just_below_best_is_an_error() -> None:
    # Phase 3: every Notion record with both values has worst > best, so a
    # lower worst value is treated as inconsistent (was a warning before).
    report = report_for(best_impedance="3", worst_impedance="2.99")
    assert not report.can_save
    assert fields_of(report.errors) == ["worst_impedance"]


def test_reference_impedance_has_no_relation_rule() -> None:
    # Notion example: ref 0.44 is below best 2.93, so the reference is not
    # one of the electrodes that best/worst describe. No rule is applied.
    report = report_for(ref_impedance="50", best_impedance="1", worst_impedance="2")
    assert report.can_save
    assert report.warnings == ()


@pytest.mark.parametrize(
    ("date", "warned"), [("24-11-2026", False), ("25-11-2026", True)]
)
def test_future_date_boundary(date: str, warned: bool) -> None:
    assert ("date" in fields_of(report_for(date=date).warnings)) is warned


@pytest.mark.parametrize(
    ("pilot", "kind"),
    [
        ("p3", None),
        ("p03", None),  # kept as typed, not merged with p3
        ("P3", "error"),  # would collide with p3 on case-insensitive disks
        ("p3a", "error"),
        ("p" + "1" * 31, None),
        ("p" + "1" * 32, "error"),
        ("p 3", "error"),
    ],
)
def test_pilot_boundaries(pilot: str, kind: str | None) -> None:
    report = report_for(pilot=pilot)
    errors = "pilot" in fields_of(report.errors)
    warnings = "pilot" in fields_of(report.warnings)
    assert (errors, warnings) == (kind == "error", kind == "warning")


@pytest.mark.parametrize(
    ("value", "ok"), [("0", True), ("10", True), ("", False), ("11", False)]
)
def test_tiredness_boundaries(value: str, ok: bool) -> None:
    assert report_for(tiredness=value).can_save is ok


@pytest.mark.parametrize(
    ("value", "ok"),
    [("1", True), ("0", True), ("", True), ("-1", False), ("1.0", False)],
)
def test_count_boundaries(value: str, ok: bool) -> None:
    assert report_for(total_runs=value).can_save is ok


# --- cues and tasks ---------------------------------------------------------------


def test_paradigm_keeps_pair_order() -> None:
    d = full_details()
    assert (d.paradigm[0].cue, d.paradigm[0].task) == ("circle", "REST")
    assert (d.paradigm[3].cue, d.paradigm[3].task) == ("arrow down", "LEGS MI")


def test_incomplete_pair_blocks_saving() -> None:
    report = report_for(paradigm=(("circle", "REST"), ("arrow left", "")))
    assert not report.can_save
    assert report.errors[0].severity is Severity.ERROR


# --- serialization ----------------------------------------------------------------


def rich_experiment():
    experiment = new_experiment(full_details(), NOW, FIXED_ID)
    experiment = add_recording(
        experiment,
        Recording(
            id=UUID("00000000-0000-0000-0000-000000000001"),
            file_name="run_1/synthetic.xdf",
            started_at=NOW,
            duration_s=1.5,
            sample_rate_hz=250.0,
            channel_count=8,
        ),
        NOW,
    )
    experiment = add_comment(experiment, Comment("Tester", NOW, "synthetic"))
    return set_results(
        experiment,
        ExperimentResults(
            number_of_epochs=3,
            best_accuracy=0.633013879709,
            best_precision=0.1 + 0.2,  # not exactly 0.3 in binary
            best_f1_score=1.0,
            best_recall=0.0,
            general_assessment="ok",
        ),
        NOW,
    )


def test_full_round_trip_keeps_every_value_exactly() -> None:
    experiment = rich_experiment()
    loaded = experiment_from_json(experiment_to_json(experiment))
    assert loaded == experiment
    assert not isinstance(loaded, list)
    assert loaded.results.best_precision == 0.1 + 0.2
    assert loaded.details.play_game is True


def test_round_trip_through_the_repository() -> None:
    repository = InMemoryExperimentRepository([rich_experiment()])
    assert repository.get(FIXED_ID) == rich_experiment()


def test_json_types_are_native() -> None:
    data = json.loads(experiment_to_json(rich_experiment()))
    details = data["details"]
    assert details["upload_to_storage"] is True
    assert details["paradigm"][0] == {"cue": "circle", "task": "REST"}
    assert details["bad_electrodes"] == ["T7", "O1"]
    assert isinstance(details["ref_impedance"], float)
    assert isinstance(details["sequence_length"], int)
    assert details["date"] == "20-11-2026"


V1_FILE = {
    "schema_version": 1,
    "id": str(FIXED_ID),
    "revision": 2,
    "created_at": "2026-11-14T10:00:00+00:00",
    "updated_at": "2026-11-14T11:00:00+00:00",
    "local_only": False,
    "details": {
        "title": "Old",
        "pilot": "p01",
        "purpose": "Old file",
        "tiredness": 2,
        "date": "14-11-2026",
        "experimenter": "",
        "notes": "",
    },
    "recordings": [],
    "comments": [
        {"author": "A", "created_at": "2026-11-14T11:00:00+00:00", "text": "t"}
    ],
}


def test_v1_file_loads_and_is_saved_as_v3_without_loss() -> None:
    loaded = experiment_from_json(json.dumps(V1_FILE))
    assert not isinstance(loaded, list), loaded
    assert loaded.revision == 2
    assert not loaded.local_only
    saved = json.loads(experiment_to_json(loaded))
    assert saved["schema_version"] == 3
    assert saved["details"]["paradigm"] == []
    assert saved["details"]["bad_electrodes"] is None
    assert saved["details"]["tiredness"] == 2
    assert saved["comments"] == V1_FILE["comments"]
    assert experiment_from_json(json.dumps(saved)) == loaded


def test_v1_file_with_invalid_details_still_reports_errors() -> None:
    data = json.loads(json.dumps(V1_FILE))
    data["details"]["date"] = "2026-11-14"
    result = experiment_from_json(json.dumps(data))
    assert isinstance(result, list)
    assert fields_of(result) == ["details.date"]


def test_hand_edited_impedance_contradiction_is_reported_on_load() -> None:
    data = json.loads(experiment_to_json(new_experiment(full_details(), NOW, FIXED_ID)))
    data["details"]["best_impedance"] = 9.0
    data["details"]["worst_impedance"] = 1.0
    result = experiment_from_json(json.dumps(data))
    assert isinstance(result, list)
    assert fields_of(result) == ["details.worst_impedance"]


def test_stored_warning_is_kept_after_loading() -> None:
    experiment = new_experiment(full_details(layout="Custom64"), NOW, FIXED_ID)
    loaded = experiment_from_json(experiment_to_json(experiment))
    assert not isinstance(loaded, list)
    assert fields_of(check_warnings(loaded.details, TODAY)) == ["layout"]


# --- revisions --------------------------------------------------------------------


def make_controller() -> ExperimentController:
    return ExperimentController(InMemoryExperimentRepository(), clock=lambda: NOW)


def test_unchanged_edit_writes_no_new_revision() -> None:
    c = make_controller()
    created = c.create(parse_form(FULL)).experiment
    assert created is not None
    outcome = c.edit_details(created.id, parse_form(FULL))
    assert outcome.unchanged
    assert outcome.experiment == created
    assert c.get(created.id) == created


def test_whitespace_only_change_is_unchanged() -> None:
    c = make_controller()
    created = c.create(parse_form(FULL)).experiment
    assert created is not None
    outcome = c.edit_details(
        created.id, parse_form(FULL | {"title": " Synthetic review "})
    )
    assert outcome.unchanged


def test_real_edit_bumps_revision_once() -> None:
    c = make_controller()
    created = c.create(parse_form(FULL)).experiment
    assert created is not None
    outcome = c.edit_details(created.id, parse_form(FULL | {"total_runs": "5"}))
    assert not outcome.unchanged
    assert outcome.experiment is not None
    assert outcome.experiment.revision == created.revision + 1
    assert outcome.experiment.details == replace(created.details, total_runs=5)


def test_invalid_edit_keeps_the_stored_experiment() -> None:
    c = make_controller()
    created = c.create(parse_form(FULL)).experiment
    assert created is not None
    outcome = c.edit_details(created.id, parse_form(FULL | {"date": "99999999"}))
    assert outcome.experiment is None
    assert c.get(created.id) == created
