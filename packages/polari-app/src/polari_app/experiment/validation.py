"""Check the "New Experiment" form.

The GUI reads the form as text, turns it into a ``RawExperiment`` with
``parse_form`` and checks it with ``validate``::

    result = validate(parse_form({"title": title_edit.text(), ...}))
    if isinstance(result, ExperimentDetails):
        ...  # save it
    else:
        ...  # show each error next to error.field

``validate`` never raises for bad input. It returns every problem at once,
so the user can fix the whole form in one go.

Checking happens in three steps:

1. field rules (``_parse``): every field on its own, e.g. "Pilot must look
   like p3", "Total runs must be a whole number";
2. consistency rules (``CONSISTENCY_RULES``): several valid fields together,
   e.g. "Worst impedance must not be lower than best impedance";
3. warning rules (``WARNING_RULES``): allowed but unusual values.

Steps 1 and 2 give errors (``Severity.ERROR``, saving is blocked), step 3
gives warnings (``Severity.WARNING``, saving is allowed). ``assess`` runs all
three and returns a ``FormReport``, which is what the GUI uses. Nothing in
this module depends on Qt.
"""

import datetime as dt
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from typing import Any

from polari_app.experiment.models import (
    CueTaskPair,
    ExperimentDetails,
    ExperimentResults,
    FieldError,
    RawExperiment,
    RawResults,
    Severity,
)
from polari_app.experiment.vocabulary import KNOWN_LAYOUTS

DATE_FORMAT = "%d-%m-%Y"  # day-month-year, e.g. 14-11-2026 (storage + display)
TIREDNESS_MIN = 0
TIREDNESS_MAX = 10
MAX_LENGTH = {
    "title": 120,
    "pilot": 32,
    "purpose": 2000,
    "experimenter": 80,
    "notes": 5000,
    "substances": 500,
    "layout": 80,
    "timings": 200,
    "general_assessment": 5000,
}
MAX_LIST_ITEM_LENGTH = 80

# Pilot ids are used in folder names, so they must be folder-safe. Every
# pilot in the Notion database is a lowercase "p" followed by digits (p3,
# p18). ASCII digits only: [0-9], not \d, which also matches e.g. "٣".
PILOT_PATTERN = re.compile(r"p[0-9]+")
DATE_PATTERN = re.compile(r"[0-9]{2}-[0-9]{2}-[0-9]{4}")
SLASH_DATE = re.compile(r"[0-9]{2}/[0-9]{2}/[0-9]{4}")
DIGITS_ONLY_DATE = re.compile(r"[0-9]{8}")
# Plain decimal numbers with a dot, optionally with an exponent (Python
# writes very small floats as e.g. 1e-05). No "_", no "," and no "inf"/"nan".
NUMBER_PATTERN = re.compile(r"-?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][-+]?[0-9]+)?")
WHOLE_NUMBER_PATTERN = re.compile(r"-?[0-9]+")

LABELS = {
    "title": "Title",
    "pilot": "Pilot",
    "purpose": "Purpose",
    "tiredness": "Tiredness",
    "experimenter": "Experimenter",
    "date": "Date",
    "notes": "Notes",
    "substances": "Substances",
    "layout": "Layout",
    "ref_impedance": "Ref Impedance",
    "ref_impedance_2": "Ref Impedance (2nd)",
    "best_impedance": "Best Impedance",
    "worst_impedance": "Worst Impedance",
    "bad_electrodes": "Bad Electrodes",
    "paradigm": "Cues → Tasks",
    "cues": "Cues",
    "tasks": "Tasks",
    "timings": "Timings",
    "sequence_length": "Sequence length",
    "total_runs": "Total runs",
    "total_trials": "Total trials",
    "play_game": "Play game",
    "upload_to_storage": "Upload to storage",
    "number_of_epochs": "Number of epochs",
    "best_accuracy": "Best accuracy",
    "best_precision": "Best precision",
    "best_f1_score": "Best F1 score",
    "best_recall": "Best recall",
    "general_assessment": "General assessment",
}
"""Human-readable field names used in messages and by the GUI."""

