# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
aaep-validate: validate AAEP events against the JSON Schemas.

Usage:
    aaep-validate < event.json              # validate single event from stdin
    aaep-validate event.json                # validate one or more files
    aaep-validate --file stream.jsonl       # validate a JSONL event stream
    aaep-validate --quiet stream.jsonl      # exit code only, no output
    aaep-validate --json stream.jsonl       # JSON-formatted error report

Exit codes:
    0 - all events valid
    1 - at least one event invalid
    2 - usage error or I/O failure
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterator, TextIO

# Imported here so the annotations below resolve and so the common case costs
# nothing, but a failure is held rather than acted on. This used to call
# sys.exit(2), which ends whatever imported the module: a library may not do
# that, and importing one module of a package runs it.
#
# ValidationError is imported with the rest so that a jsonschema whose
# exceptions module will not load fails here, with the message below, rather
# than part way through the first validation. It annotates the error list in
# validate_event, so it is named rather than merely imported.
try:
    from jsonschema import Draft202012Validator, RefResolver
    from jsonschema.exceptions import ValidationError
except ImportError as exc:  # pragma: no cover - exercised by the absence
    Draft202012Validator = RefResolver = ValidationError = None  # type: ignore[assignment,misc]
    _JSONSCHEMA_IMPORT_ERROR: ImportError | None = exc
else:
    _JSONSCHEMA_IMPORT_ERROR = None


def _require_jsonschema() -> None:
    """Raise with an actionable message if jsonschema is not installed."""
    if Draft202012Validator is None:
        raise ImportError(
            "jsonschema is required by aaep-validate. "
            "Install it with: pip install jsonschema"
        ) from _JSONSCHEMA_IMPORT_ERROR


# === Schema loading ===

# AAEP event type -> schema path, relative to the schemas directory.
#
# These are derived from the event type rather than written out, because
# hand-written filenames drift from the files on disk and nothing notices. The
# naming rule is fixed by the repository layout: a core event type
# "aaep:agent.session.started" is defined by
# "schemas/core/agent.session.started.schema.json".
#
# tests/test_validate.py asserts that every path in this map resolves to a
# real file, which is the check that was missing.
CORE_EVENT_TYPES = (
    "aaep:agent.session.started",
    "aaep:agent.session.completed",
    "aaep:agent.session.errored",
    "aaep:agent.session.cancelled",
    "aaep:agent.state.changed",
    "aaep:agent.progress.updated",
    "aaep:agent.tool.invoked",
    "aaep:agent.tool.completed",
    "aaep:agent.output.streaming",
    "aaep:agent.awaiting.confirmation",
    "aaep:agent.awaiting.clarification",
    "aaep:agent.handoff.requested",
)

# Handshake and reply messages are not events and carry no "aaep:" prefix,
# but they are AAEP documents with schemas, and a validator that rejects them
# as "unknown event type" is not much use for debugging a handshake.
HANDSHAKE_MESSAGE_TYPES = (
    "subscription.request",
    "subscription.accepted",
    "subscription.rejected",
    "confirmation.reply",
    "clarification.reply",
)

_SCHEMA_MAP = {
    **{
        event_type: f"core/{event_type.removeprefix('aaep:')}.schema.json"
        for event_type in CORE_EVENT_TYPES
    },
    **{
        message_type: f"handshake/{message_type}.schema.json"
        for message_type in HANDSHAKE_MESSAGE_TYPES
    },
}

_VALIDATORS_CACHE: dict[str, Draft202012Validator] = {}


def _find_schema_dir() -> Path:
    """Locate the bundled schemas directory."""
    # 1) Bundled inside the installed package
    here = Path(__file__).parent
    bundled = here / "schemas"
    if bundled.is_dir():
        return bundled

    # 2) Development mode: look at the repo schemas/ directory
    repo_schemas = here.parent.parent.parent / "schemas"
    if repo_schemas.is_dir():
        return repo_schemas

    raise FileNotFoundError(
        f"Could not find AAEP schemas. Looked at {bundled} and {repo_schemas}."
    )


