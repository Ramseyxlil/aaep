# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Every fuzz target imports and survives a run of inputs.

These are not fuzzing. They drive each target's test_one_input over a spread of
deterministic byte strings, which is enough to catch the failures that would
otherwise wait for the next scheduled fuzzing run: a typo in a target, an
import that moved, an assertion that fires on ordinary input, a generator that
recurses without bound.

The fuzzer's job is finding bugs in the code under test. This is about the
targets themselves being runnable at all, which is the thing a green fuzzing
job cannot tell you.
"""

from __future__ import annotations

import hashlib
import importlib

import pytest

from conftest import FakeFuzzedDataProvider  # noqa: F401  (installs the stub)

TARGETS = [
    "fuzz_envelope",
    "fuzz_inbound",
    "fuzz_safe_args_summary",
    "fuzz_conformance_checks",
]

#: Deterministic inputs, from a seed, so a failure names the case that caused
#: it and anybody can reproduce it. Spread over lengths and byte values rather
#: than random, because the point is coverage of the target's own branches.
def inputs():
    cases = [b"", b"\x00", b"\xff", b"\x00\xff" * 32, bytes(range(256))]
    for seed in range(48):
        digest = hashlib.sha256(f"aaep-fuzz-{seed}".encode()).digest()
        cases.append(digest * (1 + seed % 5))
    return cases


@pytest.mark.parametrize("target_name", TARGETS)
def test_the_target_imports(target_name):
    module = importlib.import_module(target_name)
    assert hasattr(module, "test_one_input"), (
        f"{target_name} has no test_one_input, so libFuzzer has nothing to call"
    )
    assert callable(module.test_one_input)


@pytest.mark.parametrize("target_name", TARGETS)
def test_the_target_survives_a_run_of_inputs(target_name):
    module = importlib.import_module(target_name)
    for index, data in enumerate(inputs()):
        try:
            module.test_one_input(data)
        except AssertionError:
            # An AssertionError from a target is the target reporting a finding
            # in the code under test. On these inputs that means a real bug, so
            # it is not caught here: let it fail the test and name the input.
            raise
        except Exception as exc:  # noqa: BLE001
            raise AssertionError(
                f"{target_name} raised {type(exc).__name__} on input {index} "
                f"({data[:16]!r}...): {exc}. A target that raises anything "
                "other than AssertionError is broken rather than reporting."
            ) from exc


def test_the_conformance_target_found_the_checks():
    module = importlib.import_module("fuzz_conformance_checks")
    # A target that discovers nothing reports nothing while looking green.
    assert len(module.CHECKS) >= 30, (
        f"only {len(module.CHECKS)} conformance checks were discovered"
    )


def test_the_redaction_target_plants_a_findable_canary():
    # If the canary were something the helper redacts for an unrelated reason,
    # or something that cannot appear in output at all, the target would pass
    # regardless of whether redaction works.
    module = importlib.import_module("fuzz_safe_args_summary")
    from aaep_minimal_producer.emitter import safe_args_summary

    # Under a harmless name and in a shape the value patterns do catch, so the
    # canary is a credential shape rather than arbitrary text.
    assert module.CANARY not in safe_args_summary({"result": module.CANARY})
    # And plain text under a harmless name does come through, so the assertion
    # in the target is about redaction and not about everything being hidden.
    assert "Ade Bello" in safe_args_summary({"recipient": "Ade Bello"})