REQUIRED_FIELDS = ("title", "pilot", "purpose", "tiredness", "date")
"""Fields that must be filled in. Everything else is optional."""

BOOL_FIELDS = ("play_game", "upload_to_storage")
TEXT_FIELDS = (
    "title",
    "purpose",
    "experimenter",
    "notes",
    "substances",
    "layout",
    "timings",
)
IMPEDANCE_FIELDS = (
    "ref_impedance",
    "ref_impedance_2",
    "best_impedance",
    "worst_impedance",
)
COUNT_FIELDS = ("sequence_length", "total_runs", "total_trials")
METRIC_FIELDS = ("best_accuracy", "best_precision", "best_f1_score", "best_recall")
NONE_MARKER = "-"
"""Notion writes a lone "-" for "none", e.g. "Bad Electrodes: -"."""


# --- Form input ---------------------------------------------------------------


def parse_form(values: Mapping[str, object]) -> RawExperiment:
    """Turn the form's values into a ``RawExperiment``.

    Missing keys become empty strings (or ``False`` for checkboxes, ``()``
    for the paradigm). Unknown keys are ignored, so the GUI can pass extra
    widgets without breaking anything.
    """
    names = {f.name for f in fields(RawExperiment)}
    # Any: the value types are checked by ``validate``, not here.
    known: dict[str, Any] = {k: v for k, v in values.items() if k in names}
    return RawExperiment(**known)


def normalize_date_text(text: str) -> str:
    """Bring typed dates into the storage shape ``DD-MM-YYYY``.

    ``23122024`` and ``23/12/2024`` both become ``23-12-2024``. Slashes are
    read as day/month/year, the order the Notion database uses
    (``28/06/2026``, ``14/11/2026``). Anything else is returned stripped but
    unchanged, so ``validate`` can report it.
    """
    stripped = text.strip()
    if DIGITS_ONLY_DATE.fullmatch(stripped):
        return f"{stripped[:2]}-{stripped[2:4]}-{stripped[4:]}"
    if SLASH_DATE.fullmatch(stripped):
        return stripped.replace("/", "-")
    return stripped


def format_date(value: dt.date) -> str:
    """The display and storage text of a date, e.g. ``14-11-2026``."""
    return value.strftime(DATE_FORMAT)


def split_list(text: str) -> tuple[str, ...]:
    """Split comma-separated text into stripped, non-empty items."""
    items = tuple(item.strip() for item in text.split(","))
    return tuple(item for item in items if item)


def join_list(items: tuple[str, ...]) -> str:
    """The inverse of ``split_list`` for display in a text field."""
    return ", ".join(items)


def number_text(value: float | None) -> str:
    """Form and display text of a stored number; "" for None.

    Exact (``repr`` is the shortest text that reads back as the same float),
    without a trailing ".0": 2.0 -> "2", 0.0 -> "0", 0.633 -> "0.633".
    """
    if value is None:
        return ""
    text = repr(value)
    return text[:-2] if text.endswith(".0") else text


def bad_electrodes_text(value: tuple[str, ...] | None) -> str:
    """Form text for stored bad electrodes: "" (not recorded), "-" or a list."""
    if value is None:
        return ""
    return join_list(value) if value else NONE_MARKER


def to_raw(details: ExperimentDetails) -> RawExperiment:
    """The form input that describes stored details (the inverse of ``validate``).

    ``validate(to_raw(d)) == d`` holds for every valid ``d``, so loading an
    experiment into the form and saving it unchanged never changes data.
    """

    return RawExperiment(
        title=details.title,
        pilot=details.pilot,
        purpose=details.purpose,
        tiredness=str(details.tiredness),
        experimenter=details.experimenter,
        date=format_date(details.date),
        notes=details.notes,
        substances=details.substances,
        layout=details.layout,
        ref_impedance=number_text(details.ref_impedance),
        ref_impedance_2=number_text(details.ref_impedance_2),
        best_impedance=number_text(details.best_impedance),
        worst_impedance=number_text(details.worst_impedance),
        bad_electrodes=bad_electrodes_text(details.bad_electrodes),
        paradigm=tuple((pair.cue, pair.task) for pair in details.paradigm),
        timings=details.timings,
        sequence_length=number_text(details.sequence_length),
        total_runs=number_text(details.total_runs),
        total_trials=number_text(details.total_trials),
        play_game=details.play_game,
        upload_to_storage=details.upload_to_storage,
    )


