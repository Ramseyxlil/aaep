# Maintainer setup

Everything in this file needs a person with admin rights on the repository.
None of it can be done from a pull request, which is why it is written down
rather than automated.

Work through it in order. Section 1 is the one that matters most: until
Private Vulnerability Reporting is on, the `SECURITY.md` the project publishes
points at a form that does not accept reports.

This file is deliberately not rendered on the website. The build renders
`spec/`, `guides/` and `governance/` only, and `.github/` is excluded, so this
stays in the repository where it is useful and off the public site where it is
not.

Tick these off as you go. Nothing here is urgent except section 1.

- [ ] 1. Private Vulnerability Reporting
- [ ] 2. Dependabot alerts and security updates
- [ ] 3. Secret scanning and push protection
- [ ] 4. Branch ruleset on `main`
- [ ] 5. Discussions, with categories
- [ ] 6. PyPI Trusted Publishers
- [ ] 7. npm publishing
- [ ] 8. Scorecard read token (optional)
- [ ] 9. bestpractices.dev registration
- [ ] 10. Verify the deploy serves `.well-known/`

---

## 1. Turn on Private Vulnerability Reporting

**Do this first.** `governance/SECURITY.md` names
`https://github.com/Ramseyxlil/aaep/security/advisories/new` as the main
reporting channel, and `.well-known/security.txt` lists it as a `Contact`. If
the feature is off, that URL does not accept reports, and a researcher who
follows the policy finds a dead end.

Clicks:

1. Go to **Settings** (repository, not account).
2. In the left sidebar, **Security and quality** (on some accounts this is
   **Advanced Security**).
3. Find **Private vulnerability reporting**.
4. Click **Enable**.

Verify: open `https://github.com/Ramseyxlil/aaep/security/advisories/new` in a
logged-out browser, or an incognito window. You should see a report form, not
a 404.

While you are on this page, also set:

- **Default branch** for new advisories: `main`.
- Under **Security policy**, confirm GitHub has found `SECURITY.md`. It looks
  in the repository root, `.github/` and `docs/`. The repository keeps the
  source in `governance/` and a generated copy in `.github/`, which is what
  GitHub detects. If it reports no policy, run
  `./scripts/sync-community-files` and commit the result.

---

## 2. Dependabot alerts and security updates

Clicks:

1. **Settings** > **Security and quality**.
2. **Dependabot alerts** > **Enable**.
3. **Dependabot security updates** > **Enable**.
4. Leave **Dependabot version updates** alone: it is configured in
   `.github/dependabot.yml`, which is already committed, and enabling it here
   would duplicate that.
5. **Grouped security updates** > **Enable**, so a week's advisories arrive as
   one pull request rather than twenty.

What this gets you that the `supply-chain.yml` workflow does not: alerts fire
when an advisory is published, rather than on the next weekly run.

---

## 3. Secret scanning and push protection

Clicks:

1. **Settings** > **Security and quality**.
2. **Secret scanning** > **Enable**.
3. **Push protection** > **Enable**.

Push protection is the one worth having. It blocks a commit containing a
recognised credential before it reaches GitHub, which is the only point at
which a leaked secret is still not leaked. Once a secret is pushed, rotating
it is the only real fix.

The repository has a `.gitleaks.toml` that allowlists the specification's
example `reply_token` values and the deliberately fake credentials in the
redaction tests. GitHub's scanner uses its own rules and may flag those
separately. If it does, dismiss them as **Used in tests**, and do not widen
the allowlist to cover a whole directory.

---

## 4. Branch ruleset on `main`

Use a **ruleset**, not the older branch protection screen. Rulesets are
evaluated together, can be previewed before enforcing, and show which rule
blocked a push.

Clicks:

1. **Settings** > **Rules** > **Rulesets** > **New ruleset** > **New branch
   ruleset**.
2. **Ruleset name**: `main-protection`.
3. **Enforcement status**: **Active**.
4. **Target branches** > **Add target** > **Include default branch**.
5. Tick these rules:

   - **Restrict deletions**
   - **Block force pushes**
   - **Require linear history**
   - **Require a pull request before merging**
     - Required approvals: **0**

       With one maintainer, 1 would lock you out of your own repository:
       GitHub does not let you approve your own pull request. Set this to 1 as
       soon as there is a second maintainer. Until then the value of this rule
       is that every change arrives as a reviewable pull request with status
       checks, not that someone else signed it off.
     - Tick **Dismiss stale pull request approvals when new commits are
       pushed**
     - Tick **Require conversation resolution before merging**
   - **Require status checks to pass**
     - Tick **Require branches to be up to date before merging**
     - Add the checks listed below

6. **Create**.

### The exact status check names

These are the `name:` of each job, which is what the ruleset matches. They
only appear in the picker after a workflow has run at least once on a branch,
so push a throwaway branch first, let CI run, then come back and add them.

From `conformance-tests.yml`:

```
Conformance suite self-test (Py 3.10)
Conformance suite self-test (Py 3.11)
Conformance suite self-test (Py 3.12)
Conformance gate
```

