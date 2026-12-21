# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Make this directory importable for the test suite.

The add-on ships as a .nvda-addon archive rather than a wheel, so there is
no installed package to import. Putting the directory on sys.path lets the
tests import aaep_nvda_subscriber the same way NVDA's globalPlugins loader
will once the archive is installed.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
