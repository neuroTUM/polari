"""Tests for the Notion fields, field rules, results and schema version 3."""

import datetime as dt
import json
import math
from uuid import UUID

import pytest
from polari_app.experiment import (
    SCHEMA_VERSION,
    CueTaskPair,
    ExperimentDetails,
    ExperimentResults,
    FieldError,
    RawExperiment,
    RawResults,
    Severity,
    assess,
    check_warnings,
    experiment_from_json,
    experiment_to_dict,
    experiment_to_json,
    new_experiment,
    normalize_date_text,
    parse_form,
    set_results,
    validate,
    validate_results,
)
from polari_app.experiment.validation import REQUIRED_FIELDS, split_list

NOW = dt.datetime(2026, 11, 14, 10, 0, tzinfo=dt.UTC)
TODAY = NOW.date()
FIXED_ID = UUID("123e4567-e89b-12d3-a456-426614174000")

FOUR_CUES = (
    ("circle", "REST"),
    ("arrow left", "LEFT HAND MI"),
    ("arrow right", "RIGHT HAND MI"),
    ("arrow down", "LEGS MI"),
)

GOOD_FORM: dict[str, object] = {
    "title": "Synthetic MI training",
    "pilot": "p3",
    "purpose": "Synthetic test data.",
    "tiredness": "3",
    "date": "10-11-2026",
    "layout": "bci_layout",
    "ref_impedance": "0.44",
    "ref_impedance_2": "0.2",
    "best_impedance": "2.93",
    "worst_impedance": "9.63",
    "bad_electrodes": "-",
    "paradigm": FOUR_CUES,
    "timings": "5",
    "sequence_length": "32",
    "total_runs": "4",
    "total_trials": "3",
    "play_game": True,
    "upload_to_storage": False,
}


def details(**changes: object) -> ExperimentDetails:
    result = validate(parse_form(GOOD_FORM | changes))
    assert isinstance(result, ExperimentDetails), result
    return result


def errors(**changes: object) -> list[FieldError]:
    result = validate(parse_form(GOOD_FORM | changes))
    assert isinstance(result, list)
    return result


def error_fields(**changes: object) -> list[str]:
    return [e.field for e in errors(**changes)]


def warning_fields(d: ExperimentDetails) -> list[str]:
    return [w.field for w in check_warnings(d, TODAY)]


# --- required / optional ------------------------------------------------------


def test_full_notion_form_gives_typed_values() -> None:
    d = details()
    assert d.paradigm[0] == CueTaskPair("circle", "REST")
    assert d.cues == ("circle", "arrow left", "arrow right", "arrow down")
    assert d.tasks[1] == "LEFT HAND MI"
    assert d.bad_electrodes == ()  # Notion's "-" means none
    assert d.ref_impedance == 0.44
    assert (d.sequence_length, d.total_runs, d.total_trials) == (32, 4, 3)
    assert d.play_game is True
    assert d.upload_to_storage is False


def test_only_required_fields_are_needed() -> None:
    minimal = {name: GOOD_FORM[name] for name in REQUIRED_FIELDS}
    result = validate(parse_form(minimal))
    assert isinstance(result, ExperimentDetails)
    assert result.paradigm == ()
    assert result.bad_electrodes is None
    assert result.sequence_length is None
    assert result.ref_impedance is None
    assert result.play_game is False


def test_empty_form_reports_only_the_required_fields() -> None:
    result = validate(RawExperiment())
    assert isinstance(result, list)
    assert [e.field for e in result] == list(REQUIRED_FIELDS)
    assert all(e.severity is Severity.ERROR for e in result)


# --- pilot --------------------------------------------------------------------


@pytest.mark.parametrize("pilot", ["p3", "p4", "p8", "p13", "p18", "p0", "p03"])
def test_p_followed_by_digits_is_a_valid_pilot(pilot: str) -> None:
    assert details(pilot=pilot).pilot == pilot  # p03 stays p03 (no merging)