From `spec-build.yml`:

```
Build website
Build summary
```

From `publish-website.yml`, for pushes to `main` only:

```
Verify the artifact contains .well-known
```

From `schema-validation.yml`:

```
Validate JSON schemas
Verify TypeScript types parse
```

From `site-quality.yml`:

```
Internal links and anchors
WCAG 2.2 AA
```

From `repo-hygiene.yml`:

```
Community health files are in sync
Citation and project metadata
No generated files tracked in git
```

From `codeql.yml`:

```
Analyze python
Analyze javascript-typescript
```

From `supply-chain.yml`:

```
Secret scan (full history)
Dependency review
```

Notes on what is deliberately **not** in that list:

- The `pip-audit (...)` and `npm audit (...)` matrix jobs. An advisory
  published upstream would block every unrelated pull request until someone
  upgraded a dependency. They still run and still fail visibly; they just do
  not gate merges.
- The producer conformance matrix jobs (`python-minimal conformance` and so
  on). `Conformance gate` already aggregates them.
- `OpenSSF Scorecard`. It runs on a schedule and on `branch_protection_rule`,
  not on pull requests.

---

## 5. Discussions

Clicks:

1. **Settings** > **General** > scroll to **Features**.
2. Tick **Discussions**.
3. Click **Set up discussions**, which creates a welcome post. Edit or delete
   it.

### Categories

Go to the **Discussions** tab, then the pencil icon next to **Categories**.
GitHub creates a default set; delete the ones you are not using so the list
stays short enough to read.

Create these five:

| Category | Format | Description to paste |
|---|---|---|
| **Q&A** | Question and answer | Ask how to implement something, or how to read a part of the specification. Mark an answer when one works, so the next person finds it. |
| **Ideas** | Open-ended discussion | Early-stage thoughts, before they are concrete enough for an issue or an ACP. Nothing here is a commitment. |
| **Spec proposals** | Open-ended discussion | Discuss a normative change before writing an ACP. See governance/proposals/README.md for the process. |
| **Show and tell** | Open-ended discussion | Built something with AAEP? Show it here. Prototypes and partial integrations are welcome; this is not a showcase of finished work. |
| **Announcements** | Announcement | Releases and project news. Maintainers post; anyone can comment. |

Set **Announcements** to the announcement format so only maintainers can start
threads there.

After enabling, check that `governance/SUPPORT.md` reads correctly: it points
people at Discussions and says what to do if Discussions is not enabled yet.
Once it is, that caveat can go.

---

## 6. PyPI Trusted Publishers

`.github/workflows/release.yml` publishes through Trusted Publishing, so there
is no PyPI API token anywhere in the repository or in its secrets. A token
that does not exist cannot be stolen. In exchange, each package needs a
Trusted Publisher configured on PyPI **before** the first release runs.

For each of the 11 packages below, on PyPI:

1. Log in at https://pypi.org.
2. Go to the project, then **Manage** > **Publishing**. For a package that
   does not exist on PyPI yet, use
   https://pypi.org/manage/account/publishing/ to add a **pending** publisher
   instead, which claims the name on first publish.
3. Under **Add a new publisher**, choose **GitHub**, and fill in:

   | Field | Value |
   |---|---|
   | Owner | `Ramseyxlil` |
   | Repository name | `aaep` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

4. **Add**.

The packages:

```
aaep-conformance
aaep-tools
aaep-minimal-producer
aaep-langchain-producer
aaep-anthropic-sdk-producer
aaep-maf-producer
aaep-cli-debug
aaep-mcp-bridge
aaep-otel-bridge
aaep-ext-medical-hipaa
aaep-ext-african-languages
```

All 11 are already published, so each has a **Manage** page.

`aaep-narrator-bridge` is published but is **not** in the release workflow's
matrix, because it is at 0.1.0 while everything else is at 1.0.x and the
workflow refuses to release a tag whose version does not match every package.
Either bring it to the common version or keep releasing it by hand.

Then, in the repository:

1. **Settings** > **Environments** > **New environment** > name it `pypi`.
2. Optionally add yourself as a **required reviewer**, which makes every
   publish pause for a manual approval. Worth it for the first release.

### Verifying a release afterwards

```bash
# Build provenance
gh attestation verify aaep_conformance-1.0.0-py3-none-any.whl --repo Ramseyxlil/aaep

# Sigstore signature
cosign verify-blob \
  --certificate aaep_conformance-1.0.0-py3-none-any.whl.sigstore.json \
  --certificate-identity-regexp 'https://github.com/Ramseyxlil/aaep/.github/workflows/release.yml@.*' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  aaep_conformance-1.0.0-py3-none-any.whl
```

---

## 7. npm publishing

The two npm packages publish with `--provenance`, which needs a token with
publish rights.

1. On npmjs.com: **Access Tokens** > **Generate New Token** > **Granular
   Access Token**.
2. Scope it to the `@aaep` scope, with **Read and write**.
3. Set an expiry you will actually remember to rotate. 90 days is reasonable.
4. In the repository: **Settings** > **Secrets and variables** > **Actions** >
   **New repository secret**, named `NPM_TOKEN`.

