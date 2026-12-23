# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Importing the bridge must not end the process.

This module used to call sys.exit(2) at import time when httpx was missing,
which ends whatever imported it. A library does not get to make that choice:
importing one module of a package runs every line of it, and the importer may
want nothing from the part that needs httpx.

What a person sees is unchanged. The command reports the missing dependency
and exits 2.

Setting sys.modules["httpx"] to None makes `import httpx` raise ImportError,
which is how these remove the dependency without uninstalling it.
"""

from __future__ import annotations

import subprocess
import sys


def test_importing_without_httpx_does_not_exit():
    result = subprocess.run(
        [
            sys.executable, "-c",
            "import sys\n"
            "sys.modules['httpx'] = None\n"
            "import aaep_narrator_bridge.bridge\n"
            "print('imported')\n",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "imported" in result.stdout


def test_the_command_reports_the_missing_dependency_and_exits_2():
    result = subprocess.run(
        [
            sys.executable, "-c",
            "import sys\n"
            "sys.modules['httpx'] = None\n"
            "import aaep_narrator_bridge.bridge as m\n"
            "sys.exit(m.main([]))\n",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 2, (result.returncode, result.stdout, result.stderr)
    assert "httpx is required by the AAEP Narrator bridge" in result.stderr
    assert "pip install httpx" in result.stderr
