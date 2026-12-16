"""Entry point for `python -m voice_typist`."""

from __future__ import annotations

import sys
from .app import run_app

if __name__ == "__main__":
    sys.exit(run_app())
