#!/usr/bin/env python3
# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Fuzz the tool-argument redaction helper.

safe_args_summary writes the text that goes into args_summary on every tool
event and into the action text of agent.awaiting.confirmation. Both reach every
connected subscriber and are routinely written to disk by aaep-capture, so
Chapter 10 states as a MUST that no secret reaches either.

That invariant has been broken once. GHSA-f4g7-qcfc-2gj6: the helper checked
only the outermost argument names, so a secret one level down, in a dictionary
or a list, was written out in full. The top-level check worked, which is what
kept it out of sight; the control was in place and was being bypassed rather
than missing.

So this target does not look for crashes. It plants a value under a field name
the helper is documented to treat as a secret, at a depth the helper is
documented to reach, and asserts the value is not in the output. The fuzzer's
job is to find the shape of argument where the walk misses it.
"""

import sys

import atheris

from _harness import (
    add_packages_to_path,
    consume_json_value,
    consume_key,
)

add_packages_to_path()

with atheris.instrument_imports():
    from aaep_minimal_producer.emitter import (
        MAX_ARGS_DEPTH,
        SECRET_FIELD_SUBSTRINGS,
        safe_args_summary,
    )

#: Planted as the secret. Long and distinctive, so finding it in the output is
#: unambiguous and so it cannot appear there by coincidence.
#:
#: Assembled rather than written out. The whole point of the canary is that it
#: has the shape of a credential, which means a literal here is a literal a
#: secret scanner reports on every run, and allowlisting it would mean this
#: file is not scanned if somebody ever pastes a real key into it.
CANARY = "-".join(("sk", "canary", "9f3e7a1b4c8d2e6f0a5b9c3d7e1f4a8b2c6d0e5f"))


def plant(fdp, value, depth):
    """
    Wrap `value` in `depth` levels of container, alternating dict and list.

    The containers are the ones the helper documents walking: dictionaries,
    lists, tuples and sets. A set cannot hold a dict, so the chain only uses
    sets at the innermost level, where the planted value is a string.
    """
    current = value
    for level in range(depth):
        kind = fdp.ConsumeIntInRange(0, 3)
        if kind == 0:
            current = {consume_key(fdp): current}
        elif kind == 1:
            current = [current]
        elif kind == 2:
            current = (current,)
        elif isinstance(current, str) and level == 0:
            current = {current}
        else:
            current = [current]
    return current


def test_one_input(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)

    # A plausible argument structure, with noise around the planted value so
    # the fuzzer explores where in a document the walk can lose its place.
    noise = consume_json_value(fdp)

    # Only depths the helper is documented to reach. Past MAX_ARGS_DEPTH it
    # renders [truncated] instead of the value, which is correct behaviour and
    # not a finding.
    depth = fdp.ConsumeIntInRange(0, MAX_ARGS_DEPTH - 1)
    index = fdp.ConsumeIntInRange(0, len(SECRET_FIELD_SUBSTRINGS) - 1)
    secret_name = SECRET_FIELD_SUBSTRINGS[index]

    planted = plant(fdp, CANARY, depth)
    args = {
        "harmless": noise,
        secret_name: planted,
    }

    summary = safe_args_summary(args)

    if not isinstance(summary, str):
        raise AssertionError(
            f"safe_args_summary returned {type(summary).__name__}, not a string"
        )

    if CANARY in summary:
        raise AssertionError(
            f"a secret planted under {secret_name!r} at depth {depth} reached "
            "the summary. That text goes into args_summary on every tool "
            "event and into the action text of a confirmation, both of which "
            "reach every subscriber and are captured to disk. This is the "
            "shape of GHSA-f4g7-qcfc-2gj6."
        )

    # The same value, planted with no secret-looking field name, has to be
    # caught by the value patterns instead: an sk- key is a credential whatever
    # it is called. Checking both paths in one run is what stops a fix to one
    # from hiding a regression in the other.
    unnamed = {"result": plant(fdp, CANARY, depth)}
    unnamed_summary = safe_args_summary(unnamed)
    if CANARY in unnamed_summary:
        raise AssertionError(
            f"a credential-shaped value at depth {depth} reached the summary "
            "under a field name that does not look like a secret. The field "
            "name check cannot see this one; the value patterns are what have "
            "to catch it."
        )


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