# --- Field rules --------------------------------------------------------------


def validate(raw: RawExperiment) -> ExperimentDetails | list[FieldError]:
    """Return the checked details, or the list of all errors (never empty).

    Only blocking problems are returned. Warnings come from
    ``check_warnings`` and never stop an experiment from being created.
    """
    values, errors = _parse(raw)
    errors += _run_rules(CONSISTENCY_RULES, values, dt.date.today())
    if errors:
        return errors
    return ExperimentDetails(**values)


def _parse(raw: RawExperiment) -> tuple[dict[str, Any], list[FieldError]]:
    """Check every field on its own.

    Returns the typed values of the fields that are valid (a field with an
    error is left out) and all errors, in form order.
    """
    errors: list[FieldError] = []
    values: dict[str, Any] = {}

    def keep(name: str, parse: Callable[[], object]) -> None:
        before = len(errors)
        value = parse()
        if len(errors) == before:
            values[name] = value

    keep("title", lambda: _text(raw.title, "title", errors, required=True))
    keep("pilot", lambda: _pilot(raw.pilot, errors))
    keep("purpose", lambda: _text(raw.purpose, "purpose", errors, required=True))
    keep("tiredness", lambda: _tiredness(raw.tiredness, errors))
    keep("date", lambda: _date(raw.date, errors))
    keep("experimenter", lambda: _text(raw.experimenter, "experimenter", errors))
    keep("notes", lambda: _text(raw.notes, "notes", errors))
    keep("substances", lambda: _text(raw.substances, "substances", errors))
    keep("layout", lambda: _text(raw.layout, "layout", errors))
    for name in IMPEDANCE_FIELDS:
        keep(name, lambda n=name: _optional_float(getattr(raw, n), n, errors))
    keep("bad_electrodes", lambda: _bad_electrodes(raw.bad_electrodes, errors))
    keep("paradigm", lambda: _paradigm(raw.paradigm, errors))
    keep("timings", lambda: _text(raw.timings, "timings", errors))
    for name in COUNT_FIELDS:
        keep(name, lambda n=name: _optional_count(getattr(raw, n), n, errors))
    for name in BOOL_FIELDS:
        keep(name, lambda n=name: _bool(getattr(raw, n), n, errors))
    return values, errors


def validate_results(raw: RawResults) -> ExperimentResults | list[FieldError]:
    """Check the results section. Every field is optional."""
    errors: list[FieldError] = []
    epochs = _optional_count(raw.number_of_epochs, "number_of_epochs", errors)
    accuracy = _optional_fraction(raw.best_accuracy, "best_accuracy", errors)
    precision = _optional_fraction(raw.best_precision, "best_precision", errors)
    f1_score = _optional_fraction(raw.best_f1_score, "best_f1_score", errors)
    recall = _optional_fraction(raw.best_recall, "best_recall", errors)
    assessment = _text(raw.general_assessment, "general_assessment", errors)
    if errors:
        return errors
    return ExperimentResults(
        number_of_epochs=epochs,
        best_accuracy=accuracy,
        best_precision=precision,
        best_f1_score=f1_score,
        best_recall=recall,
        general_assessment=assessment,
    )


def _text(
    value: object, field: str, errors: list[FieldError], required: bool = False
) -> str:
    label = LABELS[field]
    if not isinstance(value, str):
        errors.append(FieldError(field, f"{label} must be text (got {value!r})."))
        return ""
    text = value.strip()
    limit = MAX_LENGTH[field]
    if required and not text:
        errors.append(FieldError(field, f"{label} is required."))
    elif len(text) > limit:
        message = f"{label} is too long: {len(text)} characters, the limit is {limit}."
        errors.append(FieldError(field, message))
    return text


