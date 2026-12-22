#!/usr/bin/env python3
# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Build the seed corpora for the fuzz targets.

Run at build time rather than committed, for two reasons.

The corpus is derived: the event seeds are the specification's own examples
and the conformance fixtures, both of which are already in the repository. A
tracked copy is 148 duplicate files that go stale the moment an example
changes, and nothing would notice.

The second reason is that a corpus for a redaction fuzzer has to contain
things that look like credentials, and a corpus for a reply-token guard has
to contain things that look like reply tokens. Tracking those means either a
secret scanner reporting them on every run, or an allowlist over a directory
whose whole purpose is to hold credential-shaped strings, which would then not
be scanned if a real secret were ever put there. Generating them avoids the
choice.

Usage:

    python fuzz/build_corpus.py --output /tmp/corpus
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

#: Targets that take an AAEP event. They share a corpus because an input
#: useful to one is useful to the others: the same documents drive the
#: envelope validators, the subscriber guard and the conformance checks.
EVENT_TARGETS = ("envelope", "inbound", "conformance_checks")

#: Argument structures for the redaction target. Each one is a shape the
#: helper has to get right, and the three in the middle are the shapes
#: GHSA-f4g7-qcfc-2gj6 got wrong.
ARGUMENT_SEEDS: list[dict] = [
    {"recipient": "ade@example.com", "amount": 50000},
    {"config": {"api_key": "sk-REPLACED-AT-BUILD-TIME"}},
    {"headers": [{"Authorization": "Bearer REPLACED-AT-BUILD-TIME"}]},
    {"url": "https://user:REPLACED-AT-BUILD-TIME@example.com/path"},
    {"a": {"b": {"c": {"d": {"e": "too deep to reach"}}}}},
    {"token": ["one", "two", {"nested_secret": "x"}]},
    {"note": "-----BEGIN RSA PRIVATE KEY-----\nREPLACED\n-----END RSA PRIVATE KEY-----"},
    {"query": "SELECT * FROM accounts WHERE id = 7"},
    {},
    {"empty_list": [], "empty_dict": {}, "none": None, "bool": True},
    {"recipient": "Ade Bello", "note": "A perfectly ordinary argument"},
]


def repository_root(start: pathlib.Path) -> pathlib.Path:
    """Walk up until the schemas directory appears."""
    for candidate in [start, *start.parents]:
        if (candidate / "schemas" / "core").is_dir():
            return candidate
    raise SystemExit(
        "Could not find the repository root from "
        f"{start}. Looked for a schemas/core directory."
    )


def build(output: pathlib.Path) -> int:
    root = repository_root(pathlib.Path(__file__).resolve().parent)
    written = 0

    event_dirs = []
    for name in EVENT_TARGETS:
        directory = output / name
        directory.mkdir(parents=True, exist_ok=True)
        event_dirs.append(directory)

    def write_event(stem: str, payload: bytes) -> None:
        nonlocal written
        for directory in event_dirs:
            (directory / f"{stem}.json").write_bytes(payload)
            written += 1

    # The specification's own examples.
    for schema_path in sorted((root / "schemas" / "core").glob("*.json")):
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        stem = schema_path.name.replace(".schema.json", "")
        for index, example in enumerate(schema.get("examples", [])):
            write_event(
                f"{stem}-{index}",
                json.dumps(example, ensure_ascii=False, sort_keys=True).encode(),
            )

    # The conformance fixtures, valid and invalid both. An input one mutation
    # away from valid is the most useful starting point there is, and the
    # invalid ones are already one mutation away in the other direction.
    fixtures = root / "conformance" / "aaep_conformance" / "fixtures"
    for sub in ("valid", "invalid"):
        for path in sorted((fixtures / sub).glob("*.json")):
            write_event(f"fixture-{sub}-{path.stem}", path.read_bytes())

    # The redaction target's arguments. The placeholder strings are replaced
    # here rather than written into the source, so nothing in this repository
    # contains a credential-shaped literal for a scanner to report.
    args_dir = output / "safe_args_summary"
    args_dir.mkdir(parents=True, exist_ok=True)
    credential = "sk-" + "a1b2c3d4e5f6" * 2
    for index, seed in enumerate(ARGUMENT_SEEDS):
        payload = json.dumps(seed, ensure_ascii=False, sort_keys=True)
        payload = payload.replace("REPLACED-AT-BUILD-TIME", credential)
        payload = payload.replace("REPLACED", credential)
        (args_dir / f"args-{index}.json").write_text(payload, encoding="utf-8")
        written += 1

    print(f"Wrote {written} seed files to {output}")
    if written == 0:
        print(
            "::error::The corpus is empty. The fuzzer would start from "
            "nothing, which wastes its budget rediscovering that random "
            "bytes are not JSON.",
            file=sys.stderr,
        )
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", required=True, type=pathlib.Path,
        help="Directory to write the corpora into, one subdirectory per target",
    )
    args = parser.parse_args()
    return build(args.output)


if __name__ == "__main__":
    sys.exit(main())
