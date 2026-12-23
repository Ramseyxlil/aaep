# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Importing a tool module must not end the process.

Each of these three modules used to call sys.exit(2) at import time when its
dependency was missing. That ends whatever imported the module, which is not
a decision a library gets to make: importing one module of a package runs
every line of it, and the importer may want nothing from the part that needs
the dependency. The same bug in the CLI debug subscriber took down a build
that imported a dependency-free module from the same package.

The behaviour a person sees is unchanged. A missing dependency is reported by
the command, with the same message and the same exit code 2.

Setting sys.modules[name] to None makes `import name` raise ImportError,
which is how each case below removes a dependency without uninstalling it.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

CASES = [
    ("aaep_tools.capture", "httpx", "httpx is required"),
    ("aaep_tools.replay", "aiohttp", "aiohttp is required"),
    ("aaep_tools.validate", "jsonschema", "jsonschema is required"),
]


@pytest.mark.parametrize("module, dependency, message", CASES)
def test_importing_without_the_dependency_does_not_exit(module, dependency, message):
    result = subprocess.run(
        [
            sys.executable, "-c",
            "import sys\n"
            f"sys.modules[{dependency!r}] = None\n"
            f"import {module}\n"
            "print('imported')\n",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "imported" in result.stdout


@pytest.mark.parametrize("module, dependency, message", CASES)
def test_the_command_reports_the_missing_dependency_and_exits_2(
    module, dependency, message,
):
    result = subprocess.run(
        [
            sys.executable, "-c",
            "import sys\n"
            f"sys.modules[{dependency!r}] = None\n"
            f"import {module} as m\n"
            "sys.exit(m.main([]))\n",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 2, (result.returncode, result.stdout, result.stderr)
    assert message in result.stderr
    assert "pip install" in result.stderr


@pytest.mark.parametrize("module, dependency, message", CASES)
def test_the_held_error_names_the_original_cause(module, dependency, message):
    """The ImportError that was held is the one chained to the report."""
    result = subprocess.run(
        [
            sys.executable, "-c",
            "import sys\n"
            f"sys.modules[{dependency!r}] = None\n"
            f"import {module} as m\n"
            "require = next(\n"
            "    getattr(m, n) for n in dir(m) if n.startswith('_require_')\n"
            ")\n"
            "try:\n"
            "    require()\n"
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