def _pilot(value: str, errors: list[FieldError]) -> str:
    pilot = _text(value, "pilot", errors, required=True)
    length_ok = 0 < len(pilot) <= MAX_LENGTH["pilot"]
    if length_ok and not PILOT_PATTERN.fullmatch(pilot):
        message = (
            "Pilot must be a lowercase 'p' followed by digits, e.g. p3 or p18 "
            f"(got {pilot!r}). It is used in folder names."
        )
        errors.append(FieldError("pilot", message))
    return pilot


def _tiredness(value: str, errors: list[FieldError]) -> int | None:
    text = value.strip()
    allowed = f"a whole number from {TIREDNESS_MIN} to {TIREDNESS_MAX}"
    if not text:
        errors.append(FieldError("tiredness", f"Tiredness is required ({allowed})."))
        return None

    try:
        number = int(text)
    except ValueError:
        number = None
    if number is None or not TIREDNESS_MIN <= number <= TIREDNESS_MAX:
        message = f"Tiredness must be {allowed} (got {text})."
        errors.append(FieldError("tiredness", message))
        return None
    return number


def _date(value: str, errors: list[FieldError]) -> dt.date | None:
    text = normalize_date_text(value)
    hint = "DD-MM-YYYY or DD/MM/YYYY, e.g. 14-11-2026"
    if not text:
        errors.append(FieldError("date", f"Date is required ({hint})."))
        return None

    # strptime alone would also accept "1-11-2026", so check the shape first.
    if DATE_PATTERN.fullmatch(text):
        try:
            return dt.datetime.strptime(text, DATE_FORMAT).date()
        except ValueError:  # right shape but not a real day, e.g. 30-02-2026
            pass
    message = f"Date must be a real date ({hint}), got {value.strip()!r}."
    errors.append(FieldError("date", message))
    return None


def _optional_float(value: str, field: str, errors: list[FieldError]) -> float | None:
    text = value.strip()
    if not text:
        return None
    label = LABELS[field]
    number = float(text) if NUMBER_PATTERN.fullmatch(text) else None
    if number is None or not math.isfinite(number):
        message = f"{label} must be a number like 0.44, with a dot (got {text!r})."
        errors.append(FieldError(field, message))
        return None
    if number < 0:
        errors.append(FieldError(field, f"{label} cannot be negative (got {text})."))
        return None
    return number


def _optional_fraction(
    value: str, field: str, errors: list[FieldError]
) -> float | None:
    before = len(errors)
    number = _optional_float(value, field, errors)
    if number is not None and number > 1 and len(errors) == before:
        message = (
            f"{LABELS[field]} must be a fraction from 0 to 1, e.g. 0.63 "
            f"(got {value.strip()})."
        )
        errors.append(FieldError(field, message))
        return None
    return number


def _optional_count(value: str, field: str, errors: list[FieldError]) -> int | None:
    """A whole number >= 0, or None when empty. ``0`` is a real value."""
    text = value.strip()
    if not text:
        return None
    label = LABELS[field]
    if not WHOLE_NUMBER_PATTERN.fullmatch(text):
        message = f"{label} must be a whole number (got {text!r})."
        errors.append(FieldError(field, message))
        return None
    number = int(text)
    if number < 0:
        errors.append(FieldError(field, f"{label} cannot be negative (got {number})."))
        return None
    return number