@pytest.mark.parametrize(
    "pilot", ["P3", "pilot3", "3", "p3_b", "anna", "p", "p٣", "p 3", "p3/..", "ö3"]
)
def test_other_pilot_ids_are_errors(pilot: str) -> None:
    found = errors(pilot=pilot)
    assert [e.field for e in found] == ["pilot"]
    assert "'p' followed by digits" in found[0].message


def test_pilot_length_limit_is_kept() -> None:
    assert details(pilot="p" + "1" * 31).pilot == "p" + "1" * 31
    found = errors(pilot="p" + "1" * 32)
    assert [e.field for e in found] == ["pilot"]
    assert "too long" in found[0].message


# --- date ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("23122024", "23-12-2024"),
        (" 01022026 ", "01-02-2026"),
        ("23-12-2024", "23-12-2024"),
        ("28/06/2026", "28-06-2026"),  # Notion writes DD/MM/YYYY
        ("14.11.2026", "14.11.2026"),  # left alone, validate reports it
        ("2312202", "2312202"),
    ],
)
def test_normalize_date_text(typed: str, expected: str) -> None:
    assert normalize_date_text(typed) == expected


@pytest.mark.parametrize("typed", ["25/04/2026", "25-04-2026", "25042026"])
def test_supported_date_formats_give_the_same_date(typed: str) -> None:
    assert details(date=typed).date == dt.date(2026, 4, 25)


@pytest.mark.parametrize(
    "typed", ["31022026", "00/01/2026", "32-13-2026", "29022025", "06/28/2026"]
)
def test_impossible_calendar_dates_are_errors(typed: str) -> None:
    found = errors(date=typed)
    assert [e.field for e in found] == ["date"]
    assert "real date" in found[0].message


def test_leap_day_is_valid() -> None:
    assert details(date="29/02/2028").date == dt.date(2028, 2, 29)


def test_future_date_is_a_warning() -> None:
    assert "date" in warning_fields(details(date="15-11-2026"))
    assert "date" not in warning_fields(details(date="14-11-2026"))


# --- layout -------------------------------------------------------------------


@pytest.mark.parametrize("layout", ["bci_layout", "Mentalab32Ch", ""])
def test_known_or_empty_layout_has_no_warning(layout: str) -> None:
    assert "layout" not in warning_fields(details(layout=layout))


def test_unknown_layout_is_allowed_with_a_warning() -> None:
    d = details(layout="Custom64")
    assert d.layout == "Custom64"
    assert warning_fields(d) == ["layout"]


# --- numbers ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value", "text"),
    [
        ("ref_impedance", "abc", "must be a number"),
        ("ref_impedance", "0,44", "with a dot"),
        ("ref_impedance", "1_0", "must be a number"),
        ("best_impedance", "-1", "cannot be negative"),
        ("worst_impedance", "nan", "must be a number"),
        ("worst_impedance", "inf", "must be a number"),
        ("sequence_length", "-1", "cannot be negative"),
        ("total_runs", "2.5", "whole number"),
        ("total_runs", "1_000", "whole number"),
        ("total_trials", "-3", "cannot be negative"),
        ("total_trials", "1.0", "whole number"),
    ],
)
def test_invalid_numbers_are_errors(field: str, value: str, text: str) -> None:
    found = errors(**{field: value})
    assert [e.field for e in found] == [field]
    assert text in found[0].message


@pytest.mark.parametrize("field", ["sequence_length", "total_runs", "total_trials"])
def test_counts_tell_missing_from_zero(field: str) -> None:
    assert getattr(details(**{field: ""}), field) is None
    assert getattr(details(**{field: "0"}), field) == 0
    assert getattr(details(**{field: "7"}), field) == 7


def test_zero_impedance_is_not_missing() -> None:
    d = details(ref_impedance="0", best_impedance="0", worst_impedance="0")
    assert (d.ref_impedance, d.best_impedance, d.worst_impedance) == (0.0, 0.0, 0.0)
    assert details(ref_impedance="").ref_impedance is None


def test_worst_below_best_impedance_is_an_error() -> None:
    found = errors(best_impedance="9.6", worst_impedance="2.9")
    assert [e.field for e in found] == ["worst_impedance"]
    assert "cannot be lower" in found[0].message


