"""Turn experiments into JSON and back.

The JSON is what the storage layer (WebDAV) uploads. Loading checks a file
as carefully as the form: a broken or hand-edited file gives a list of
``FieldError`` instead of a crash. Nested fields are named like
``details.tiredness`` or ``recordings[0].sample_rate_hz``.

Booleans are stored as JSON ``true``/``false``, unset numbers as ``null``,
the paradigm as a list of ``{"cue": ..., "task": ...}`` objects and bad
electrodes as ``null`` (not recorded), ``[]`` (none) or a list of names.

Loading works in two steps: first check every field and collect the
problems, then, only if there are none, build the objects. Older files are
migrated while loading (see ``_migrate_details``) and always saved again as
``SCHEMA_VERSION``.
"""

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import fields
from typing import Any, TypeGuard
from uuid import UUID

from polari_app.experiment.models import (
    SCHEMA_VERSION,
    Comment,
    Experiment,
    ExperimentDetails,
    ExperimentResults,
    FieldError,
    RawExperiment,
    RawResults,
    Recording,
)
from polari_app.experiment.validation import (
    BOOL_FIELDS,
    DATE_FORMAT,
    NONE_MARKER,
    join_list,
    parse_form,
    validate,
    validate_results,
)

SUPPORTED_SCHEMA_VERSIONS = (1, 2, SCHEMA_VERSION)
"""Versions that can be loaded. Files are always saved as SCHEMA_VERSION.

* v1 has no Notion fields and no results; those load as "not set".
* v2 has ``cues`` and ``tasks`` as two lists; they are paired by position
  (only if both have the same length) into ``paradigm``. Its
  ``bad_electrodes: []`` could mean "none" or "not filled in", so it loads
  as "not recorded" (``None``).
"""

# --- Saving ------------------------------------------------------------------


def experiment_to_json(experiment: Experiment) -> str:
    """Stable, human-readable JSON (sorted keys, so diffs stay small)."""
    data = experiment_to_dict(experiment)
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)


def experiment_to_dict(experiment: Experiment) -> dict[str, Any]:
    """A JSON-ready dict of the experiment."""
    details = experiment.details
    return {
        "schema_version": SCHEMA_VERSION,
        "id": str(experiment.id),
        "revision": experiment.revision,
        "created_at": experiment.created_at.isoformat(),
        "updated_at": experiment.updated_at.isoformat(),
        "local_only": experiment.local_only,
        "details": {
            "title": details.title,
            "pilot": details.pilot,
            "purpose": details.purpose,
            "tiredness": details.tiredness,
            "date": details.date.strftime(DATE_FORMAT),
            "experimenter": details.experimenter,
            "notes": details.notes,
            "substances": details.substances,
            "layout": details.layout,
            "ref_impedance": details.ref_impedance,
            "ref_impedance_2": details.ref_impedance_2,
            "best_impedance": details.best_impedance,
            "worst_impedance": details.worst_impedance,
            "bad_electrodes": (
                None if details.bad_electrodes is None else list(details.bad_electrodes)
            ),
            "paradigm": [{"cue": p.cue, "task": p.task} for p in details.paradigm],
            "timings": details.timings,
            "sequence_length": details.sequence_length,
            "total_runs": details.total_runs,
            "total_trials": details.total_trials,
            "play_game": details.play_game,
            "upload_to_storage": details.upload_to_storage,
        },
        "results": _results_to_dict(experiment.results),
        "recordings": [_recording_to_dict(r) for r in experiment.recordings],
        "comments": [_comment_to_dict(c) for c in experiment.comments],
    }


def _results_to_dict(results: ExperimentResults) -> dict[str, Any]:
    return {
        "number_of_epochs": results.number_of_epochs,
        "best_accuracy": results.best_accuracy,
        "best_precision": results.best_precision,
        "best_f1_score": results.best_f1_score,
        "best_recall": results.best_recall,
        "general_assessment": results.general_assessment,
    }


def _recording_to_dict(recording: Recording) -> dict[str, Any]:
    return {
        "id": str(recording.id),
        "file_name": recording.file_name,
        "started_at": recording.started_at.isoformat(),
        "duration_s": recording.duration_s,
        "sample_rate_hz": recording.sample_rate_hz,
        "channel_count": recording.channel_count,
        "marker_stream": recording.marker_stream,
    }


def _comment_to_dict(comment: Comment) -> dict[str, Any]:
    return {
        "author": comment.author,
        "created_at": comment.created_at.isoformat(),
        "text": comment.text,
    }


# --- Loading -----------------------------------------------------------------