def _bad_electrodes(text: str, errors: list[FieldError]) -> tuple[str, ...] | None:
    """ "" -> None (not recorded), "-" -> () (none), "F3, C3" -> ("F3", "C3")."""
    if not text.strip():
        return None
    items = split_list(text)
    if items == (NONE_MARKER,):
        return ()
    label = LABELS["bad_electrodes"]
    if not items:
        # Only commas: neither "none" (that is "-") nor any names. Guessing
        # either meaning would store something the user did not say.
        message = (
            f"{label}: enter electrode names (e.g. F3, C3), '-' for none, "
            "or leave the field empty if not recorded."
        )
        errors.append(FieldError("bad_electrodes", message))
        return None
    if NONE_MARKER in items:
        message = f"{label}: '-' means 'none' and cannot be combined with names."
        errors.append(FieldError("bad_electrodes", message))
        return None
    too_long = [item for item in items if len(item) > MAX_LIST_ITEM_LENGTH]
    if too_long:
        message = (
            f"{label}: each entry may have at most {MAX_LIST_ITEM_LENGTH} "
            f"characters ({too_long[0][:20]!r}... is too long)."
        )
        errors.append(FieldError("bad_electrodes", message))
        return None
    return items


def _paradigm(
    rows: tuple[tuple[str, str], ...], errors: list[FieldError]
) -> tuple[CueTaskPair, ...]:
    """Check the cue/task rows. Blank rows are ignored; order is kept.

    An empty paradigm is allowed (not configured yet). A configured one must
    be complete and unambiguous:

    * every row needs both a cue and a task;
    * one cue cannot stand for two different tasks.

    The same cue -> task row twice is allowed here (it gets a warning).
    """
    problems: list[str] = []
    pairs: list[CueTaskPair] = []
    shape_ok = isinstance(rows, tuple) and all(
        isinstance(row, tuple)
        and len(row) == 2
        and all(isinstance(part, str) for part in row)
        for row in rows
    )
    if not shape_ok:
        errors.append(FieldError("paradigm", "Must be a list of (cue, task) rows."))
        return ()
    for number, (cue_text, task_text) in enumerate(rows, start=1):
        cue, task = cue_text.strip(), task_text.strip()
        if not cue and not task:
            continue
        if not cue or not task:
            missing = "cue" if not cue else "task"
            problems.append(f"row {number} has no {missing}")
            continue
        if max(len(cue), len(task)) > MAX_LIST_ITEM_LENGTH:
            problems.append(
                f"row {number} is longer than {MAX_LIST_ITEM_LENGTH} characters"
            )
            continue
        pairs.append(CueTaskPair(cue, task))

    tasks_by_cue: dict[str, list[str]] = {}
    for pair in pairs:
        known = tasks_by_cue.setdefault(pair.cue, [])
        if pair.task not in known:
            known.append(pair.task)
    for cue, tasks in tasks_by_cue.items():
        if len(tasks) > 1:
            problems.append(
                f"cue {cue!r} is paired with different tasks ({', '.join(tasks)}); "
                "a cue must mean one task"
            )

    if problems:
        text = "; ".join(problems)
        message = f"Every cue needs exactly one task: {text[0].upper()}{text[1:]}."
        errors.append(FieldError("paradigm", message))
        return ()
    return tuple(pairs)


def _bool(value: object, field: str, errors: list[FieldError]) -> bool:
    # bool only: a string such as "False" would otherwise count as True.
    if not isinstance(value, bool):
        message = f"{LABELS[field]} must be true or false (got {value!r})."
        errors.append(FieldError(field, message))
        return False
    return value


# --- Rules over several fields -------------------------------------------------


@dataclass(frozen=True, slots=True)
class Rule:
    """A check over one or more already valid fields.

    ``inputs`` names every field ``check`` reads. ``check`` gets a dict with
    exactly those fields (reading any other field raises ``KeyError``) plus
    today's date, and returns a message or None. A rule only runs when all
    its inputs are valid, so it never works on invalid or made-up values.
    The message is reported on ``field`` with ``severity``.
    """

    field: str
    inputs: tuple[str, ...]
    check: Callable[[Mapping[str, Any], dt.date], str | None]
    severity: Severity = Severity.WARNING


def _impedance_order(v: Mapping[str, Any], _today: dt.date) -> str | None:
    best, worst = v["best_impedance"], v["worst_impedance"]
    if best is not None and worst is not None and worst < best:
        return (
            f"Worst impedance ({worst:.15g}) cannot be lower than best impedance "
            f"({best:.15g}). Are the two values swapped?"
        )
    return None


