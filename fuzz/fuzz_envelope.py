#!/usr/bin/env python3
# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Fuzz the envelope and event validators.

validate_envelope_only and validate_event are what the conformance suite runs
against every event a producer emits, and what aaep-validate runs against a
capture file. Both read a document somebody else produced. Neither may raise:
a validator that crashes on malformed input reports nothing about the producer
that sent it, and a producer can then fail its own conformance run by crashing
the runner rather than by being non-conforming.

The target also checks one invariant. The envelope-only errors have to be a
subset of the full errors, because checking the event type as well can only add
findings, never remove one. A build where it removes one is reporting an event
as more valid than it is, which is the kind of wrong answer a crash-only fuzz
target never finds.
"""

import sys

import atheris

from _harness import add_packages_to_path, consume_event

add_packages_to_path()

with atheris.instrument_imports():
    from aaep_conformance.checks.envelope import (
        validate_envelope_only,
        validate_event,
    )


def test_one_input(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    event = consume_event(fdp)

    # Both validators take a dict in their signature. Anything else is the
    # caller's mistake, and both are documented to report it rather than raise,
    # so the target passes non-dicts in deliberately.
    full = validate_event(event)
    envelope_only = validate_envelope_only(event)

    if not isinstance(full, list) or not isinstance(envelope_only, list):
        raise AssertionError(
            f"a validator returned {type(full).__name__} / "
            f"{type(envelope_only).__name__}, not a list of errors"
        )

    for error in full + envelope_only:
        if not isinstance(error, str):
            raise AssertionError(
                f"an error entry is {type(error).__name__}, not a string"
            )

    # Checking the type as well can only add findings.
    if len(envelope_only) > len(full):
        raise AssertionError(
            "the envelope-only check reported more errors than the full "
            f"check: {len(envelope_only)} > {len(full)}. Checking the event "
            "type as well cannot remove a finding."
        )


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
