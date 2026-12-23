# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for keeping a started task alive.

A handler that starts an agent run and returns 202 does not await it. asyncio
keeps only a weak reference to a running task, so a task whose last strong
reference is dropped can be collected while it is still running. The symptom
is a session that stops emitting events with nothing in the log to explain it,
and for somebody listening through a screen reader, announcements stop and the
agent looks like it hung.
"""

from __future__ import annotations

import asyncio
import gc

import pytest

from aaep_minimal_producer.tasks import _BACKGROUND_TASKS, spawn_tracked


class TestBackgroundTasks:
    """What spawn_tracked holds, and when it lets go."""

    @pytest.mark.asyncio
    async def test_a_started_task_is_held_until_it_finishes(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def work():
            started.set()
            await release.wait()
            return "done"

        task = spawn_tracked(work())
        await started.wait()

        assert task in _BACKGROUND_TASKS

        release.set()
        assert await task == "done"
        # The done callback runs on the next loop pass.
        await asyncio.sleep(0)
        assert task not in _BACKGROUND_TASKS

    @pytest.mark.asyncio
    async def test_the_task_survives_a_collection_with_no_other_reference(self):
        finished = asyncio.Event()

        async def work():
            await asyncio.sleep(0)
            finished.set()

        # No name bound to the task here, which is the case this guards.
        spawn_tracked(work())
        gc.collect()

        await asyncio.wait_for(finished.wait(), timeout=2.0)

    @pytest.mark.asyncio
    async def test_a_failing_task_does_not_stay_in_the_set(self):
        async def boom():
            raise RuntimeError("no")

        task = spawn_tracked(boom())
        with pytest.raises(RuntimeError):
            await task
        await asyncio.sleep(0)
        assert task not in _BACKGROUND_TASKS

    @pytest.mark.asyncio
    async def test_a_name_reaches_the_task(self):
        async def work():
            return None

        task = spawn_tracked(work(), name="aaep-session-test")
        assert task.get_name() == "aaep-session-test"
        await task