def _future_date(v: Mapping[str, Any], today: dt.date) -> str | None:
    if v["date"] > today:
        return f"The date {format_date(v['date'])} is in the future."
    return None


def _unknown_layout(v: Mapping[str, Any], _today: dt.date) -> str | None:
    layout = v["layout"]
    if not layout or layout in KNOWN_LAYOUTS:
        return None
    return (
        f"Layout {layout!r} is not one of the known layouts "
        f"({', '.join(KNOWN_LAYOUTS)}). Allowed, but check the spelling."
    )


def _repeated_pairs(v: Mapping[str, Any], _today: dt.date) -> str | None:
    pairs: tuple[CueTaskPair, ...] = v["paradigm"]
    repeated = [p for i, p in enumerate(pairs) if p in pairs[:i]]
    if not repeated:
        return None
    names = ", ".join(dict.fromkeys(f"{p.cue} → {p.task}" for p in repeated))
    return f"The same cue/task row appears more than once: {names}."


CONSISTENCY_RULES: tuple[Rule, ...] = (
    Rule(
        "worst_impedance",
        ("best_impedance", "worst_impedance"),
        _impedance_order,
        Severity.ERROR,
    ),
)
"""Errors that need more than one field. Evidence for each decision:
gui-notes/EXPERIMENT_MODEL_ALIGNMENT_REPORT.md."""

WARNING_RULES: tuple[Rule, ...] = (
    Rule("date", ("date",), _future_date),
    Rule("layout", ("layout",), _unknown_layout),
    Rule("paradigm", ("paradigm",), _repeated_pairs),
)
"""All warnings, in display order."""


def _run_rules(
    rules: tuple[Rule, ...], values: Mapping[str, Any], today: dt.date
) -> list[FieldError]:
    found: list[FieldError] = []
    for rule in rules:
        if not all(name in values for name in rule.inputs):
            continue  # an input is invalid: say nothing rather than guess
        inputs = {name: values[name] for name in rule.inputs}
        message = rule.check(inputs, today)
        if message:
            found.append(FieldError(rule.field, message, rule.severity))
    return found


def check_warnings(
    details: ExperimentDetails, today: dt.date | None = None
) -> list[FieldError]:
    """Unusual but allowed values. Every item has ``Severity.WARNING``.

    ``today`` is a parameter so tests do not depend on the clock.
    """
    values = {f.name: getattr(details, f.name) for f in fields(ExperimentDetails)}
    return _run_rules(WARNING_RULES, values, today or dt.date.today())


# --- Combined report for the GUI ---------------------------------------------


@dataclass(frozen=True, slots=True)
class FormReport:
    """Everything the GUI needs to show the state of a form.

    ``details`` is set when there are no errors, i.e. when saving is allowed.
    """

    details: ExperimentDetails | None
    errors: tuple[FieldError, ...] = ()
    warnings: tuple[FieldError, ...] = ()

    @property
    def can_save(self) -> bool:
        return self.details is not None

    @property
    def issues(self) -> tuple[FieldError, ...]:
        return self.errors + self.warnings

    def issues_for(self, field: str) -> tuple[FieldError, ...]:
        """Errors first, then warnings, for one field."""
        return tuple(issue for issue in self.issues if issue.field == field)


def assess(raw: RawExperiment, today: dt.date | None = None) -> FormReport:
    """Validate the form and look for warnings.

    Warnings are shown even while other fields still have errors, so the
    user sees them early. A rule is only computed when every field it reads
    is valid (see ``Rule.inputs``); no stand-in values are used.
    """
    today = today or dt.date.today()
    values, errors = _parse(raw)
    errors += _run_rules(CONSISTENCY_RULES, values, today)
    warnings = tuple(_run_rules(WARNING_RULES, values, today))
    if errors:
        return FormReport(details=None, errors=tuple(errors), warnings=warnings)
    return FormReport(details=ExperimentDetails(**values), warnings=warnings)