Unlike PyPI, npm provenance still needs a token for the publish itself; the
provenance attestation comes from the workflow's OIDC identity.

---

## 8. Scorecard read token (optional)

OpenSSF Scorecard cannot read branch protection settings with the default
`GITHUB_TOKEN`, so the **Branch-Protection** check reports as inconclusive
rather than scoring. To fix that:

1. **Settings** (account) > **Developer settings** > **Personal access
   tokens** > **Fine-grained tokens** > **Generate new token**.
2. Repository access: **Only select repositories** > `aaep`.
3. Permissions: **Administration: Read-only**. Nothing else.
4. In the repository: **Settings** > **Secrets and variables** > **Actions** >
   **New repository secret**, named `SCORECARD_READ_TOKEN`.

The workflow already reads that secret and works without it, so this is purely
about getting one more check scored.

---

## 9. Register at bestpractices.dev

1. Go to https://www.bestpractices.dev/en/projects/new.
2. Sign in with GitHub.
3. Enter the repository URL: `https://github.com/Ramseyxlil/aaep`.
4. Work through the criteria.

Draft answers for every passing-level criterion are in
[`BEST_PRACTICES_ANSWERS.md`](BEST_PRACTICES_ANSWERS.md), written against what
the repository actually contains. Read them rather than pasting them blind:
a few depend on steps in this file being done first, and those are marked.

Once you have a badge, add it to the README next to the Scorecard badge.

---

## 10. Verify the deploy serves `.well-known/`

`https://aaep-protocol.org/.well-known/security.txt` and
`.well-known/funding-manifest-urls` returned **404** in production while the
build produced both. **The cause has been found and fixed in the workflow**, so
this section is a verification step rather than an investigation.

The cause was `actions/upload-pages-artifact`. It defaults
`include-hidden-files` to `false`, and when false it adds `--exclude=.[^/]*` to
the tar it builds, which drops every dot-prefixed entry from the artifact. So
`.well-known/` and `.nojekyll` were removed from each deploy after a successful
build, with no error anywhere. That is why root `funding.json` was served while
`.well-known/funding-manifest-urls`, added in the same commit, was not.

`publish-website.yml` now sets `include-hidden-files: true`, checks the files
exist in `website/dist` before upload, and has a `verify-artifact` job that
unpacks the artifact and fails the run if the three dot-prefixed entries are
absent. The deploy job waits on that check.

After the next deploy:

```bash
scripts/check-live-site
```

All three should return 200. If `.well-known/` is still 404:

1. Open the `Verify the artifact contains .well-known` job in the run. It
   prints the full archive listing.
2. **Settings** > **Pages** > confirm the source is **GitHub Actions**, not
   **Deploy from a branch**.
3. Confirm the custom domain and its HTTPS certificate are still valid on the
   same page.

---

## If a security issue gets posted publicly

It will happen. Someone reports a real vulnerability in a public issue, a
discussion, or a pull request, usually meaning well.

**Act in this order. The first two steps are time-sensitive.**

1. **Limit the exposure.** On the issue, use **Hide** on the comment
   containing the detail, choosing **Sensitive information**, which collapses
   it behind a click rather than deleting it. Then **Lock conversation** so
   nobody adds more detail while you work.

   Prefer hiding and locking over deleting. Deleting destroys the report, can
   lose the reporter's contribution record, and tends to read as a cover-up.
   Delete only if a working exploit or real credentials are in the text.

2. **Thank the reporter, in public, straight away.** They did the right thing
   by the wrong route, and the public thread is where everyone watching learns
   which route is right. Something like:

   > Thank you for finding and reporting this. Moving it somewhere private so
   > it can be fixed before it is public: please open a report at
   > https://github.com/Ramseyxlil/aaep/security/advisories/new and I will
   > continue there. You will be credited in the advisory. Locking this thread
   > for now; nothing about the report is being dismissed.

   Do not scold them. A reporter treated badly in public is the last one who
   reports anything.

3. **Move it to a private advisory.** **Security** > **Advisories** > **New
   draft security advisory**. Add the reporter as a collaborator on it so they
   can see progress and are credited. Copy across only what is already public;
   ask them to add the rest there.

4. **Say nothing more in public.** No "the fix is in progress", no patch
   discussion, no commit message explaining what was wrong, no partial fix
   merged quietly. Each of those tells an attacker where to look while most
   users are still unpatched.

5. **Assume the clock started when it was posted, not when you saw it.** The
   90-day coordinated disclosure window in `SECURITY.md` is now shorter in
   practice, because the issue is already partly public. Prioritise the fix
   accordingly and say so in the advisory.

6. **Afterwards**, publish the advisory as normal, credit the reporter in both
   the advisory and `CHANGELOG.md`, and reopen the original issue with a link
   to the advisory so the thread resolves rather than dangling.

What to check once the dust settles: whether the reporter could have found the
private channel. If `SECURITY.md` was hard to find, or Private Vulnerability
Reporting was off, fix that first. Section 1 of this file covers it.
