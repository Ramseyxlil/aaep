# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the seed corpus builder.

A corpus that comes out empty, or that writes nothing a target can use, is a
fuzzer starting from scratch every run. The job would stay green while finding
nothing, which is the failure mode worth guarding against here.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

BUILDER = pathlib.Path(__file__).resolve().parent.parent / "build_corpus.py"


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    output = tmp_path_factory.mktemp("corpus")
    result = subprocess.run(
        [sys.executable, str(BUILDER), "--output", str(output)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    return output


def test_every_target_gets_a_corpus(corpus):
    for name in ("envelope", "inbound", "conformance_checks",
                 "safe_args_summary"):
        directory = corpus / name
        assert directory.is_dir(), f"no corpus for {name}"
        assert list(directory.glob("*.json")), f"{name}'s corpus is empty"


def test_the_event_corpora_carry_the_specifications_examples(corpus):
    names = {p.name for p in (corpus / "envelope").glob("*.json")}
    # One per core event type at least, from the schemas' own examples.
    assert any("agent.awaiting.confirmation" in n for n in names)
    assert any("agent.session.started" in n for n in names)


def test_the_event_corpora_carry_the_invalid_fixtures(corpus):
    # An input one mutation away from valid is the most useful starting point
    # there is, and an invalid fixture is already one mutation away.
    names = {p.name for p in (corpus / "envelope").glob("*.json")}
    assert any(n.startswith("fixture-invalid-") for n in names)
    assert any(n.startswith("fixture-valid-") for n in names)


def test_every_seed_is_valid_json_or_deliberately_not(corpus):
    # The invalid fixtures are allowed to be anything. Everything else should
    # parse, because a seed that does not is a seed the fuzzer has to mutate
    # into something usable before it reaches the code under test.
    for path in (corpus / "envelope").glob("*.json"):
        if path.name.startswith("fixture-invalid-"):
            continue
        json.loads(path.read_text(encoding="utf-8"))


def test_the_redaction_corpus_carries_the_shapes_that_were_got_wrong(corpus):
    # GHSA-f4g7-qcfc-2gj6 was a secret nested inside a dictionary and inside a
    # list. Both shapes are in the corpus so the fuzzer starts from them.
    blobs = [p.read_text(encoding="utf-8") for p in
             (corpus / "safe_args_summary").glob("*.json")]
    joined = " ".join(blobs)
    assert "api_key" in joined
    assert "Authorization" in joined
    assert "PRIVATE KEY" in joined


def test_the_redaction_corpus_carries_something_that_is_not_a_secret(corpus):
    # A corpus of nothing but secrets would never exercise the path where an
    # argument comes through unredacted, which is the behaviour that makes the
    # summary useful to the person being asked to approve something.
    blobs = [p.read_text(encoding="utf-8") for p in
             (corpus / "safe_args_summary").glob("*.json")]
    assert any("Ade Bello" in b for b in blobs)


def test_the_builder_refuses_to_report_success_on_an_empty_corpus(tmp_path):
    # Reading the source rather than contriving an empty run: the guard is
    # there so a future change that finds no schemas fails loudly instead of
    # leaving a green job that fuzzes nothing.
    source = BUILDER.read_text(encoding="utf-8")
    assert "written == 0" in source
    assert "::error::" in source


def test_the_build_script_bundles_the_data_the_targets_load():
    """
    The data files the targets need are named in build.sh.

    compile_python_fuzzer bundles each target with PyInstaller, which collects
    Python modules and not the data beside them. Without these the binary
    starts, imports everything, and dies on the first input looking for
    envelope.schema.json. OSS-Fuzz's bad-build check catches that, which is
    how it was found; this test catches it in a pull request instead.
    """
    build = (pathlib.Path(__file__).resolve().parent.parent.parent
             / ".clusterfuzzlite" / "build.sh")
    source = build.read_text(encoding="utf-8")
    assert "aaep_conformance/schemas" in source, (
        "build.sh does not bundle the schemas the validators load"
    )
    assert "aaep_conformance/fixtures" in source, (
        "build.sh does not bundle the fixtures, which the backward "
        "compatibility check reads the frozen 1.0.0 envelope from"
    )


def test_the_data_the_targets_load_is_where_build_sh_says_it_is():
    """
    The paths in build.sh resolve against an installed conformance package.

    A test that only greps build.sh would pass after somebody moved the
    schemas. This one checks the layout it names.
    """
    aaep_conformance = pytest.importorskip("aaep_conformance")
    package = pathlib.Path(aaep_conformance.__file__).resolve().parent
    schemas = package / "schemas"
    fixtures = package / "fixtures"
    if not schemas.is_dir():
        pytest.skip(
            "running from a checkout where no build has copied the schemas "
            "into the package; the fallback path is used instead"
        )
    assert (schemas / "envelope.schema.json").is_file()
    assert (fixtures / "compat" / "envelope-1.0.0.schema.json").is_file()


def test_no_credential_shaped_literal_is_tracked_in_the_targets():
    """
    The redaction target's canary is assembled, not written out.

    It has to look like a credential, which is what makes it a literal a
    secret scanner reports on every run. Allowlisting the file would mean a
    real key pasted into it later is never found, so the shape is built at
    runtime instead. This test is what keeps somebody from writing it back
    out for readability.
    """
    fuzz_dir = pathlib.Path(__file__).resolve().parent.parent
    for path in fuzz_dir.glob("fuzz_*.py"):
        source = path.read_text(encoding="utf-8")
        for marker in ('"sk-', "'sk-", '"ghp_', '"xox', '"AKIA'):
            assert marker not in source, (
                f"{path.name} contains the literal {marker}..., which a "
                "secret scanner will report. Assemble it at runtime instead."
            )
