#!/usr/bin/env python3
# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Fuzz every check in the conformance suite.

A conformance check reads events a producer emitted and returns a TestResult
saying whether the producer conformed. It runs against an implementation
nobody in this project wrote, so every input it sees is somebody else's output.

A check that raises does not report a failure, it ends the run. The practical
consequence is that a producer can pass its conformance run by crashing the
runner instead of by conforming, and that an implementer debugging a real
non-conformance gets a traceback from the suite instead of the finding they
came for.

The target discovers the checks rather than listing them, so a check added
later is fuzzed without anybody remembering to add it here, and groups them by
the shape of their signature, which is how the suite itself calls them.
"""

import importlib
import inspect
import pkgutil
import sys

import atheris

from _harness import add_packages_to_path, consume_event, consume_json_value

add_packages_to_path()

with atheris.instrument_imports():
    import aaep_conformance.checks as checks_package
    from aaep_conformance.checks.envelope import TestResult


def discover_checks():
    """Every check_* function defined in the checks package, with its parameters."""
    found = []
    for module_info in pkgutil.iter_modules(checks_package.__path__):
        module = importlib.import_module(
            f"aaep_conformance.checks.{module_info.name}"
        )
        for name, function in inspect.getmembers(module, inspect.isfunction):
            if not name.startswith("check_"):
                continue
            if function.__module__ != module.__name__:
                continue
            parameters = [
                p for p in inspect.signature(function).parameters
                if p != "test_id"
            ]
            found.append((f"{module_info.name}.{name}", function, parameters))
    return sorted(found)


CHECKS = discover_checks()
if not CHECKS:
    raise SystemExit(
        "No conformance checks were discovered. The target would report "
        "nothing while looking like it passed, so it refuses to start."
    )


def as_mapping(value):
    """
    An event, as a mapping.

    Every check declares its event parameter as dict[str, Any], and the runner
    only ever passes one: events reach it through SSE parsing, which yields an
    object or nothing. So the target respects that contract rather than
    fuzzing around it. A check handed None raises AttributeError, which the
    runner catches and reports as a failing test, so it does not end a run,
    but it is not what the check is for either.

    The keys are forced to strings for the same reason: JSON object keys are
    strings, so a check cannot receive anything else from the wire.
    """
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    return {"value": value}


def argument_for(parameter: str, fdp):
    """Build a value for one parameter, from what its name says it holds."""
    if parameter in ("events", "events_emitted", "reply_messages",
                     "irreversible_events"):
        return [
            as_mapping(consume_event(fdp))
            for _ in range(fdp.ConsumeIntInRange(0, 5))
        ]
    if parameter in ("event", "message", "request", "accepted"):
        return as_mapping(consume_event(fdp))
    if parameter == "session_id":
        return "sess_" + fdp.ConsumeUnicodeNoSurrogates(16)
    if parameter in ("timeout_seconds", "max_events_per_second",
                     "window_seconds"):
        return fdp.ConsumeIntInRange(-10, 10 ** 6)
    if parameter in ("request_sent_at", "response_received_at"):
        return fdp.ConsumeRegularFloat()
    if parameter == "honored_filters":
        return as_mapping(consume_json_value(fdp))
    return consume_json_value(fdp)


def test_one_input(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)

    index = fdp.ConsumeIntInRange(0, len(CHECKS) - 1)
    name, function, parameters = CHECKS[index]

    kwargs = {p: argument_for(p, fdp) for p in parameters}

    result = function(**kwargs)

    if not isinstance(result, TestResult):
        raise AssertionError(
            f"{name} returned {type(result).__name__}, not a TestResult. A "
            "check that does not report a result cannot be reported on."
        )
    if not isinstance(result.passed, bool):
        raise AssertionError(
            f"{name} returned a result whose `passed` is "
            f"{type(result.passed).__name__}, so whether the producer "
            "conformed is not a yes or a no."
        )
    if not result.passed and not result.message:
        raise AssertionError(
            f"{name} failed without a message. An implementer reading the "
            "report is told something is wrong and not what."
        )


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
