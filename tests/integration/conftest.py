"""Integration tests reuse the backend test fixtures."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "backend" / "tests"))
sys.path.insert(0, str(ROOT / "tests"))

from fixtures_common import *  # noqa: E402,F403
