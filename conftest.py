"""Shared pytest path setup.

Keeps ``import common``/``import database``/``import simulator`` working no matter
which directory pytest is invoked from, so service suites can be run individually.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

for candidate in (ROOT, ROOT / "services"):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))
