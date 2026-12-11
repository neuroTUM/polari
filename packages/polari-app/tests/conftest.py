import os

# GUI tests run without a display (CI, SSH). Must be set before Qt starts.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