def _get_validator(event_type: str) -> Draft202012Validator:
    """Return a cached validator for the given event type."""
    _require_jsonschema()
    if event_type in _VALIDATORS_CACHE:
        return _VALIDATORS_CACHE[event_type]

    schema_filename = _SCHEMA_MAP.get(event_type)
    if schema_filename is None:
        known = ", ".join(sorted(_SCHEMA_MAP))
        raise ValueError(
            f"Unknown AAEP type: {event_type!r}. Known types: {known}"
        )

    schema_dir = _find_schema_dir()
    schema_path = schema_dir / schema_filename
    if not schema_path.is_file():
        raise FileNotFoundError(
            f"Schema for {event_type!r} not found at {schema_path}. "
            f"Looked under {schema_dir}."
        )
    with open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)

    # Event schemas reference the envelope by $ref, so the resolver has to be
    # able to find it. Validating with a bare validator reports every
    # envelope-level field as unresolvable instead of checking it.
    envelope_path = schema_dir / "envelope.schema.json"
    if envelope_path.is_file():
        envelope = json.loads(envelope_path.read_text(encoding="utf-8"))
        store = {
            envelope["$id"]: envelope,
            schema.get("$id", "https://aaep-protocol.org/schemas/v1/unknown"): schema,
        }
        resolver = RefResolver.from_schema(schema, store=store)
        validator = Draft202012Validator(schema, resolver=resolver)
    else:
        validator = Draft202012Validator(schema)

    _VALIDATORS_CACHE[event_type] = validator
    return validator


# === Validation API ===

class ValidationResult:
    """Outcome of validating a single event."""

    __slots__ = ("valid", "event_type", "errors", "location")

    def __init__(
        self,
        *,
        valid: bool,
        event_type: str | None,
        errors: list[str],
        location: str,
    ):
        self.valid = valid
        self.event_type = event_type
        self.errors = errors
        self.location = location

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "event_type": self.event_type,
            "errors": self.errors,
            "location": self.location,
        }


def validate_event(event: Any, *, location: str = "<input>") -> ValidationResult:
    """Validate a single event dict against the appropriate schema."""
    if not isinstance(event, dict):
        return ValidationResult(
            valid=False,
            event_type=None,
            errors=[f"Expected JSON object, got {type(event).__name__}"],
            location=location,
        )

    event_type = event.get("type")
    if not isinstance(event_type, str):
        return ValidationResult(
            valid=False,
            event_type=None,
            errors=["Missing or invalid 'type' field"],
            location=location,
        )

    if event_type not in _SCHEMA_MAP:
        return ValidationResult(
            valid=False,
            event_type=event_type,
            errors=[f"Unknown AAEP event type: {event_type!r}"],
            location=location,
        )

    validator = _get_validator(event_type)
    errors: list[ValidationError] = list(validator.iter_errors(event))

    if not errors:
        return ValidationResult(
            valid=True,
            event_type=event_type,
            errors=[],
            location=location,
        )

    formatted: list[str] = []
    for err in errors:
        pointer = "/".join(str(p) for p in err.absolute_path) or "<root>"
        formatted.append(f"{pointer}: {err.message}")

    return ValidationResult(
        valid=False,
        event_type=event_type,
        errors=formatted,
        location=location,
    )


def validate_stream(
    source: TextIO,
    *,
    source_name: str = "<stdin>",
) -> Iterator[ValidationResult]:
    """Validate a JSONL stream (one event per line) yielding results."""
    line_no = 0
    for raw_line in source:
        line_no += 1
        stripped = raw_line.strip()
        if not stripped:
            continue
        location = f"{source_name}:line {line_no}"
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError as e:
            yield ValidationResult(
                valid=False,
                event_type=None,
                errors=[f"Invalid JSON: {e.msg} (column {e.colno})"],
                location=location,
            )
            continue
        yield validate_event(event, location=location)


# === Output formatters ===

