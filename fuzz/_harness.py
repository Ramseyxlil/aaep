# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Shared setup for the fuzz targets.

Two jobs. It puts this repository's packages on sys.path, because the targets
run from a container where nothing is pip installed in development mode. And it
turns a run of raw bytes into the kind of value the code under test actually
receives, which for every target here is a JSON document.

A fuzz target that feeds raw bytes to a function expecting a dictionary spends
its whole budget discovering that bytes are not dictionaries. atheris provides
FuzzedDataProvider for exactly this; the helpers below build a JSON document
from it so the fuzzer explores shapes rather than the parser's error path.
"""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

#: Deepest structure the generators will build. Past the limits the code under
#: test enforces, so the rejection path is exercised too.
MAX_GENERATED_DEPTH = 24

#: Most values one generated document may contain, counted across the whole
#: tree. Depth alone does not bound size: twenty-four levels with six children
#: each is more values than there are atoms worth generating, and a target that
#: spends its budget building one document is a target that tests nothing. The
#: real FuzzedDataProvider bounds this on its own by running out of bytes; this
#: is the belt to that braces, and it is what keeps the generator honest when
#: it is driven from a stub in the unit tests.
MAX_GENERATED_NODES = 400

#: Field names that carry a secret, so the redaction target has something to
#: look for. Kept in step with SECRET_FIELD_NAMES in emitter.py; the target
#: asserts on the values, not on this list.
SECRET_FIELD_NAMES = (
    "password", "passwd", "secret", "token", "api_key", "apikey",
    "access_token", "refresh_token", "authorization", "auth",
    "credential", "credentials", "private_key", "secret_key",
)

#: Event types a generated event can claim to be.
EVENT_TYPES = (
    "aaep:agent.session.started",
    "aaep:agent.awaiting.confirmation",
    "aaep:agent.awaiting.clarification",
    "aaep:agent.tool.invoked",
    "aaep:agent.session.errored",
    "aaep:agent.something.unknown",
    "agent.session.started",
    "",
)


def add_packages_to_path() -> None:
    """
    Put every package in this repository on sys.path.

    The container installs the packages, but a target run straight from a
    checkout should work too, and a target that fails to import is a target
    that reports nothing while looking like it passed.
    """
    root = pathlib.Path(__file__).resolve().parent.parent
    candidates = [
        root / "conformance",
        root / "tools" / "aaep-tools",
        root / "examples" / "producers" / "python-minimal",
        root / "examples" / "subscribers" / "cli-debug",
    ]
    for path in candidates:
        if path.is_dir() and str(path) not in sys.path:
            sys.path.insert(0, str(path))


class _Budget:
    """A countdown shared across one generated document."""

    __slots__ = ("remaining",)

    def __init__(self, remaining: int) -> None:
        self.remaining = remaining

    def spend(self) -> bool:
        """True while there is budget left, and spends one."""
        if self.remaining <= 0:
            return False
        self.remaining -= 1
        return True


def consume_json_value(fdp: Any, depth: int = 0, budget: Any = None) -> Any:
    """
    Build one JSON-compatible value from the fuzzer's bytes.

    Recursion is bounded by MAX_GENERATED_DEPTH, so a target cannot be made to
    blow the Python stack before the code under test gets a chance to reject
    the input. The code under test has its own depth limit, which is lower, so
    the rejection path is still reached.

    Total size is bounded separately by MAX_GENERATED_NODES. Depth alone does
    not bound it: each level can branch, so a bound on depth still permits a
    document nobody wants to generate or validate.
    """
    if budget is None:
        budget = _Budget(MAX_GENERATED_NODES)

    if depth >= MAX_GENERATED_DEPTH or not budget.spend():
        return fdp.ConsumeUnicodeNoSurrogates(16)

    choice = fdp.ConsumeIntInRange(0, 9)
    if choice == 0:
        return None
    if choice == 1:
        return fdp.ConsumeBool()
    if choice == 2:
        return fdp.ConsumeIntInRange(-(2 ** 62), 2 ** 62)
    if choice == 3:
        return fdp.ConsumeRegularFloat()
    if choice <= 6:
        return fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 64))
    if choice == 7:
        return [
            consume_json_value(fdp, depth + 1, budget)
            for _ in range(fdp.ConsumeIntInRange(0, 6))
        ]
    return {
        consume_key(fdp): consume_json_value(fdp, depth + 1, budget)
        for _ in range(fdp.ConsumeIntInRange(0, 6))
    }


def consume_key(fdp: Any) -> str:
    """
    A dictionary key, biased towards names the code under test cares about.

    A fuzzer generating keys from the full Unicode range almost never produces
    the string "password", and the redaction helper's whole job is what it does
    with that key. One in four keys is drawn from the list.
    """
    if fdp.ConsumeIntInRange(0, 3) == 0:
        index = fdp.ConsumeIntInRange(0, len(SECRET_FIELD_NAMES) - 1)
        return SECRET_FIELD_NAMES[index]
    return fdp.ConsumeUnicodeNoSurrogates(fdp.ConsumeIntInRange(0, 24))


def consume_event(fdp: Any) -> Any:
    """
    Build something that might be an AAEP event.

    Half the time it is a dictionary with real-looking envelope fields, so the
    fuzzer reaches the checks that run after the envelope passes. The other
    half it is whatever consume_json_value produces, so the early rejections
    are exercised too.
    """
    if fdp.ConsumeBool():
        return consume_json_value(fdp)

    event: dict[str, Any] = {}
    if fdp.ConsumeBool():
        event["@context"] = "https://aaep-protocol.org/context/v1"
    if fdp.ConsumeBool():
        index = fdp.ConsumeIntInRange(0, len(EVENT_TYPES) - 1)
        event["type"] = EVENT_TYPES[index]
    if fdp.ConsumeBool():
        event["event_id"] = "evt_" + fdp.ConsumeUnicodeNoSurrogates(16)
    if fdp.ConsumeBool():
        event["session_id"] = "sess_" + fdp.ConsumeUnicodeNoSurrogates(16)
    if fdp.ConsumeBool():
        event["timestamp"] = fdp.ConsumeUnicodeNoSurrogates(32)
    if fdp.ConsumeBool():
        event["sequence_number"] = fdp.ConsumeIntInRange(-10, 10 ** 6)
    if fdp.ConsumeBool():
        event["producer"] = {"agent_id": fdp.ConsumeUnicodeNoSurrogates(16)}
    if fdp.ConsumeBool():
        event["urgency"] = fdp.ConsumeUnicodeNoSurrogates(12)
    if fdp.ConsumeBool():
        event["reply_token"] = "rpl_" + fdp.ConsumeUnicodeNoSurrogates(32)
    if fdp.ConsumeBool():
        event["timeout_seconds"] = fdp.ConsumeIntInRange(-10, 10 ** 6)
    if fdp.ConsumeBool():
        event["default_decision"] = fdp.ConsumeUnicodeNoSurrogates(10)
    if fdp.ConsumeBool():
        event["action"] = fdp.ConsumeUnicodeNoSurrogates(64)
    if fdp.ConsumeBool():
        event["consequence"] = fdp.ConsumeUnicodeNoSurrogates(64)
    if fdp.ConsumeBool():
        event["question"] = fdp.ConsumeUnicodeNoSurrogates(64)
    if fdp.ConsumeBool():
        event["risk_level"] = fdp.ConsumeUnicodeNoSurrogates(12)
    if fdp.ConsumeBool():
        event["irreversible"] = consume_json_value(fdp, MAX_GENERATED_DEPTH - 2)
    if fdp.ConsumeBool():
        event["extensions"] = consume_json_value(fdp)
    return event


def roundtrips_as_json(value: Any) -> bool:
    """
    Whether a generated value survives json.dumps and json.loads.

    Some generated values do not: a float that is NaN, a dictionary with two
    keys that differ only by a surrogate. Those are worth feeding to the code
    under test, but an invariant stated in terms of the serialised form cannot
    be checked on them, so the targets skip that part rather than report a
    finding about the generator.
    """
    try:
        json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        return False
    return True
