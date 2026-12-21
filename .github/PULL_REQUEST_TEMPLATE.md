> **This is not a security vulnerability.** Security issues go to
> https://github.com/Ramseyxlil/aaep/security/advisories/new
>
> Do not describe, demonstrate, or fix a vulnerability in a public pull
> request. A public patch is a disclosure: the diff tells an attacker what was
> wrong before most users have updated. See
> [SECURITY.md](../governance/SECURITY.md).

<!--
Please complete this template so the change can be reviewed efficiently.
Delete sections that genuinely do not apply, rather than leaving them blank.

See governance/CONTRIBUTING.md for the full contribution guide and
governance/CODE_OF_CONDUCT.md for community standards.
-->

## What changed

<!-- Required: one to three sentences. What does this do, and why. -->

## Type of change

<!-- Required: check exactly one. -->

- [ ] Bug fix (does not change the spec or schemas)
- [ ] Feature (adds capability without breaking existing behavior)
- [ ] Documentation (no code or spec changes)
- [ ] Spec change (modifies the normative specification; requires an ACP)
- [ ] Schema change (modifies JSON schemas; requires an ACP)
- [ ] Breaking change (incompatible with existing AAEP implementations; requires an ACP and a migration plan)
- [ ] Tooling, CI, or build (affects only the development process)

## Linked issue

<!-- Required. Use "Closes #123" so the issue closes on merge, or "Related to #123".
Write "None" if this is unsolicited; that is allowed, it just gets read differently. -->

Closes #

## Spec chapters affected

<!--
Required. List every specification chapter and section this touches, or write
"None" if it touches none.

Changes to normative text need an accepted ACP before they can merge. Link it.

Examples:
  None.
  Chapter 6 §6.4.1 (default decision rules), Chapter 4 §4.3 (tool.invoked fields).
  Chapter 7 §7.2 only. ACP: governance/proposals/ACP-0003-....md
-->

- Chapters and sections:
- Schema files:
- ACP (if this is a normative change):

## Conformance suite result

<!--
Required. Run the suite and paste the outcome. "Not run" is an acceptable
answer if the change cannot affect conformance; say why.

  cd conformance && pip install -e ".[dev]" && pytest

For a change to a producer or subscriber, also run the suite against it:

  aaep-conformance producer --endpoint http://localhost:8080 --level 2
-->

```
paste the result here
```

- [ ] Suite passes at Level 1
- [ ] Suite passes at Level 2
- [ ] Suite passes at Level 3
- [ ] Not applicable (explain above)

## Accessibility implications

<!--
Required for every pull request. Per governance/CONTRIBUTING.md §6.2, pull
requests without this section are returned without review.

If you believe this change has no accessibility implications, say so
explicitly. Do not leave it blank. Examples:

  "No accessibility implications: this is a CI change."
  "Improves screen reader announcement order for confirmation events."
  "May affect users on slow connections; tested with 3G throttling."
-->

## Docs updated

<!-- Required. Check what you updated, or say why nothing needed updating. -->

- [ ] Guides (`guides/`)
- [ ] Package or example README
- [ ] Root README
- [ ] `CHANGELOG.md`
- [ ] Governance documents (`governance/`)
- [ ] Website source (`website/src/`)
- [ ] Nothing needed updating (explain why)

## How this was tested

<!-- Required: what you actually ran, not what you intended to run. -->

- [ ] Added or updated tests
- [ ] Existing tests pass locally
- [ ] Tested manually (describe how)
- [ ] Not applicable (explain why)

## DCO sign-off

All commits must be signed off under the
[Developer Certificate of Origin](https://developercertificate.org/). Use
`git commit -s`, which appends a `Signed-off-by` line, or add it by hand:

```
Signed-off-by: Your Name <your.email@example.com>
```

To sign off commits you have already made: `git rebase --signoff main`.

- [ ] Every commit in this pull request is signed off (`git commit -s`)

## Checklist

- [ ] My commits follow [Conventional Commits](https://www.conventionalcommits.org/)
- [ ] I have read [CONTRIBUTING.md](../governance/CONTRIBUTING.md)
- [ ] I agree to license my contribution under MIT (code) or CC-BY-4.0 (specification text)
- [ ] No `aria-hidden="true"` on focusable elements (if this changes HTML)
- [ ] No motion that ignores `prefers-reduced-motion` (if this changes CSS)
- [ ] No tool call can reach a side effect without a risk classification or a confirmation (if this changes a producer)

## Additional context

<!-- Anything else a reviewer should know: screenshots, measurements, related
discussions. -->
