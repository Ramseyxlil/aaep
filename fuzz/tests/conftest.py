# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Make the fuzz targets importable, and importable without atheris.

Atheris publishes Linux wheels only. The targets run under ClusterFuzzLite on
Linux, which is fine, but a target with a typo in it would then be discovered by
the first scheduled fuzzing run rather than by the pull request that introduced
it, and a target that fails to import reports nothing while the job looks green.

So a stub stands in for atheris here, with a FuzzedDataProvider that answers
from a deterministic byte stream. That is enough to drive every target's
test_one_input and prove it runs, which is what these tests are for. Finding
bugs is the fuzzer's job and needs the real thing.
"""

from __future__ import annotations

import math
import pathlib
import struct
import sys
import types

FUZZ_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(FUZZ_DIR) not in sys.path:
    sys.path.insert(0, str(FUZZ_DIR))


class FakeFuzzedDataProvider:
    """
    Answers the part of atheris's FuzzedDataProvider the targets use.

    Deterministic: the same bytes give the same answers, so a failure in these
    tests is reproducible from the seed in the message. It does not have to
    match atheris byte for byte, because nothing here asserts on the values it
    produces, only that the target survives them.
    """

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0

    @property
    def remaining(self) -> int:
        return max(0, len(self._data) - self._pos)

    def _next(self, count: int = 1) -> bytes:
        """
        The next bytes, or fewer. Exhaustion is not an error.

        atheris's provider runs out: once the input is consumed, every
        Consume call returns the low end of its range or an empty string, and
        that is what stops a recursive generator. A stub that cycled the bytes
        forever would never stop, so this one runs out too.
        """
        if count <= 0 or self._pos >= len(self._data):
            return b""
        out = self._data[self._pos:self._pos + count]
        self._pos += len(out)
        return bytes(out)

    def ConsumeBool(self) -> bool:
        raw = self._next()
        return bool(raw[0] & 1) if raw else False

    def ConsumeIntInRange(self, low: int, high: int) -> int:
        if high <= low:
            return low
        raw = self._next(8)
        if not raw:
            return low
        span = high - low + 1
        return low + (int.from_bytes(raw, "little") % span)

    def ConsumeRegularFloat(self) -> float:
        raw = self._next(8)
        if len(raw) < 8:
            return 0.0
        value = struct.unpack("<d", raw)[0]
        # atheris's regular float excludes NaN and the infinities.
        if math.isnan(value) or math.isinf(value):
            return 0.0
        return value

    def ConsumeUnicodeNoSurrogates(self, count: int) -> str:
        if count <= 0:
            return ""
        raw = self._next(count)
        if not raw:
            return ""
        # Map each byte into a printable range, with a few multi-byte
        # characters mixed in, and no surrogates.
        chars = []
        for byte in raw:
            if byte % 7 == 0:
                chars.append(chr(0x4E00 + byte))      # CJK
            elif byte % 11 == 0:
                chars.append(chr(0x0600 + (byte % 0x60)))  # Arabic
            else:
                chars.append(chr(32 + (byte % 95)))
        return "".join(chars)

    def ConsumeBytes(self, count: int) -> bytes:
        return self._next(max(0, count))


def install_atheris_stub() -> None:
    """Put a stub atheris in sys.modules if the real one is not installed."""
    try:
        import atheris  # noqa: F401
    except ImportError:
        # The expected case off the fuzzing image: the stub below is what the
        # tests run against. The else branch is the one that returns early,
        # because a real atheris must not be replaced.
        pass
    else:
        return

    stub = types.ModuleType("atheris")
    stub.FuzzedDataProvider = FakeFuzzedDataProvider

    class _NoOpContext:
        def __enter__(self):
            return None

        def __exit__(self, *exc):
            return False

    stub.instrument_imports = lambda *a, **k: _NoOpContext()
    stub.instrument_func = lambda f: f
    stub.Setup = lambda *a, **k: None

    def _refuse_to_fuzz(*a, **k):
        raise AssertionError(
            "atheris.Fuzz was called with the stub installed. These tests "
            "drive test_one_input directly; the real fuzzing runs under "
            "ClusterFuzzLite."
        )

    stub.Fuzz = _refuse_to_fuzz
    sys.modules["atheris"] = stub


install_atheris_stub()
