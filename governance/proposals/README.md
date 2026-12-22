# AAEP Change Proposals (ACPs)

An ACP is how a significant change to AAEP gets proposed, discussed, and
recorded. The model is Python's PEP process and the IETF's RFC process, scaled
down to a project with one maintainer.

This directory holds the proposals themselves. The process rules live in
[`../GOVERNANCE.md`](../GOVERNANCE.md) §4, and the practical guidance on
writing one lives in [`../CONTRIBUTING.md`](../CONTRIBUTING.md) §6.

---

## Current proposals

| ACP | Title | Status | Type |
|---|---|---|---|
| [0001](ACP-0001-protocol-launch.md) | AAEP v1.0.0 Protocol Launch | Final | Standards Track |
| [0002](ACP-0002-multilingual-extension.md) | Multilingual Extension | See the proposal | Standards Track |
| [0003](ACP-0003-fail-closed-classification.md) | Producers MUST NOT treat a missing risk classification as safe | Accepted | Standards Track |
| [0004](ACP-0004-pace-and-cognitive-load.md) | Speech rate and cognitive load hints | Accepted | Standards Track |

[`template.md`](template.md) is the starting point for a new one. Copy it,
number it, fill it in.

---

## When you need an ACP

You need one if the change:

- Adds, removes, or changes the semantics of a core event type
- Adds or changes a required field in any schema
- Changes the subscription handshake, the confirmation protocol, or the
  clarification protocol
- Changes what a conformance level requires
- Adds a canonical extension, meaning one maintained in this repository
- Changes the governance documents themselves

You do **not** need one for:

- Fixing a bug in a reference implementation
- Clarifying specification wording without changing what it requires
- Adding a test, a guide, or documentation
- Writing your own extension in your own repository, which needs no
  permission from anyone. See
  [`../../guides/EXTENSIONS_GUIDE.md`](../../guides/EXTENSIONS_GUIDE.md).
- Tooling, CI, and build changes

If you are not sure, open a specification change proposal issue and ask. It is
a cheaper way to find out than writing a document nobody needed.

---

## How to submit one

1. **Open an issue first** using the specification change proposal form. The
   idea gets shaped there before anyone writes a document. Skipping this step
   usually means rewriting the proposal once the discussion happens anyway.
2. **Copy [`template.md`](template.md)** to `ACP-NNNN-short-title.md`, where
   `NNNN` is the next unused number, zero padded. Today that is `0004`.
3. **Fill in every section.** The accessibility implications section is
   required: a proposal that omits it is returned without review. AAEP exists
   to make agents usable with assistive technology, so a change needs to say
   who it helps.
4. **Open a pull request** adding your file to this directory.
5. **Expect discussion.** Objections get addressed substantively, not waited
   out.
6. **Implementation follows acceptance**, as ordinary pull requests that cite
   the ACP number. The proposal reaches Final only once the implementation has
   shipped in a release.

---

## Lifecycle

```
Draft -> Discussion -> Last Call -> Accepted | Rejected | Withdrawn
                                        |
                                        v
                                  Final (after implementation ships)
```

| Status | Meaning |
|---|---|
| Draft | Written and submitted, not yet discussed |
| Discussion | Open for comment on the pull request |
| Last Call | Discussion has stabilised; a final decision window is open |
| Accepted | Approved and merged; implementation can begin |
| Final | The implementation has shipped in a release |
| Rejected | Not approved, with the reasoning recorded on the pull request |
| Withdrawn | The author withdrew it |

An ACP that stays Accepted but unimplemented for 18 months expires and has to
be proposed again.

---

## Who decides

The maintainer decides. An ACP is accepted or rejected by Abdulrafiu Izuafa in
public, on the pull request, with the reasoning recorded.

`GOVERNANCE.md` §4.3 sets out an approval table involving working groups and a
Steering Committee. Those bodies are planned; see `GOVERNANCE.md` §0 for which
exist today and the condition that brings each planned one into being.

A proposal is judged on its argument, and the decision comes with a written
reason.

---

## Numbering

Numbers are sequential, assigned when the pull request is opened, and never
reused. A rejected or withdrawn ACP keeps its number, so the sequence records
what was considered as well as what was adopted.
