# Build image for the ClusterFuzzLite runs.
#
# Based on OSS-Fuzz's Python base image, which brings libFuzzer, the sanitizer
# runtimes and the helper scripts that ClusterFuzzLite expects. Nothing in this
# repository builds a container for any other purpose, so this file is only
# ever used by the two cflite workflows.
#
# The base image is pinned by digest rather than by tag. gcr.io/oss-fuzz-base
# rebuilds the tags regularly, and a fuzzing run whose toolchain changes under
# it reports crashes that nobody can reproduce.
# v1, resolved 22 December 2026. Raise it deliberately: a toolchain that
# changes under a fuzzing run produces crashes nobody can reproduce.
FROM gcr.io/oss-fuzz-base/base-builder-python@sha256:ed56c9585d45eaa8cd9bb3c42b0e4d622c2e56d7f87221a5efa238c93c5bf8b3

# The whole repository, because the targets import from four packages in it.
COPY . $SRC/aaep
WORKDIR $SRC/aaep

COPY .clusterfuzzlite/build.sh $SRC/build.sh
