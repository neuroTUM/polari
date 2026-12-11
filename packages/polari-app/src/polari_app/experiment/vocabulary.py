"""Values seen in the Notion "Experiment" database, offered as suggestions.

Nothing here is a closed list: the form accepts other layouts, cues and tasks
too. ``KNOWN_LAYOUTS`` is the only list a rule reads (an unknown layout gets a
warning, see ``validation``). Cue -> task pairs are defined per experiment;
the templates below are starting points the user can change, not a mapping
the code relies on.
"""

KNOWN_LAYOUTS = ("bci_layout", "Mentalab32Ch")
"""Layout names used in Notion."""

KNOWN_CUES = ("circle", "arrow left", "arrow right", "arrow up", "arrow down")
"""Cue names used in Notion (a multi-select there)."""

KNOWN_TASKS = (
    "REST",
    "LEFT HAND MI",
    "RIGHT HAND MI",
    "LEGS MI",
    "LEFT LEG MI",
    "RIGHT LEG MI",
    "ARMS MI",
    "LEFT SIDE MI",
    "RIGHT SIDE MI",
)
"""Task names used in Notion (free text there)."""

PARADIGM_TEMPLATES: dict[str, tuple[tuple[str, str], ...]] = {
    "Hands + legs (4 cues)": (
        ("circle", "REST"),
        ("arrow left", "LEFT HAND MI"),
        ("arrow right", "RIGHT HAND MI"),
        ("arrow down", "LEGS MI"),
    ),
    "Hands (3 cues)": (
        ("circle", "REST"),
        ("arrow left", "LEFT HAND MI"),
        ("arrow right", "RIGHT HAND MI"),
    ),
    "Legs (3 cues)": (
        ("circle", "REST"),
        ("arrow left", "LEFT LEG MI"),
        ("arrow right", "RIGHT LEG MI"),
    ),
    "Arms + legs (3 cues)": (
        ("circle", "REST"),
        ("arrow up", "ARMS MI"),
        ("arrow down", "LEGS MI"),
    ),
}
"""Cue/task combinations that occur in Notion, as (cue, task) rows."""


def normalize_layout_name(text: str) -> str:
    """Trim and collapse inner whitespace: "  my  layout " -> "my layout"."""
    return " ".join(text.split())


def find_layout(text: str, known: list[str] | tuple[str, ...]) -> str | None:
    """The known name that ``text`` means, ignoring case and extra spaces.

    Used so that "mentalab32ch" or " bci_layout " selects the existing name
    instead of creating a near-duplicate. Stored values are never renamed;
    this only decides what a new choice refers to.
    """
    wanted = normalize_layout_name(text).casefold()
    if not wanted:
        return None
    for name in known:
        if normalize_layout_name(name).casefold() == wanted:
            return name
    return None


def search_layouts(query: str, known: list[str] | tuple[str, ...]) -> list[str]:
    """Known names containing ``query`` (case-insensitive), prefix matches first."""
    needle = normalize_layout_name(query).casefold()
    hits = [name for name in known if needle in name.casefold()]
    return sorted(hits, key=lambda name: not name.casefold().startswith(needle))
