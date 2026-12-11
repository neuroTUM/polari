"""Application logic and the in-memory store, without Qt."""

import datetime as dt
from dataclasses import replace

import pytest
from polari_app.controller import ExperimentController
from polari_app.experiment import RawExperiment, RawResults, revise
from polari_app.experiment.repository import (
    InMemoryExperimentRepository,
    RepositoryError,
)
from polari_app.experiment.samples import sample_experiments

NOW = dt.datetime(2026, 11, 14, 10, 0, tzinfo=dt.UTC)

VALID = RawExperiment(
    title="Synthetic run",
    pilot="p5",
    purpose="Synthetic.",
    tiredness="2",
    date="14-11-2026",
    paradigm=(("circle", "REST"), ("arrow left", "LEFT HAND MI")),
)


def controller(empty: bool = True) -> ExperimentController:
    repository = InMemoryExperimentRepository([] if empty else sample_experiments())
    return ExperimentController(repository, clock=lambda: NOW)


def test_create_valid_experiment() -> None:
    c = controller()
    outcome = c.create(VALID)
    assert outcome.experiment is not None
    assert outcome.experiment.local_only
    assert c.list_experiments() == [outcome.experiment]


def test_create_is_blocked_by_errors() -> None:
    c = controller()
    outcome = c.create(RawExperiment(title="only a title"))
    assert outcome.experiment is None
    assert not outcome.report.can_save
    assert c.list_experiments() == []


def test_create_is_allowed_with_warnings() -> None:
    c = controller()
    unusual = replace(VALID, layout="Custom64", date="30-11-2026")
    outcome = c.create(unusual)
    assert outcome.experiment is not None
    assert {w.field for w in outcome.report.warnings} == {"date", "layout"}


def test_edit_details_bumps_revision() -> None:
    c = controller()
    created = c.create(VALID).experiment
    assert created is not None
    edited = c.edit_details(created.id, replace(VALID, title="New"))
    assert edited.experiment is not None
    assert edited.experiment.revision == 1
    assert c.get(created.id) == edited.experiment


def test_edit_results_and_comment() -> None:
    c = controller()
    created = c.create(VALID).experiment
    assert created is not None
    bad = c.edit_results(created.id, RawResults(best_accuracy="2"))
    assert [e.field for e in bad.errors] == ["best_accuracy"]
    good = c.edit_results(created.id, RawResults(best_accuracy="0.7"))
    assert good.experiment is not None
    assert good.experiment.results.best_accuracy == 0.7
    commented = c.add_comment(created.id, "Tester", "Synthetic note")
    assert commented.experiment is not None
    assert commented.experiment.revision == 2
    assert [e.field for e in c.add_comment(created.id, "", "").errors] == [
        "author",
        "text",
    ]


def test_repository_add_never_replaces() -> None:
    repository = InMemoryExperimentRepository(sample_experiments())
    with pytest.raises(RepositoryError, match="exists"):
        repository.add(sample_experiments()[0])


def test_repository_rejects_stale_update() -> None:
    repository = InMemoryExperimentRepository(sample_experiments())
    base = sample_experiments()[0]
    first = revise(base, replace(base.details, title="Edit A"), NOW)
    second = revise(base, replace(base.details, title="Edit B"), NOW)
    repository.update(first)
    with pytest.raises(RepositoryError, match="not newer"):
        repository.update(second)
    stored = repository.get(base.id)
    assert stored is not None
    assert stored.details.title == "Edit A"


def test_samples_are_listed_newest_first() -> None:
    dates = [e.details.date for e in controller(empty=False).list_experiments()]
    assert dates == sorted(dates, reverse=True)
    assert len(dates) == 7
