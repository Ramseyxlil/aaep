#!/usr/bin/env python3
# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Fuzz the structural guard every subscriber runs before dispatch.

check_event decides whether an event is safe to speak aloud or render as a
question. It runs on every event, in the CLI subscriber, the Narrator bridge,
the NVDA add-on and the React subscriber. If it raises, the subscriber stops at
the event that crashed it, and a screen reader that stops reading is the
failure this whole protocol exists to prevent.

The target also checks what an acceptance means. When the guard says an event
is fine, the fields it claims to require have to be there and have to be of the
kind it claims. A guard that answers yes while a required field is absent is
worse than no guard at all, because the subscriber relies on it.
"""

import sys

import atheris

from _harness import add_packages_to_path, consume_event

add_packages_to_path()

with atheris.instrument_imports():
    from aaep_cli_debug.inbound import (
        REQUIRED_CLARIFICATION_FIELDS,
        REQUIRED_CONFIRMATION_FIELDS,
        REQUIRED_ENVELOPE_FIELDS,
        check_event,
    )


def test_one_input(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    event = consume_event(fdp)

    reason = check_event(event)

    if reason is not None:
        if not isinstance(reason, str) or not reason:
            raise AssertionError(
                "the guard refused an event without saying why, which leaves "
                "nothing in the log for whoever has to work out what the "
                "producer sent"
            )
        return

    # Accepted. Everything it claims to require has to be present.
    if not isinstance(event, dict):
        raise AssertionError("the guard accepted something that is not an object")

    for field in REQUIRED_ENVELOPE_FIELDS:
        if field not in event:
            raise AssertionError(
                f"the guard accepted an event with no {field}, which it lists "
                "as required"
            )

    for field in ("event_id", "session_id", "timestamp"):
        if not isinstance(event[field], str) or not event[field]:
            raise AssertionError(
                f"the guard accepted an event whose {field} is not a "
                "non-empty string"
            )

    if not isinstance(event["producer"], dict):
        raise AssertionError(
            "the guard accepted an event whose producer is not an object"
        )

    event_type = event["type"]
    if event_type == "aaep:agent.awaiting.confirmation":
        for field in REQUIRED_CONFIRMATION_FIELDS:
            if field not in event:
                raise AssertionError(
                    f"the guard accepted a confirmation with no {field}. A "
                    "confirmation reaches somebody being asked to approve an "
                    "action, and every one of these fields is needed to ask "
                    "the question or to send the answer back."
                )
        token = event["reply_token"]
        if not isinstance(token, str) or not token.startswith("rpl_"):
            raise AssertionError(
                "the guard accepted a confirmation whose reply token is not "
                "shaped like one, so the answer cannot get back"
            )
        if event["default_decision"] not in ("accept", "reject"):
            raise AssertionError(
                "the guard accepted a confirmation whose default decision is "
                "neither accept nor reject, so nobody knows what happens on "
                "a timeout"
            )

    elif event_type == "aaep:agent.awaiting.clarification":
        for field in REQUIRED_CLARIFICATION_FIELDS:
            if field not in event:
                raise AssertionError(
                    f"the guard accepted a clarification with no {field}"
                )


def main() -> None:
    atheris.Setup(sys.argv, test_one_input)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
