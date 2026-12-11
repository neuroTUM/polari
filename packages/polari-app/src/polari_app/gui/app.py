"""Start the Polari experiment GUI.

uv run polari-app            # with synthetic sample experiments
uv run polari-app --empty    # start with no experiments (empty state)
"""

import argparse
import sys

from PySide6.QtWidgets import QApplication

from polari_app.controller import ExperimentController
from polari_app.experiment.repository import InMemoryExperimentRepository
from polari_app.experiment.samples import sample_experiments
from polari_app.gui.main_window import MainWindow
from polari_app.gui.style import apply_style


def build_window(empty: bool = False) -> MainWindow:
    """The main window on an in-memory store (no Nextcloud account needed)."""
    repository = InMemoryExperimentRepository([] if empty else sample_experiments())
    return MainWindow(ExperimentController(repository))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="polari-app")
    parser.add_argument(
        "--empty", action="store_true", help="start without sample experiments"
    )
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    assert isinstance(app, QApplication)
    app.setApplicationName("Polari")
    apply_style(app)
    window = build_window(empty=args.empty)
    window.show()
    return app.exec()
