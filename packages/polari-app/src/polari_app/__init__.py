def main() -> None:
    """Entry point of ``polari-app``: start the experiment GUI.

    Qt is imported here, not at module level, so the experiment model can be
    used without PySide6 being loaded.
    """
    from polari_app.gui.app import main as gui_main

    raise SystemExit(gui_main())
