#!/bin/bash -eu
# Build the fuzz targets for ClusterFuzzLite.
#
# -e so a failed install fails the build rather than producing a target that
# cannot import. A target that fails to import reports nothing while the job
# looks green, which is the worst outcome available here.

# The packages the targets import. Installed rather than put on sys.path, so
# the targets run the same code a user would get.
#
# --no-deps is deliberate: the dependency ranges are resolved by the audit jobs
# in supply-chain.yml and the OSV job in security-scan.yml, and a fuzzing build
# that resolves them again picks up whatever is newest today, which makes a
# crash depend on the day it was found. The targets only need the code in this
# repository plus jsonschema.
python3 -m pip install --upgrade pip
# jsonschema for the validators the targets drive. httpx because importing the
# CLI debug subscriber's package reaches its listener, which needs it; the
# target only uses the dependency-free inbound module, but Python imports the
# package to get there.
python3 -m pip install jsonschema httpx
python3 -m pip install --no-deps \
  "$SRC/aaep/conformance" \
  "$SRC/aaep/tools/aaep-tools" \
  "$SRC/aaep/examples/producers/python-minimal" \
  "$SRC/aaep/examples/subscribers/cli-debug"

# Prove every target imports before building it. compile_python_fuzzer wraps
# the target in a launcher; it does not run it, so a broken import would not
# surface until the first fuzzing run.
for target in "$SRC"/aaep/fuzz/fuzz_*.py; do
  name="$(basename "$target" .py)"
  echo "Checking ${name} imports"
  PYTHONPATH="$SRC/aaep/fuzz" python3 -c "import ${name}"
done

# compile_python_fuzzer bundles each target with PyInstaller, which collects
# the Python modules and not the data files beside them. Without these the
# binary starts, imports everything, and dies on the first input with
# FileNotFoundError looking for envelope.schema.json, which the bad-build
# check correctly reports as a broken target.
#
# Two trees have to come along: the schemas the validators load, and the
# frozen 1.0.0 envelope the backward-compatibility check validates against.
# The destination paths are where the code looks, which is beside the package.
CONFORMANCE_DIR="$(python3 -c 'import aaep_conformance, pathlib; print(pathlib.Path(aaep_conformance.__file__).parent)')"
ADD_DATA=(
  --add-data "${CONFORMANCE_DIR}/schemas:aaep_conformance/schemas"
  --add-data "${CONFORMANCE_DIR}/fixtures:aaep_conformance/fixtures"
)

for target in "$SRC"/aaep/fuzz/fuzz_*.py; do
  compile_python_fuzzer "$target" "${ADD_DATA[@]}"
done

# Seed corpora, built here rather than taken from the repository. Starting
# from the specification's own examples means the fuzzer begins from documents
# that reach past the first rejection, instead of spending its budget
# rediscovering that random bytes are not JSON.
#
# Generated rather than tracked for the reasons in fuzz/build_corpus.py: the
# event seeds are copies of files already in the repository, and a corpus for
# a redaction fuzzer has to contain credential-shaped strings, which a tracked
# corpus would either have a secret scanner reporting on every run or would
# need an allowlist over, and then a real secret put there would not be found.
CORPUS_DIR="$(mktemp -d)"
python3 "$SRC/aaep/fuzz/build_corpus.py" --output "$CORPUS_DIR"

for corpus in "$CORPUS_DIR"/*/; do
  [ -d "$corpus" ] || continue
  name="$(basename "$corpus")"
  zip -j "$OUT/fuzz_${name}_seed_corpus.zip" "$corpus"*
done
