"""Application logic between the GUI and the experiment model.

The controller knows nothing about Qt. The GUI hands it form input
(``RawExperiment``/``RawResults``) and gets back structured results that say
what to show: the validation report and, if saving worked, the experiment.
"""

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from polari_app.acquisition.session import (
    FinishedRecording,
    LiveSession,
    LiveSettings,
    RecordingSampleStore,
    StoredSamples,
)
from polari_app.experiment.lifecycle import (
    add_comment,
    add_recording,
    new_experiment,
    revise,
    set_results,
)
from polari_app.experiment.models import (
    Comment,
    Experiment,
    ExperimentDetails,
    FieldError,
    RawExperiment,
    RawResults,
)
from polari_app.experiment.repository import ExperimentRepository, RepositoryError
from polari_app.experiment.validation import FormReport, assess, validate_results
from polari_app.experiment.vocabulary import (
    KNOWN_LAYOUTS,
    find_layout,
    normalize_layout_name,
)
from polari_app.signals.montage import generic_montage, montage_for_layout
from polari_app.signals.synthetic import EegLikeSource

Clock = Callable[[], dt.datetime]


def local_now() -> dt.datetime:
    """The current time with the computer's time zone."""
    return dt.datetime.now().astimezone()


@dataclass(frozen=True, slots=True)
class SaveOutcome:
    """Result of creating or editing an experiment's configuration.

    ``experiment`` is None when nothing was saved, either because the form
    has errors (see ``report``) or because the storage refused (``failure``).
    ``unchanged`` is True when an edit changed nothing; then ``experiment``
    is the stored one and no new revision was written.
    """

    report: FormReport
    experiment: Experiment | None = None
    failure: str = ""
    unchanged: bool = False
    conflict: bool = False
    """The stored configuration changed after the form was opened; nothing
    was saved (local check only, see ``edit_details``)."""


@dataclass(frozen=True, slots=True)
class ResultsOutcome:
    """Result of saving results or adding a comment.

    ``unchanged`` is True when saved results equal the stored ones; then
    ``experiment`` is the stored one and no new revision was written.
    """

    errors: tuple[FieldError, ...] = ()
    experiment: Experiment | None = None
    failure: str = ""
    unchanged: bool = False