def experiment_from_json(text: str) -> Experiment | list[FieldError]:
    """Load an experiment from JSON. Returns errors instead of raising."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        message = f"Not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})."
        return [FieldError("file", message)]
    return experiment_from_dict(data)


def experiment_from_dict(data: object) -> Experiment | list[FieldError]:
    """Load an experiment from an already parsed JSON object."""
    if not isinstance(data, dict):
        return [FieldError("file", "The top level must be a JSON object.")]

    version = data.get("schema_version")
    # bool is a subclass of int, so `True` would otherwise match version 1.
    if isinstance(version, bool) or version not in SUPPORTED_SCHEMA_VERSIONS:
        expected = " or ".join(str(v) for v in SUPPORTED_SCHEMA_VERSIONS)
        message = f"Unsupported schema version {version!r}, expected {expected}."
        return [FieldError("schema_version", message)]

    # Step 1: check everything.
    errors: list[FieldError] = []
    _check_fields(data, EXPERIMENT_CHECKS, "", errors)
    details = _load_details(data.get("details"), version, errors)
    results = _load_results(data.get("results"), errors)
    _check_list(data, "recordings", RECORDING_CHECKS, errors)
    _check_list(data, "comments", COMMENT_CHECKS, errors)
    if errors or details is None or results is None:
        return errors

    # Step 2: every value is known to be fine, so build the objects.
    return Experiment(
        id=UUID(data["id"]),
        details=details,
        revision=data["revision"],
        created_at=dt.datetime.fromisoformat(data["created_at"]),
        updated_at=dt.datetime.fromisoformat(data["updated_at"]),
        local_only=data["local_only"],
        recordings=tuple(_build_recording(r) for r in data.get("recordings", [])),
        comments=tuple(_build_comment(c) for c in data.get("comments", [])),
        results=results,
    )


DETAIL_KEYS = frozenset(f.name for f in fields(RawExperiment))


def _load_details(
    data: object, version: int, errors: list[FieldError]
) -> ExperimentDetails | None:
    if not isinstance(data, dict):
        errors.append(FieldError("details", "Missing or not an object."))
        return None
    problems: list[FieldError] = []
    data = _migrate_details(data, version, problems)
    # Stored files follow the same rules as the form. The form gives text
    # (real bools for checkboxes, (cue, task) rows for the paradigm), so turn
    # the stored values back into that shape first.
    values: dict[str, object] = {}
    for key, value in data.items():
        path = f"details.{key}"
        if key not in DETAIL_KEYS:
            # Never drop data silently: a field we do not know is an error.
            problems.append(FieldError(path, "Unknown field."))
        elif key in BOOL_FIELDS:
            if isinstance(value, bool):
                values[key] = value
            else:
                problems.append(
                    FieldError(path, f"Must be true or false (got {value!r}).")
                )
        elif key == "bad_electrodes":
            if value is None:
                values[key] = ""
            elif _is_text_list(value):
                values[key] = join_list(tuple(value)) if value else NONE_MARKER
            else:
                message = "Must be null or a list of non-empty strings without commas."
                problems.append(FieldError(path, message))
        elif key == "paradigm":
            rows = _paradigm_rows(value)
            if rows is None:
                message = 'Must be a list of {"cue": "...", "task": "..."} objects.'
                problems.append(FieldError(path, message))
            else:
                values[key] = rows
        else:
            values[key] = "" if value is None else str(value)

    result = validate(parse_form(values))
    reported = {p.field for p in problems}
    if isinstance(result, list):
        problems.extend(
            FieldError(f"details.{e.field}", e.message)
            for e in result
            if f"details.{e.field}" not in reported
        )
    if problems or isinstance(result, list):
        errors.extend(problems)
        return None
    return result


def _migrate_details(
    data: dict[str, Any], version: int, problems: list[FieldError]
) -> dict[str, Any]:
    """Bring an older ``details`` object to the current layout.

    Nothing is guessed: a v2 file whose cue and task lists have different
    lengths cannot be paired and is reported instead of loaded.
    """
    if version != 2:
        return data  # v1 has none of the changed fields; v3 is current
    migrated = dict(data)
    cues, tasks = migrated.pop("cues", []), migrated.pop("tasks", [])
    for key, value in (("cues", cues), ("tasks", tasks)):
        if not _is_text_list(value):
            message = "Must be a list of non-empty strings without commas."
            problems.append(FieldError(f"details.{key}", message))
    if _is_text_list(cues) and _is_text_list(tasks):
        if len(cues) == len(tasks):
            migrated["paradigm"] = [
                {"cue": c, "task": t} for c, t in zip(cues, tasks, strict=True)
            ]
        else:
            message = (
                f"Schema v2 file has {len(cues)} cue(s) but {len(tasks)} task(s); "
                "they cannot be paired without guessing. Fix the file first."
            )
            problems.append(FieldError("details.cues", message))
    if migrated.get("bad_electrodes") == []:
        migrated["bad_electrodes"] = None  # v2 could not tell "none" from "unset"
    return migrated


def _paradigm_rows(value: object) -> tuple[tuple[str, str], ...] | None:
    if not isinstance(value, list):
        return None
    rows: list[tuple[str, str]] = []
    for item in value:
        if not (
            isinstance(item, dict)
            and set(item) == {"cue", "task"}
            and isinstance(item["cue"], str)
            and isinstance(item["task"], str)
            and item["cue"].strip()
            and item["task"].strip()
        ):
            return None
        rows.append((item["cue"], item["task"]))
    return tuple(rows)


def _is_text_list(value: object) -> TypeGuard[list[str]]:
    return isinstance(value, list) and all(
        isinstance(item, str) and item.strip() == item and item and "," not in item
        for item in value
    )


def _load_results(data: object, errors: list[FieldError]) -> ExperimentResults | None:
    if data is None:  # schema version 1 files have no results
        return ExperimentResults()
    if not isinstance(data, dict):
        errors.append(FieldError("results", "Must be an object."))
        return None
    names = {f.name for f in fields(RawResults)}
    as_text = {
        key: "" if value is None else str(value)
        for key, value in data.items()
        if key in names
    }
    result = validate_results(RawResults(**as_text))
    if isinstance(result, list):
        errors.extend(FieldError(f"results.{e.field}", e.message) for e in result)
        return None
    return result


def _build_recording(data: dict[str, Any]) -> Recording:
    return Recording(
        id=UUID(data["id"]),
        file_name=data["file_name"],
        started_at=dt.datetime.fromisoformat(data["started_at"]),
        duration_s=float(data["duration_s"]),
        sample_rate_hz=float(data["sample_rate_hz"]),
        channel_count=data["channel_count"],
        marker_stream=data.get("marker_stream") or "",
    )


def _build_comment(data: dict[str, Any]) -> Comment:
    return Comment(
        author=data["author"],
        created_at=dt.datetime.fromisoformat(data["created_at"]),
        text=data["text"],
    )


# --- Field checks ------------------------------------------------------------
# Each check takes a value from the file and returns an error message,
# or None if the value is fine.

Check = Callable[[object], str | None]
EXAMPLE_TIME = "'2026-11-14T10:00:00+01:00'"


def _check_uuid(value: object) -> str | None:
    if isinstance(value, str):
        try:
            UUID(value)
            return None
        except ValueError:
            pass
    return f"Must be a UUID (got {value!r})."


def _check_timestamp(value: object) -> str | None:
    if not isinstance(value, str):
        return f"Must be an ISO date and time like {EXAMPLE_TIME} (got {value!r})."
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return f"Must be an ISO date and time like {EXAMPLE_TIME} (got {value!r})."
    if parsed.tzinfo is None:
        return f"Must include a time zone like {EXAMPLE_TIME} (got {value!r})."
    return None


def _check_whole_number(value: object, minimum: int) -> str | None:
    # bool is a subclass of int in Python, so True would pass as 1.
    if isinstance(value, bool) or not isinstance(value, int):
        return f"Must be a whole number (got {value!r})."
    if value < minimum:
        return f"Must be at least {minimum} (got {value})."
    return None


def _check_revision(value: object) -> str | None:
    return _check_whole_number(value, minimum=0)


def _check_channel_count(value: object) -> str | None:
    return _check_whole_number(value, minimum=1)


def _check_positive_number(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        return f"Must be a number of at least 0 (got {value!r})."
    return None


def _check_bool(value: object) -> str | None:
    if not isinstance(value, bool):
        return f"Must be true or false (got {value!r})."
    return None


def _check_required_text(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return "Must be a non-empty string."
    return None


def _check_optional_text(value: object) -> str | None:
    if value is not None and not isinstance(value, str):
        return "Must be a string."
    return None


EXPERIMENT_CHECKS: dict[str, Check] = {
    "id": _check_uuid,
    "revision": _check_revision,
    "created_at": _check_timestamp,
    "updated_at": _check_timestamp,
    "local_only": _check_bool,
}

RECORDING_CHECKS: dict[str, Check] = {
    "id": _check_uuid,
    "file_name": _check_required_text,
    "started_at": _check_timestamp,
    "duration_s": _check_positive_number,
    "sample_rate_hz": _check_positive_number,
    "channel_count": _check_channel_count,
    "marker_stream": _check_optional_text,
}

COMMENT_CHECKS: dict[str, Check] = {
    "author": _check_required_text,
    "created_at": _check_timestamp,
    "text": _check_required_text,
}


def _check_fields(
    data: dict[str, Any], checks: dict[str, Check], path: str, errors: list[FieldError]
) -> None:
    for key, check in checks.items():
        problem = check(data.get(key))
        if problem:
            errors.append(FieldError(f"{path}.{key}" if path else key, problem))


def _check_list(
    data: dict[str, Any], key: str, checks: dict[str, Check], errors: list[FieldError]
) -> None:
    items = data.get(key, [])
    if not isinstance(items, list):
        errors.append(FieldError(key, "Must be a list."))
        return
    for i, item in enumerate(items):
        path = f"{key}[{i}]"
        if isinstance(item, dict):
            _check_fields(item, checks, path, errors)
        else:
            errors.append(FieldError(path, "Must be an object."))