@pytest.mark.parametrize(
    ("best", "worst"), [("2", "125"), ("37", "85"), ("3", "3"), ("", "5"), ("5", "")]
)
def test_valid_best_worst_combinations(best: str, worst: str) -> None:
    d = details(best_impedance=best, worst_impedance=worst)
    assert "worst_impedance" not in warning_fields(d)


def test_reference_impedance_has_no_order_rule() -> None:
    d = details(ref_impedance="50", best_impedance="1", worst_impedance="2")
    assert d.ref_impedance == 50.0


# --- paradigm (cue -> task pairs) -----------------------------------------------


@pytest.mark.parametrize(
    "rows",
    [
        FOUR_CUES,
        (
            ("circle", "REST"),
            ("arrow left", "LEFT LEG MI"),
            ("arrow right", "RIGHT LEG MI"),
        ),
        (("circle", "REST"), ("arrow up", "ARMS MI"), ("arrow down", "LEGS MI")),
    ],
)
def test_experiment_specific_mappings_are_kept_in_order(
    rows: tuple[tuple[str, str], ...],
) -> None:
    d = details(paradigm=rows)
    assert [(p.cue, p.task) for p in d.paradigm] == list(rows)


def test_reversed_left_right_order_is_kept() -> None:
    rows = (
        ("circle", "REST"),
        ("arrow right", "RIGHT HAND MI"),
        ("arrow left", "LEFT HAND MI"),
    )
    assert details(paradigm=rows).cues == ("circle", "arrow right", "arrow left")


def test_same_cue_can_mean_different_tasks_in_different_experiments() -> None:
    hands = details(paradigm=(("arrow left", "LEFT HAND MI"),))
    legs = details(paradigm=(("arrow left", "LEFT LEG MI"),))
    assert hands.tasks != legs.tasks


def test_unconfigured_paradigm_is_allowed() -> None:
    assert details(paradigm=()).paradigm == ()
    assert details(paradigm=(("", ""), (" ", ""))).paradigm == ()  # blank rows


@pytest.mark.parametrize(
    ("rows", "text"),
    [
        ((("circle", "REST"), ("arrow left", "")), "Row 2 has no task"),
        ((("", "REST"),), "Row 1 has no cue"),
        ((("circle", "REST"), ("circle", "LEGS MI")), "paired with different tasks"),
        ((("circle", "x" * 81),), "longer than 80"),
    ],
)
def test_incomplete_or_inconsistent_paradigm_is_an_error(
    rows: tuple[tuple[str, str], ...], text: str
) -> None:
    found = errors(paradigm=rows)
    assert [e.field for e in found] == ["paradigm"]
    assert text in found[0].message


def test_repeated_identical_pair_is_a_warning_not_an_error() -> None:
    d = details(paradigm=(("circle", "REST"), ("circle", "REST")))
    assert warning_fields(d) == ["paradigm"]


def test_two_cues_may_share_a_task() -> None:
    d = details(paradigm=(("circle", "REST"), ("square", "REST")))
    assert warning_fields(d) == []


def test_paradigm_must_be_rows_of_two_strings() -> None:
    assert error_fields(paradigm=(("circle",),)) == ["paradigm"]
    assert error_fields(paradigm="circle, REST") == ["paradigm"]


# --- bad electrodes -------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("", None),  # not recorded
        ("   ", None),
        ("-", ()),  # checked, none
        (" - ", ()),
        ("F3, C3, P3", ("F3", "C3", "P3")),
        ("FZ, CP2, C3", ("FZ", "CP2", "C3")),  # spelling is kept as typed
    ],
)
def test_bad_electrodes_three_states(text: str, value: tuple[str, ...] | None) -> None:
    assert details(bad_electrodes=text).bad_electrodes == value


def test_dash_cannot_be_mixed_with_electrode_names() -> None:
    assert error_fields(bad_electrodes="-, F3") == ["bad_electrodes"]


@pytest.mark.parametrize(
    ("text", "items"),
    [("a, b ,c", ("a", "b", "c")), ("a,,b,", ("a", "b")), ("", ()), ("-", ("-",))],
)
def test_split_list(text: str, items: tuple[str, ...]) -> None:
    assert split_list(text) == items