def _format_result_human(result: ValidationResult) -> str:
    if result.valid:
        return f"OK  {result.location}  {result.event_type}"
    lines = [f"FAIL {result.location}  {result.event_type or '<no type>'}"]
    for err in result.errors:
        lines.append(f"     {err}")
    return "\n".join(lines)


# === CLI ===

def main(argv: list[str] | None = None) -> int:
    # Read from the package rather than written out here: a
    # hand-written version string drifts from the package it is in
    # at every release, which is what these two names exist for.
    from aaep_tools import __aaep_spec_version__, __version__

    # Reported here rather than at import, with the same message and the same
    # exit code a person saw before. A library that calls sys.exit when it is
    # imported ends whatever imported it, which is not a decision a library
    # gets to make; a command-line tool reporting a missing dependency and
    # exiting 2 is.
    try:
        _require_jsonschema()
    except ImportError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    parser = argparse.ArgumentParser(
        prog="aaep-validate",
        description="Validate AAEP events against the JSON Schemas",
        epilog=(
            "Examples:\n"
            "  aaep-validate < event.json           # validate stdin\n"
            "  aaep-validate event.json             # validate one file\n"
            "  aaep-validate --file stream.jsonl    # validate a JSONL stream\n"
            "  aaep-validate --quiet *.jsonl        # exit code only\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="JSON or JSONL files to validate (uses stdin if none given)",
    )
    parser.add_argument(
        "--file", "-f",
        action="append",
        default=[],
        dest="extra_files",
        help="Additional JSONL files to validate (repeatable)",
    )
    parser.add_argument(
        "--quiet", "-q",
        action="store_true",
        help="No output, only exit code (0 = all valid, 1 = any invalid)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON-formatted validation reports (one per result)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=(
            f"aaep-validate {__version__} "
            f"(AAEP spec {__aaep_spec_version__})"
        ),
    )

    args = parser.parse_args(argv)

    all_paths = list(args.paths) + list(args.extra_files)

    total = 0
    failed = 0

    try:
        if not all_paths:
            # Read from stdin
            content = sys.stdin.read()
            results = _validate_input(content, source_name="<stdin>")
            for result in results:
                total += 1
                if not result.valid:
                    failed += 1
                _emit_result(result, args)
        else:
            for path_str in all_paths:
                path = Path(path_str)
                if not path.is_file():
                    print(f"aaep-validate: {path_str}: file not found", file=sys.stderr)
                    return 2
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
                results = _validate_input(content, source_name=str(path))
                for result in results:
                    total += 1
                    if not result.valid:
                        failed += 1
                    _emit_result(result, args)
    except OSError as e:
        print(f"aaep-validate: {e}", file=sys.stderr)
        return 2

    if not args.quiet:
        if failed:
            print(f"\n{failed} of {total} event(s) failed validation.", file=sys.stderr)
        else:
            print(f"\nAll {total} event(s) valid.", file=sys.stderr)

    return 0 if failed == 0 else 1


def _validate_input(content: str, source_name: str) -> list[ValidationResult]:
    """Decide whether the input is a single event (JSON) or a stream (JSONL)."""
    stripped = content.strip()
    if not stripped:
        return []

    # Heuristic: if it parses as a single JSON object, treat as one event.
    # Otherwise treat as JSONL.
    try:
        event = json.loads(stripped)
        if isinstance(event, dict):
            return [validate_event(event, location=source_name)]
        if isinstance(event, list):
            # JSON array of events
            return [
                validate_event(e, location=f"{source_name}[{i}]")
                for i, e in enumerate(event)
            ]
    except json.JSONDecodeError:
        # Not a single JSON document. The caller falls through to reading
        # it as JSON Lines, which is the other shape this accepts, and
        # reports there if that fails too.
        pass

    # Treat as JSONL
    import io
    return list(validate_stream(io.StringIO(content), source_name=source_name))


def _emit_result(result: ValidationResult, args: argparse.Namespace) -> None:
    if args.quiet:
        return
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False))
    else:
        print(_format_result_human(result))


if __name__ == "__main__":
    sys.exit(main())
