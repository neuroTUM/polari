# polari-app

Experiment management GUI with a **simulated** live acquisition workflow (MVP).
All data shown by the application is demo data; all signals are synthetic. No EEG
device, Nextcloud/WebDAV server or file storage is used.

## Run

From the repository root:

    uv sync
    uv run polari-app            # or: uv run python -m polari_app.gui

Requires Python 3.14 and PySide6 Essentials >= 6.12.1. PySide6 6.12.0 crashed
intermittently when it drew waveforms with gaps for missing samples, so 6.12.1
is the minimum.

## Test

    uv run pytest -q             # all package tests (headless: QT_QPA_PLATFORM=offscreen
                                 # is set in tests/conftest.py)
    uv run ruff check packages && uv run ruff format --check packages
    uv run ty check packages && uv run pyrefly check

## Structure

| Module | Role | Qt |
|---|---|---|
| `experiment/` | Experiment model (schema v3), validation, serialization, lifecycle, `ExperimentRepository` protocol + in-memory implementation, demo samples | no |
| `acquisition/session.py` | `SampleSource` protocol, `LiveSession` (preview / pause / record / failed), `RecordingCollector`, `RecordingSampleStore` | no |
| `signals/` | Synthetic EEG-like source and illustrative electrode montages | no |
| `controller.py` | `ExperimentController`: the only API the GUI uses to load, save and attach recordings | no |
| `gui/` | PySide6 pages, widgets, waveform view (pyqtgraph), electrode map, themes | yes |

The domain, acquisition and controller layers do not import Qt, so they can be
used and tested without a GUI. The repository is synchronous and in memory; a
storage adapter (for example over the asynchronous `ObjectStore` of
`polari-storage`) is future work.

## Limitations

- Simulated, in-memory data only: everything is lost when the application exits.
- Recording samples are kept in memory (bounded store, oldest evicted first). The
  experiment stores only recording metadata. There is no final recording file format.
- The electrode geometry is illustrative and not the real cap layout.
- Interrupted recordings are marked by a provisional `-partial` file-name suffix.
- A single Qt timer drives acquisition and drawing. There is no worker thread
  or asyncio integration yet.
