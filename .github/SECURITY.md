<!-- Generated from governance/SECURITY.md by scripts/sync-community-files.
     Do not edit this copy: edit governance/SECURITY.md and re-run the script.
     GitHub only detects community health files in the repository root,
     .github/ or docs/, and the website build renders governance/, so
     governance/ is the source and this is a generated copy. -->

# AAEP Security Policy

This document explains how to report security vulnerabilities in the Agent Accessibility Event Protocol, its reference implementations, and its tooling. It also describes the handling process, supported versions, and credit for reporters.

---

## 1. Do not report security issues in public

Please do **not** report a suspected vulnerability in:

- Public GitHub Issues
- GitHub Discussions
- Pull requests, commit messages, or code comments
- Social media, blogs, chat rooms, or conference talks

Use **GitHub Private Vulnerability Reporting** or **security@aaep-protocol.org** instead. Both channels are described in section 3.

A public post gives attackers the same information it gives maintainers, and does it before a fix exists. If you have already posted something publicly, tell us through one of the private channels and we will work out what to do next.

---

## 2. Who handles reports

AAEP currently has **one maintainer**: Abdulrafiu Izuafa. Reports go to that maintainer. There is no security team, no on-call rotation, and no bug bounty.

The timelines in section 5 are the project's commitments, and they account for that. If more maintainers join, this section and those timelines will be revised.

---

## 3. How to report

### 3.1 Main channel: GitHub Private Vulnerability Reporting

**Open a private report here: https://github.com/Ramseyxlil/aaep/security/advisories/new**

This is the preferred route. The report stays private to the maintainer, it keeps the discussion, the patch, and the published advisory in one place, and it lets us request a CVE and credit you without copying details between systems. You need a GitHub account, and nothing else.

You can also reach the same form from the repository's **Security** tab by selecting "Report a vulnerability."

### 3.2 Second channel: email

Email **security@aaep-protocol.org** if you cannot use GitHub, or if you would rather make first contact before writing anything up.

This channel exists so that not having a GitHub account is never a reason a vulnerability goes unreported. Use it to open the conversation, to ask whether something is in scope, or to say that you have found something and need somewhere to send it.

**Send the sensitive details through Private Vulnerability Reporting.** A reply to your email will invite you into a private advisory, and the reproduction steps, proof of concept, and affected versions belong there rather than in an inbox. The project does not publish a PGP key, so do not encrypt your email, and do not put a working exploit in one.

### 3.3 What to include in a report

Include enough for the issue to be reproduced and assessed:

- A clear description of the vulnerability and what it lets an attacker do
- Step by step instructions to reproduce it
- The affected component and version, for example `aaep-conformance 1.0.0`, a specific schema file, or a specific spec chapter
- The environment you saw it in: operating system, Python or Node version, transport in use
- A proof of concept if you have one. It will not be published without your permission.
- Your own view of the severity and of who is exposed
- Whether you have disclosed this to anyone else, and whether any disclosure deadline already applies
- How you want to be credited, or that you would rather stay anonymous

You do **not** need to:

- Be a security professional
- Supply a patch
- Hold a CVE identifier, we will request one if the issue warrants it
- Have worked out every consequence, report what you actually found

### 3.4 Reporting something that is not a security issue

For ordinary bugs, open a public issue with the bug report form. If you are unsure which it is, report it privately. Routing an over-cautious report to the public tracker costs nothing, and the reverse cannot be undone.

---

## 4. What is in scope

In scope:

- The AAEP specification, where an ambiguity creates a security risk
- The JSON Schemas under `schemas/`
- The conformance suite under `conformance/`
- The command line tools under `tools/aaep-tools/`
- The reference producers, subscribers, bridges, and extensions under `examples/`
- The website source under `website/`
- The project's CI workflows and release process

Out of scope:

- Third party implementations of AAEP that this project does not maintain. Report those to their maintainers.
- Vulnerabilities in upstream dependencies that do not affect AAEP code. Report those upstream. We will still update the dependency.
- Attacks that require conditions the threat model does not grant, see section 7.

If you are unsure whether something is in scope, report it.

---

## 5. Response timelines

| Stage | Commitment |
|---|---|
| Acknowledgement that the report was received | Within **3 working days** |
| First assessment, including whether it is confirmed and an initial severity | Within **10 working days** |
| Agreed remediation and disclosure plan | With or shortly after the first assessment |
| Fix for critical and high severity issues | Within **30 days** of confirmation |
| Fix for medium severity issues | Within **90 days** of confirmation |
| Fix for low severity issues | Within **180 days** of confirmation |

Working days means Monday to Friday, excluding public holidays where the maintainer lives.

The first two rows are commitments. The fix timelines are targets, and depend on the size of the fix. **If a target is going to slip, you will be told why and given a new date**, before the original date passes.

### 5.1 Severity

