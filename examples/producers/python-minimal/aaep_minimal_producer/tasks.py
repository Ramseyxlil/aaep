# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
tasks.py: keeping a started task alive until it finishes.

A request handler that starts an agent run and returns 202 does not await the
task it started. asyncio keeps only a weak reference to a running task, so a
task whose last strong reference is dropped can be garbage collected part way
through. The symptom is a session that stops emitting events with nothing in
the log to explain it, and for somebody listening through a screen reader,
announcements stop and the agent looks like it hung.

This is its own module, and not part of http_safety where it started, because
it has no business needing a web framework. The emitter calls it for an async
transport, the emitter is imported by the fuzz targets, and the fuzz targets
install nothing but a JSON schema validator. A helper made of two lines of
asyncio should not decide what else has to be installed.
"""

from __future__ import annotations

import asyncio
from typing import Any, Coroutine

#: Tasks started by a caller that does not await them. Held until each one
#: finishes. The set is small by construction, one entry per run in flight.
_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()


def spawn_tracked(
    coro: Coroutine[Any, Any, Any], *, name: str | None = None,
) -> asyncio.Task[Any]:
    """
    Start `coro` as a task and keep a strong reference until it finishes.

    Use this anywhere a handler starts work it will not await. The returned
    task is the same one create_task would have returned, so a caller that
    wants to cancel or await it still can.
    """
    task = asyncio.create_task(coro, name=name)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task