# --- timings --------------------------------------------------------------------


@pytest.mark.parametrize("text", ["5", "1, 3, 3", "0", ""])
def test_timings_are_kept_verbatim(text: str) -> None:
    assert details(timings=text).timings == text


# --- booleans -----------------------------------------------------------------


@pytest.mark.parametrize("value", ["False", "true", 1, 0, None])
def test_booleans_must_be_real_bools(value: object) -> None:
    raw = parse_form(GOOD_FORM | {"play_game": value})
    result = validate(raw)
    assert isinstance(result, list)
    assert [e.field for e in result] == ["play_game"]


def test_booleans_are_json_booleans() -> None:
    experiment = new_experiment(details(), NOW, FIXED_ID)
    data = experiment_to_dict(experiment)
    assert data["details"]["play_game"] is True
    assert data["details"]["upload_to_storage"] is False
    assert '"play_game": true' in experiment_to_json(experiment)


def test_string_boolean_in_file_is_rejected() -> None:
    data = experiment_to_dict(new_experiment(details(), NOW, FIXED_ID))
    data["details"]["play_game"] = "yes"
    result = experiment_from_json(json.dumps(data))
    assert isinstance(result, list)
    assert [e.field for e in result] == ["details.play_game"]


# --- severity / assess --------------------------------------------------------


def test_assess_valid_form_with_warning_can_save() -> None:
    report = assess(parse_form(GOOD_FORM | {"layout": "Custom64"}), TODAY)
    assert report.can_save
    assert report.errors == ()
    assert [w.field for w in report.warnings] == ["layout"]
    assert report.issues_for("layout")[0].is_warning


def test_assess_errors_block_saving_but_still_show_warnings() -> None:
    form = GOOD_FORM | {"title": "", "layout": "Custom64"}
    report = assess(parse_form(form), TODAY)
    assert not report.can_save
    assert [e.field for e in report.errors] == ["title"]
    assert [w.field for w in report.warnings] == ["layout"]


def test_consistency_error_needs_both_inputs_valid() -> None:
    form = GOOD_FORM | {"best_impedance": "x", "worst_impedance": "1"}
    report = assess(parse_form(form), TODAY)
    assert [e.field for e in report.errors] == ["best_impedance"]
    assert report.warnings == ()


def test_validate_never_returns_warnings() -> None:
    result = validate(parse_form(GOOD_FORM | {"layout": "Custom64"}))
    assert isinstance(result, ExperimentDetails)


# --- results ------------------------------------------------------------------


def test_results_are_optional() -> None:
    assert validate_results(RawResults()) == ExperimentResults()


@pytest.mark.parametrize(
    "value", ["0.633013879709", "0.653061224490", "0.55303", "0", "1", "0.0", "1.0"]
)
def test_metrics_keep_full_precision_and_boundaries(value: str) -> None:
    result = validate_results(RawResults(best_accuracy=value))
    assert isinstance(result, ExperimentResults)
    assert result.best_accuracy == float(value)


def test_zero_results_are_not_missing() -> None:
    raw = RawResults(
        number_of_epochs="0",
        best_accuracy="0",
        best_precision="0",
        best_f1_score="0",
        best_recall="0",
    )
    result = validate_results(raw)
    assert result == ExperimentResults(0, 0.0, 0.0, 0.0, 0.0)


def test_no_cross_metric_rule() -> None:
    # "Best" values may come from different epochs, so F1 is not checked
    # against precision and recall.
    raw = RawResults(best_precision="0.1", best_recall="0.1", best_f1_score="0.9")
    assert isinstance(validate_results(raw), ExperimentResults)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("best_accuracy", "63"),
        ("best_accuracy", "1.0000001"),
        ("best_recall", "-0.1"),
        ("best_f1_score", "x"),
        ("best_precision", "nan"),
        ("number_of_epochs", "-1"),
        ("number_of_epochs", "2.5"),
    ],
)
def test_bad_results(field: str, value: str) -> None:
    result = validate_results(RawResults(**{field: value}))
    assert isinstance(result, list)
    assert [e.field for e in result] == [field]


