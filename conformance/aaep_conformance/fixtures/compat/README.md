# Frozen schemas

The envelope schema as it shipped in a previous release, kept byte for byte.

`envelope-1.0.0.schema.json` is `schemas/envelope.schema.json` at the **v1.0.3**
tag, which is the last release before the 1.1.0 envelope additions. It is not
edited, reformatted, or renamed internally: its `$id` is the same as the current
schema's, because that is what it was. Verify it with

    git show v1.0.3:schemas/envelope.schema.json | shasum -a 256
    shasum -a 256 envelope-1.0.0.schema.json

It is here rather than under `aaep_conformance/schemas/` because that directory
is populated at build time from the repository root and is gitignored. A frozen
copy has to be tracked, so it lives with the fixtures, which is also what it is:
a fixture representing a past release.

It exists so the backward-compatibility check in `checks/compat.py` validates a
1.1 event against the real 1.0 schema rather than against a reconstruction.
A reconstruction would be written by the same person making the change it is
meant to catch, which is no check at all.

Because the `$id` collides with the current schema's, this file must never be
registered in the shared resolver store. `checks/compat.py` loads it into a
validator of its own.

To add a frozen copy for a future release, take it from the tag and leave it
alone:

    git show v1.1.0:schemas/envelope.schema.json \
      > conformance/aaep_conformance/fixtures/compat/envelope-1.1.0.schema.json
