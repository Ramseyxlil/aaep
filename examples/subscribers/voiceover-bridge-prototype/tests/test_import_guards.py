# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Importing the bridge must not end the process.

A library that calls sys.exit when it is imported ends whatever imported it,
and importing one module of a package runs every line of it. The other
subscribers in this repository each had that bug and each lost it; these
tests are here so this one never gains it.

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
            "import aaep_voiceover_bridge.bridge\n"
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
            "import aaep_voiceover_bridge.bridge as m\n"
            "sys.exit(m.main([]))\n",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 2, (result.returncode, result.stdout, result.stderr)
    assert "httpx is required by the AAEP VoiceOver bridge" in result.stderr
    assert "pip install httpx" in result.stderr


def test_the_held_error_is_chained_to_the_report():
    """The ImportError that was held is the cause of the one raised."""
    result = subprocess.run(
        [
            sys.executable, "-c",
            "import sys\n"
            "sys.modules['httpx'] = None\n"
            "import aaep_voiceover_bridge.bridge as m\n"
            "try:\n"
            "    m._require_httpx()\n"
            "except ImportError as exc:\n"
            "    assert exc.__cause__ is not None, 'no cause chained'\n"
            "    print('chained')\n"
            "else:\n"
            "    raise AssertionError('no ImportError raised')\n",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "chained" in result.stdout