**[CVSS 3.1](https://www.first.org/cvss/) sets the severity.** The score and
the vector are recorded on the advisory, and the band it falls in is the
official severity:

| CVSS 3.1 base score | Severity |
|---|---|
| 9.0 to 10.0 | Critical |
| 7.0 to 8.9 | High |
| 4.0 to 6.9 | Medium |
| 0.1 to 3.9 | Low |

Two AAEP-specific rules sit on top of that, because CVSS has no metric for
either:

- **Disclosure of secrets is never rated below Medium.** API keys, passwords
  and bearer tokens reaching a subscriber, a log or a capture file is treated
  as at least Medium however the base score lands.
- **Critical is reserved for the safety contract.** Specifically: bypassing
  the confirmation protocol, defeating the enforcement of an irreversible or
  high risk action that should default to reject, or letting an agent
  misrepresent its identity to assistive technology. These are the
  guarantees the protocol exists to make, and breaking one of them is
  Critical whatever CVSS says.

Everything else takes the band from the score. An earlier version of this
section listed "exposes secrets" under Critical while also listing
"information disclosure other than secrets" under Medium, which put secret
disclosure in two bands at once and left the fix deadline in §5 ambiguous.
The two rules above replace that.

### 5.2 What happens after a report is confirmed

1. The report is tracked in a private GitHub Security Advisory.
2. A disclosure date is agreed with you, see section 6.
3. A fix is written and tested.
4. A CVE is requested if the issue warrants one.
5. Patched versions of the affected components are released.
6. The advisory is published through GitHub Security Advisories.
7. The fix is recorded in `CHANGELOG.md`.
8. You are credited, if you want to be, see section 6.2.

---

## 6. Coordinated disclosure

The default is **90 days** from the date a report is received to public disclosure. Within that window the issue stays private.

The date can move:

- **Earlier**, when a fix is ready and released and there is nothing to gain from waiting.
- **Later**, by mutual agreement, for example to give known downstream implementers time to update.
- **Earlier without agreement**, if the vulnerability is being exploited and users need to know now.

Public disclosure means the advisory is published through [GitHub Security Advisories](https://github.com/Ramseyxlil/aaep/security/advisories) and the fix is recorded in `CHANGELOG.md`. There is no separate mailing list or announcement channel to subscribe to.

**To be notified when an advisory is published**, watch the repository: select **Watch**, then **Custom**, then tick **Security alerts**. That is the supported way to hear about AAEP advisories as they go out.

You are asked not to disclose before the agreed date, with two exceptions. You may disclose if the vulnerability is being actively exploited and users need immediate warning, and you may disclose if the project misses its section 5 commitments without explanation for an extended period.

### 6.1 Safe harbor

For research that follows this policy, the project commits to:

1. Not pursue legal action against you.
2. Work with you to understand and fix the issue.
3. Not require a non-disclosure agreement as a condition of accepting your report.

In return, you are asked to:

1. Avoid privacy violations, data destruction, and service disruption.
2. Only interact with systems and accounts you own or have permission to test.
3. Stop at the point where you have demonstrated the issue, rather than exploiting it further.
4. Give the project reasonable time to respond before disclosing.
5. Comply with the law in your jurisdiction.

If the law where you are makes any of this ambiguous, get in touch before testing.

### 6.2 Credit

Reporters are credited by default in two places: the published **GitHub Security Advisory** and the **`CHANGELOG.md`** entry for the release that carries the fix.

Credit uses whatever name or handle you ask for, with a link if you want one. Say in your report that you would rather be anonymous, or credited as "an independent researcher", and that is what both places will say. You can change your mind at any point before publication. Credit is never contingent on the severity of the issue or on you supplying a patch.

Credit is recognition only. The project does not run a bug bounty and does not pay for reports.

---

## 7. Threat model

[`THREAT_MODEL.md`](../governance/THREAT_MODEL.md) is the full version: the assets, the six
trust boundaries, every threat with the file that mitigates it and the test
that proves it, what has gone wrong in the reference implementations and what
was done about it, and a section on what is not mitigated. Read that one if you
are deciding whether to run an AAEP producer in front of real users, or if you
are implementing one yourself.

What follows is the short form, which is what this policy needs in order to
classify a report.

The reference threat model treats the following as **trusted**:

- The human operating the assistive technology
- The assistive technology software itself
- The local environment the assistive technology runs in, meaning the operating system and its IPC mechanisms

And the following as **untrusted**:

- The network between producer and subscriber, unless it has been explicitly secured
- Other software on the user's machine that could intercept events
- Third party producers and bridges

The following are **outside** the model:

- An attacker with root or administrator access on the user's machine
- Side channel attacks on TLS implementations, which are deferred to the TLS specifications
- Compromised assistive technology, which the protocol has to trust in order to function

Issues that only occur under the conditions above are recorded but are not usually classified as AAEP vulnerabilities. Report them anyway if you think the boundary is drawn in the wrong place, since the model itself can be wrong.

---

## 8. Supported versions

| Version line | Receives security fixes |
|---|---|
| 1.x | Yes |
| 0.x | No, please upgrade |

Fixes land on the latest release of the 1.x line. Older 1.x patch releases are not backported to; upgrading to the current 1.x release is the supported path to a fix.

There are no long term support branches, because there is not yet a second major version that would need one.

---

## 9. Changes to this policy

The maintainer changes this policy by opening a pull request against `governance/SECURITY.md`, so every revision is reviewable in the repository's history before and after it lands. Changes are noted in `CHANGELOG.md`.

---

## 10. Related files

- Machine readable contact information: [`/.well-known/security.txt`](https://aaep-protocol.org/.well-known/security.txt), per [RFC 9116](https://www.rfc-editor.org/rfc/rfc9116)
- Project governance and the ACP process: [`GOVERNANCE.md`](GOVERNANCE.md)
- How to contribute: [`CONTRIBUTING.md`](CONTRIBUTING.md)
- Community standards: [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- Security considerations in the specification: [`spec/10-security.md`](../spec/10-security.md)
- The full threat model: [`THREAT_MODEL.md`](../governance/THREAT_MODEL.md)

This policy draws on the conventions established by [security.txt](https://securitytxt.org/), [GitHub Security Advisories](https://docs.github.com/en/code-security/security-advisories), the [OpenSSF Best Practices](https://www.bestpractices.dev/) criteria, and the [disclose.io](https://disclose.io/) safe harbor model.