# --- JSON / schema ------------------------------------------------------------


def full_experiment():
    experiment = new_experiment(details(), NOW, FIXED_ID)
    results = ExperimentResults(
        number_of_epochs=40, best_accuracy=0.633013879709, general_assessment="ok"
    )
    return set_results(experiment, results, NOW)


def test_round_trip_with_all_fields() -> None:
    experiment = full_experiment()
    assert experiment_from_json(experiment_to_json(experiment)) == experiment


def test_round_trip_with_unset_fields() -> None:
    minimal = {name: GOOD_FORM[name] for name in REQUIRED_FIELDS}
    result = validate(parse_form(minimal))
    assert isinstance(result, ExperimentDetails)
    experiment = new_experiment(result, NOW, FIXED_ID)
    data = experiment_to_dict(experiment)
    assert data["details"]["sequence_length"] is None
    assert data["details"]["paradigm"] == []
    assert data["details"]["bad_electrodes"] is None
    assert experiment_from_json(experiment_to_json(experiment)) == experiment


@pytest.mark.parametrize(
    ("text", "stored"), [("", None), ("-", []), ("F3, C3", ["F3", "C3"])]
)
def test_bad_electrode_states_survive_json(text: str, stored: object) -> None:
    experiment = new_experiment(details(bad_electrodes=text), NOW, FIXED_ID)
    data = experiment_to_dict(experiment)
    assert data["details"]["bad_electrodes"] == stored
    assert experiment_from_json(experiment_to_json(experiment)) == experiment


def test_zero_values_survive_json() -> None:
    d = details(sequence_length="0", total_runs="0", total_trials="0", timings="0")
    experiment = set_results(
        new_experiment(d, NOW, FIXED_ID),
        ExperimentResults(0, 0.0, 0.0, 0.0, 0.0),
        NOW,
    )
    data = json.loads(experiment_to_json(experiment))
    assert data["details"]["total_runs"] == 0
    assert data["results"]["best_recall"] == 0.0
    assert experiment_from_json(experiment_to_json(experiment)) == experiment


def test_saved_files_use_schema_version_3() -> None:
    assert SCHEMA_VERSION == 3
    data = experiment_to_dict(full_experiment())
    assert data["schema_version"] == 3
    assert data["details"]["paradigm"][1] == {
        "cue": "arrow left",
        "task": "LEFT HAND MI",
    }
    assert "cues" not in data["details"]
    assert "tasks" not in data["details"]


def test_bad_paradigm_and_results_in_file_report_nested_paths() -> None:
    data = experiment_to_dict(full_experiment())
    data["details"]["paradigm"] = [{"cue": "circle"}]  # task missing
    data["results"]["best_accuracy"] = 7
    result = experiment_from_json(json.dumps(data))
    assert isinstance(result, list)
    assert sorted(e.field for e in result) == [
        "details.paradigm",
        "results.best_accuracy",
    ]


def test_unknown_detail_field_in_file_is_reported_not_dropped() -> None:
    data = experiment_to_dict(full_experiment())
    data["details"]["cues"] = ["circle"]  # v2 field in a v3 file
    result = experiment_from_json(json.dumps(data))
    assert isinstance(result, list)
    assert [e.field for e in result] == ["details.cues"]


def test_non_finite_number_in_file_is_rejected() -> None:
    data = experiment_to_dict(full_experiment())
    data["details"]["ref_impedance"] = math.inf
    result = experiment_from_json(json.dumps(data))  # json writes Infinity
    assert isinstance(result, list)
    assert [e.field for e in result] == ["details.ref_impedance"]


def test_tiny_float_written_with_exponent_loads() -> None:
    d = details(ref_impedance="0.00001")
    experiment = new_experiment(d, NOW, FIXED_ID)
    assert experiment_from_json(experiment_to_json(experiment)) == experiment


def test_schema_version_true_is_rejected() -> None:
    data = experiment_to_dict(full_experiment())
    data["schema_version"] = True
    result = experiment_from_json(json.dumps(data))
    assert isinstance(result, list)
    assert [e.field for e in result] == ["schema_version"]
