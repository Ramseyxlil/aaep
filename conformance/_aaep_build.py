# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 Abdulrafiu Izuafa
"""
In-tree build backend for aaep-conformance.

The JSON Schemas live once, at the repository root, so the specification and
the tools cannot disagree about what a valid event looks like. A wheel has no
repository around it, though, so the schemas have to travel inside the package
or ``aaep-conformance`` has nothing to validate against once it is installed.

This backend copies ``<repo>/schemas`` into ``aaep_conformance/schemas`` before the
wheel or sdist is built. The copy is generated output: it is listed in
.gitignore and must not be committed, which is what
``scripts/check-no-generated-files`` enforces.

Building from an sdist works because the sdist already carries the copy, so
the sync step finds no repository to copy from and leaves what is there.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import build_meta as _setuptools

#: Package directory that receives the copy, relative to this file.
PACKAGE_DIR = Path(__file__).parent / "aaep_conformance"

#: Marker that identifies a real schemas directory rather than a stray one.
MARKER = "envelope.schema.json"

#: Set once the copy has been reported, so one build does not say it five times.
_ANNOUNCED = False


def find_repo_schemas(start: Path | None = None) -> Path | None:
    """Return the repository's schemas directory, or None when not in a repo."""
    start = (start or Path(__file__).parent).resolve()
    for directory in (start, *start.parents):
        candidate = directory / "schemas"
        if (candidate / MARKER).is_file():
            return candidate
    return None


def sync_schemas() -> Path | None:
    """
    Copy the repository schemas into the package.

    Returns the destination when a copy was made, and None when there was no
    repository to copy from, which is the case when building from an sdist.
    """
    source = find_repo_schemas()
    destination = PACKAGE_DIR / "schemas"

    if source is None:
        if (destination / MARKER).is_file():
            # Building from an sdist. The copy is already here.
            return None
        raise FileNotFoundError(
            "No AAEP schemas found. This backend expects either a repository "
            f"checkout with a schemas/ directory, or an sdist that already "
            f"contains {destination}."
        )

    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns("README*"))

    count = len(list(destination.rglob("*.json")))
    if count == 0:
        raise RuntimeError(f"Copied {source} to {destination} but found no schemas.")
    global _ANNOUNCED
    if not _ANNOUNCED:
        print(f"aaep-conformance: bundled {count} schemas from {source}")
        _ANNOUNCED = True
    return destination


# Every PEP 517 hook syncs first. The metadata hooks matter as much as the
# build hooks: setuptools reads MANIFEST.in while generating egg-info, so a
# hook that skipped the sync would report that it found no schemas to include.
def get_requires_for_build_wheel(config_settings=None):
    sync_schemas()
    return _setuptools.get_requires_for_build_wheel(config_settings)


def get_requires_for_build_sdist(config_settings=None):
    sync_schemas()
    return _setuptools.get_requires_for_build_sdist(config_settings)


def get_requires_for_build_editable(config_settings=None):
    sync_schemas()
    return _setuptools.get_requires_for_build_editable(config_settings)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    sync_schemas()
    return _setuptools.prepare_metadata_for_build_wheel(
        metadata_directory, config_settings
    )


def prepare_metadata_for_build_editable(metadata_directory, config_settings=None):
    sync_schemas()
    return _setuptools.prepare_metadata_for_build_editable(
        metadata_directory, config_settings
    )


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    sync_schemas()
    return _setuptools.build_wheel(wheel_directory, config_settings, metadata_directory)


def build_sdist(sdist_directory, config_settings=None):
    sync_schemas()
    return _setuptools.build_sdist(sdist_directory, config_settings)


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    sync_schemas()
    return _setuptools.build_editable(
        wheel_directory, config_settings, metadata_directory
    )
