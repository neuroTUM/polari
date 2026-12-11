"""Where experiments are kept while the app runs.

``ExperimentRepository`` is the small interface the GUI talks to. The only
implementation here is ``InMemoryExperimentRepository``; a WebDAV/Nextcloud
implementation can replace it later without touching the GUI.

The in-memory version stores each experiment as the same JSON text the
storage layer would upload, so the GUI always exercises the real file format.
"""

from typing import Protocol
from uuid import UUID

from polari_app.experiment.models import Experiment
from polari_app.experiment.serialization import (
    experiment_from_json,
    experiment_to_json,
)


class RepositoryError(Exception):
    """Saving or loading failed. The message is meant for the user."""


class ExperimentRepository(Protocol):
    """What the GUI needs from a storage backend."""

    def list_experiments(self) -> list[Experiment]:
        """All experiments, newest date first."""
        ...

    def get(self, experiment_id: UUID) -> Experiment | None:
        """One experiment, or None if there is none with that id."""
        ...

    def add(self, experiment: Experiment) -> None:
        """Store a new experiment. Never replaces an existing one."""
        ...

    def update(self, experiment: Experiment) -> None:
        """Store a newer revision of an existing experiment."""
        ...


class InMemoryExperimentRepository:
    """Keeps experiments as JSON text in a dict. Nothing touches the disk."""

    def __init__(self, experiments: list[Experiment] | None = None) -> None:
        self._files: dict[UUID, str] = {}
        for experiment in experiments or []:
            self.add(experiment)

    def list_experiments(self) -> list[Experiment]:
        experiments = [self._load(text) for text in self._files.values()]
        return sorted(
            experiments,
            key=lambda e: (e.details.date, e.created_at),
            reverse=True,
        )

    def get(self, experiment_id: UUID) -> Experiment | None:
        text = self._files.get(experiment_id)
        return None if text is None else self._load(text)

    def add(self, experiment: Experiment) -> None:
        if experiment.id in self._files:
            raise RepositoryError(f"An experiment with id {experiment.id} exists.")
        self._files[experiment.id] = experiment_to_json(experiment)

    def update(self, experiment: Experiment) -> None:
        stored = self.get(experiment.id)
        if stored is None:
            raise RepositoryError(f"No experiment with id {experiment.id}.")
        # Never silently replace newer data with older data.
        if experiment.revision <= stored.revision:
            raise RepositoryError(
                f"Revision {experiment.revision} is not newer than the stored "
                f"revision {stored.revision}. Reload the experiment and try again."
            )
        self._files[experiment.id] = experiment_to_json(experiment)

    @staticmethod
    def _load(text: str) -> Experiment:
        result = experiment_from_json(text)
        if isinstance(result, list):  # only possible if the format code is broken
            problems = "; ".join(str(e) for e in result)
            raise RepositoryError(f"Stored experiment is invalid: {problems}")
        return result
