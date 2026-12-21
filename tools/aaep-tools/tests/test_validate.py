# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for aaep-validate.

The bug these exist to catch: every entry in `_SCHEMA_MAP` pointed at a
filename that does not exist. The map said `session-started.json`; the file is
`core/agent.session.started.schema.json`. Because nothing exercised the CLI,
`aaep-validate` could not validate a single event and nobody noticed. The
published 1.0.0 package had the same defect.

`test_every_mapped_schema_file_exists` is the test that would have caught it,
and it is deliberately the first one here. The rest check that validation
actually produces the right verdict rather than merely running.

Run with:  pytest tests/
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from aaep_tools import validate as validate_mod
from aaep_tools.validate import (
    CORE_EVENT_TYPES,
    HANDSHAKE_MESSAGE_TYPES,
    _find_schema_dir,
    _SCHEMA_MAP,
    validate_event,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
FIXTURES = REPO_ROOT / "conformance" / "aaep_conformance" / "fixtures"
VALID = FIXTURES / "valid"
INVALID = FIXTURES / "invalid"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# === The regression this module exists for ===

class TestSchemaMap:

    def test_every_mapped_schema_file_exists(self):
        """
        Every path in _SCHEMA_MAP must resolve to a real file.

        This is the check that was missing. The map is now derived from the
        type name rather than hand-written, but deriving it is only correct as
        long as the repository layout matches, and that is what this asserts.
        """
        schema_dir = _find_schema_dir()
        missing = [
            f"{event_type} -> {filename}"
            for event_type, filename in sorted(_SCHEMA_MAP.items())
            if not (schema_dir / filename).is_file()
        ]
        assert not missing, (
            f"{len(missing)} mapped schema file(s) do not exist under "
            f"{schema_dir}:\n  " + "\n  ".join(missing)
        )

    def test_all_twelve_core_event_types_are_mapped(self):
        assert len(CORE_EVENT_TYPES) == 12
        for event_type in CORE_EVENT_TYPES:
            assert event_type in _SCHEMA_MAP

    def test_handshake_messages_are_mapped(self):
        for message_type in HANDSHAKE_MESSAGE_TYPES:
            assert message_type in _SCHEMA_MAP

    def test_every_core_schema_on_disk_is_mapped(self):
        """
        The map must not fall behind the schemas directory.

        A new core event type with a schema but no map entry would be reported
        as an unknown type, which is the same failure in the other direction.
        """
        schema_dir = _find_schema_dir()
        on_disk = {p.name for p in (schema_dir / "core").glob("*.schema.json")}
        mapped = {
            Path(filename).name
            for filename in _SCHEMA_MAP.values()
            if filename.startswith("core/")
        }
        assert on_disk == mapped, (
            f"only on disk: {sorted(on_disk - mapped)}; "
            f"only in the map: {sorted(mapped - on_disk)}"
        )

    def test_a_validator_can_be_built_for_every_mapped_type(self):
        """Loading each schema must succeed, not just finding the file."""
        for event_type in sorted(_SCHEMA_MAP):
            validator = validate_mod._get_validator(event_type)
            assert validator is not None, event_type

    def test_unknown_type_names_what_it_accepts(self):
        with pytest.raises(ValueError, match="Unknown AAEP type"):
            validate_mod._get_validator("aaep:agent.not.a.real.type")


# === Validation verdicts ===

class TestValidateEvent:

    @pytest.mark.parametrize(
        "fixture",
        sorted(p.name for p in VALID.glob("*.json")),
    )
    def test_bundled_valid_fixtures_pass(self, fixture):
        result = validate_event(_load(VALID / fixture), location=fixture)
        assert result.valid, f"{fixture} should be valid: {result.errors}"
        assert result.errors == []

    @pytest.mark.parametrize(
        "fixture",
        [
            "malformed-event-id.json",
            "missing-required-fields.json",
            "no-critical-urgency-on-errored.json",
            "wrong-default-decision.json",
        ],
    )
    def test_bundled_invalid_fixtures_fail(self, fixture):
        result = validate_event(_load(INVALID / fixture), location=fixture)
        assert not result.valid, f"{fixture} should be rejected"
        assert result.errors

    def test_single_event_validator_accepts_a_sequence_level_violation(self):
        """
        duplicate-completion-streaming.json is a well-formed single event.

        It is invalid only as part of a stream, where it is a second
        completion. A per-event schema validator cannot see that, and should
        not pretend to: the sequence rules are the conformance suite's job.
        """
        result = validate_event(
            _load(INVALID / "duplicate-completion-streaming.json")
        )
        assert result.valid

    def test_non_object_input_is_reported_not_raised(self):
        for value in ([], "a string", 42, None):
            result = validate_event(value)
            assert not result.valid
            assert "Expected JSON object" in result.errors[0]

    def test_missing_type_is_reported(self):
        result = validate_event({"event_id": "evt_abc"})
        assert not result.valid
        assert result.errors

    def test_envelope_violations_are_caught(self):
        """
        An event whose type schema is fine but whose envelope is not must
        still fail. This needs the envelope resolver to be wired up; without
        it the $ref is unresolvable and envelope fields go unchecked.
        """
        event = _load(VALID / "agent.session.started.json")
        event["event_id"] = "not-a-valid-id"
        result = validate_event(event)
        assert not result.valid
        assert result.errors


# === The console script itself ===

class TestCommandLine:
    """
    Drives the installed entry point, not the Python API.

    A working library behind a broken console script is still a broken tool,
    and the console script is what the README tells people to run.
    """

    @staticmethod
    def _run(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "aaep_tools.validate", *args],
            capture_output=True,
            text=True,
            input=stdin,
            timeout=120,
        )

    def test_version_exits_zero(self):
        result = self._run("--version")
        assert result.returncode == 0
        assert "aaep-validate" in result.stdout

    def test_help_exits_zero(self):
        result = self._run("--help")
        assert result.returncode == 0

    def test_valid_file_exits_zero(self):
        result = self._run("--quiet", str(VALID / "agent.session.started.json"))
        assert result.returncode == 0, result.stderr

    def test_invalid_file_exits_one(self):
        result = self._run("--quiet", str(INVALID / "malformed-event-id.json"))
        assert result.returncode == 1, result.stderr

    def test_missing_file_exits_two(self):
        result = self._run("--quiet", "no-such-file-here.json")
        assert result.returncode == 2

    def test_stdin_is_accepted(self):
        event = (VALID / "agent.session.started.json").read_text(encoding="utf-8")
        result = self._run("--quiet", stdin=event)
        assert result.returncode == 0, result.stderr

    def test_json_output_is_parseable(self):
        result = self._run("--json", str(VALID / "agent.session.started.json"))
        assert result.returncode == 0, result.stderr
        payloads = [
            json.loads(line)
            for line in result.stdout.splitlines()
            if line.strip().startswith("{")
        ]
        assert payloads
        assert payloads[0]["valid"] is True
        assert payloads[0]["event_type"] == "aaep:agent.session.started"

    def test_every_valid_fixture_passes_through_the_cli(self):
        """
        The end to end check. With the old schema map every one of these
        exited 2 with "No such file or directory".
        """
        for fixture in sorted(VALID.glob("*.json")):
            result = self._run("--quiet", str(fixture))
            assert result.returncode == 0, (
                f"{fixture.name} exited {result.returncode}: {result.stderr}"
            )