class ExperimentController:
    def __init__(
        self,
        repository: ExperimentRepository,
        clock: Clock = local_now,
        samples: RecordingSampleStore | None = None,
        live_settings: LiveSettings | None = None,
    ):
        self._repository = repository
        self._clock = clock
        self.samples = samples or RecordingSampleStore()
        """Raw samples of recordings made in this run, by ``Recording.id``."""
        self.live_settings = live_settings or LiveSettings()
        """How new live sessions are made (defaults for users; tests change it)."""
        self._session_layouts: list[str] = []

    def now(self) -> dt.datetime:
        return self._clock()

    def list_experiments(self) -> list[Experiment]:
        return self._repository.list_experiments()

    def get(self, experiment_id: UUID) -> Experiment | None:
        return self._repository.get(experiment_id)

    def known_pilots(self) -> list[str]:
        """Pilots used so far, for auto-completion in the form."""
        return sorted({e.details.pilot for e in self.list_experiments()})

    def known_layouts(self) -> list[str]:
        """Layout names to offer: the Notion ones, the stored ones, new ones.

        Names that differ only in case or spacing are listed once (the first
        spelling wins); stored values themselves are never renamed.
        """
        names: list[str] = []
        stored = (e.details.layout for e in self.list_experiments())
        for name in (*KNOWN_LAYOUTS, *stored, *self._session_layouts):
            if name.strip() and find_layout(name, names) is None:
                names.append(name)
        return names

    def remember_layout(self, name: str) -> str:
        """Offer a newly created layout name for the rest of this run.

        Returns the name to use: an existing spelling if one matches.
        """
        existing = find_layout(name, self.known_layouts())
        if existing is not None:
            return existing
        clean = normalize_layout_name(name)
        self._session_layouts.append(clean)
        return clean

    def check(self, raw: RawExperiment) -> FormReport:
        """Validate without saving (used for live feedback)."""
        return assess(raw, today=self._clock().date())

    def create(self, raw: RawExperiment) -> SaveOutcome:
        """Create a new experiment. Warnings do not block, errors do."""
        report = self.check(raw)
        if report.details is None:
            return SaveOutcome(report)
        experiment = new_experiment(report.details, self._clock())
        try:
            self._repository.add(experiment)
        except RepositoryError as exc:
            return SaveOutcome(report, failure=str(exc))
        return SaveOutcome(report, experiment)

    def edit_details(
        self,
        experiment_id: UUID,
        raw: RawExperiment,
        base: ExperimentDetails | None = None,
    ) -> SaveOutcome:
        """Save edited configuration.

        ``base`` is the configuration the form was opened with. If the stored
        configuration has changed since then (and differs from the input), the
        save is refused instead of silently replacing that change. This is a
        local MVP check against this process's repository, not a distributed
        guarantee; recordings, comments and results never count as a change of
        configuration.
        """
        report = self.check(raw)
        if report.details is None:
            return SaveOutcome(report)
        current = self._repository.get(experiment_id)
        if current is None:
            return SaveOutcome(report, failure="The experiment no longer exists.")
        if (
            base is not None
            and current.details != base
            and current.details != report.details
        ):
            return SaveOutcome(
                report,
                failure=(
                    "The configuration was changed after you opened this form. "
                    "Nothing was saved; your input is still here. Go back to see "
                    "the current values."
                ),
                conflict=True,
            )
        if report.details == current.details:
            # A new revision with identical content would only create noise
            # (and false conflicts once revisions are compared online).
            return SaveOutcome(report, current, unchanged=True)
        edited = revise(current, report.details, self._clock())
        try:
            self._repository.update(edited)
        except RepositoryError as exc:
            return SaveOutcome(report, failure=str(exc))
        return SaveOutcome(report, edited)

    def edit_results(self, experiment_id: UUID, raw: RawResults) -> ResultsOutcome:
        result = validate_results(raw)
        if isinstance(result, list):
            return ResultsOutcome(errors=tuple(result))
        current = self._repository.get(experiment_id)
        if current is not None and current.results == result:
            # Same rule as edit_details: no revision without a change.
            return ResultsOutcome(experiment=current, unchanged=True)
        return self._apply(
            experiment_id, lambda e: set_results(e, result, self._clock())
        )

    def open_live_session(self, experiment_id: UUID) -> LiveSession | None:
        """A new live session bound to one experiment (None if it is gone)."""
        experiment = self._repository.get(experiment_id)
        if experiment is None:
            return None
        settings = self.live_settings
        montage = (
            montage_for_layout(experiment.details.layout)
            if settings.channel_count is None
            else generic_montage(settings.channel_count)
        )
        if settings.source_factory is not None:
            source = settings.source_factory(montage, settings)
        else:
            source = EegLikeSource(
                tuple((e.label, e.x, e.y) for e in montage.electrodes),
                sample_rate_hz=settings.sample_rate_hz,
                packet_loss=settings.packet_loss,
                seed=settings.seed,
            )
        return LiveSession(
            experiment.id,
            montage,
            sample_rate_hz=settings.sample_rate_hz,
            source=source,
            max_recording_s=settings.max_recording_s,
        )

    def attach_recording(self, finished: FinishedRecording) -> ResultsOutcome:
        """Add a finished recording to the experiment it was made for.

        Exactly once: a recording whose id is already attached is not added
        again (``unchanged``). The samples go to ``samples``, not into the
        experiment JSON. The configuration and results stay as they are.
        """
        current = self._repository.get(finished.experiment_id)
        if current is None:
            return ResultsOutcome(failure="The experiment no longer exists.")
        recording = finished.recording
        if any(r.id == recording.id for r in current.recordings):
            return ResultsOutcome(experiment=current, unchanged=True)
        outcome = self._apply(
            current.id, lambda e: add_recording(e, recording, self._clock())
        )
        if outcome.experiment is not None:
            self.samples.put(
                recording.id,
                StoredSamples(
                    finished.labels, recording.sample_rate_hz, finished.samples
                ),
            )
        return outcome

    def add_comment(
        self, experiment_id: UUID, author: str, text: str
    ) -> ResultsOutcome:
        author, text = author.strip(), text.strip()
        errors = []
        if not author:
            errors.append(FieldError("author", "Author is required."))
        if not text:
            errors.append(FieldError("text", "Comment text is required."))
        if errors:
            return ResultsOutcome(errors=tuple(errors))
        comment = Comment(author, self._clock(), text)
        return self._apply(experiment_id, lambda e: add_comment(e, comment))

    def _apply(
        self, experiment_id: UUID, change: Callable[[Experiment], Experiment]
    ) -> ResultsOutcome:
        current = self._repository.get(experiment_id)
        if current is None:
            return ResultsOutcome(failure="The experiment no longer exists.")
        changed = change(current)
        try:
            self._repository.update(changed)
        except RepositoryError as exc:
            return ResultsOutcome(failure=str(exc))
        return ResultsOutcome(experiment=changed)
