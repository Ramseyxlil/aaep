# Fuzz targets

Four targets, run by ClusterFuzzLite: briefly on every pull request, and for
longer on a schedule. Each one drives a piece of code that reads input somebody
else produced.

| Target | What it drives | What a crash means |
|---|---|---|
| `fuzz_envelope.py` | `validate_envelope_only` and `validate_event` | a subscriber or the conformance suite can be stopped by one malformed event |
| `fuzz_inbound.py` | the structural guard every subscriber runs | a screen reader stops reading at the event that crashed it |
| `fuzz_safe_args_summary.py` | the redaction helper | either a crash, or a secret in the output, which is worse |
| `fuzz_conformance_checks.py` | every check in the conformance suite | a producer can fail its own conformance run by crashing the runner |

## What these assert

A fuzz target that only looks for crashes finds crashes. Three of these assert
something stronger, so the fuzzer is looking for a wrong answer and not only for
an exception:

- `fuzz_envelope.py` checks that the envelope-only errors are a subset of the
  full errors. Checking the event type as well can only add findings, never
  remove one, and a build where it removes one is reporting a valid event where
  it should report an invalid one.
- `fuzz_inbound.py` checks that an event the guard accepts carries the fields
  the guard claims to require. A guard that says yes while a required field is
  absent is worse than no guard, because it is relied on.
- `fuzz_safe_args_summary.py` checks that a secret present in the input is not
  present in the output. This is the invariant the helper exists for, and it
  was broken once already: GHSA-f4g7-qcfc-2gj6, where secrets nested inside a
  dictionary were written out in full.

## Running one locally

Atheris ships Linux wheels only, so this needs Linux or a container:

```bash
pip install atheris
python fuzz/fuzz_safe_args_summary.py -atheris_runs=100000
```

With a corpus directory, which is how CI runs them:

```bash
python fuzz/fuzz_envelope.py fuzz/corpus/envelope/ -max_total_time=60
```

## Reproducing a finding

ClusterFuzzLite attaches the input that crashed to the failed run as an
artifact. Replay it against the target:

```bash
python fuzz/fuzz_envelope.py path/to/crash-input
```

## Hypothesis is still here

`conformance/tests/test_properties.py` keeps its property tests. The two do
different jobs: Hypothesis generates structured values from the schemas and
shrinks a failure to something a person can read, and the fuzzer finds the
byte sequence nobody thought to generate. Neither replaces the other.
