# Renovate — the parts that still need a person

Most updates merge themselves. This lists the ones that do not, and what to do
about each. Policy lives in [`renovate-config.json`](renovate-config.json) and
in each repository's `renovate.json`.

If you are here because a pull request is red or stuck, find it below before
overriding anything — each of these is deliberate.

---

## A `@playwright/test` bump is red

**Why:** a Playwright upgrade changes how Chromium renders, so the committed
`toMatchScreenshot` baselines no longer match. Renovate cannot regenerate them.
This PR is excluded from automerge for exactly this reason.

**What to do** — regenerate the baselines *inside the pinned container*, so the
renderer matches the one CI validates with. The command is in the `visual-baselines`
skill of the frontend repository (`.claude/skills/visual-baselines/SKILL.md`), which
is its only home; run it with the Playwright version the PR proposes. Renovate has
already moved that version in `package.json`, the CI image `Dockerfile` and the
commands written in the docs, so take it from the PR.

Two things the PR cannot show you:

- Run every Storybook project that owns baselines, not only `storybook`:
  `storybook-ja` compares the stories tagged `japanese` with baselines of its own
  (`<name>-ja`). With only `storybook` regenerated, the CI job fails on those.
- A Vitest major can change the screenshots too, apart from the browser: Vitest 5
  stopped scaling the tester frame, so every baseline became 1.25 times wider
  (frontend#1277, 2026-12-15).

Then review the PNG diffs in the PR. **Look at them.** A rendering change that
is not explained by the upgrade is the finding; adopting the new baselines
without looking converts a regression test into a rubber stamp.

---

## A Pulumi preview reports resource changes

**Why:** infrastructure provider updates are never automerged, and the preview
does not run on dependency PRs at all — producing one means executing the
proposed package against production credentials before anyone has read it.

**What to do:** obtain the preview yourself, on the Renovate branch, for both
stacks.

```bash
cd cloud-provisioning
export GOOGLE_CLOUD_QUOTA_PROJECT=liverty-music-prod USER_PROJECT_OVERRIDE=true GOOGLE_BILLING_PROJECT=liverty-music-prod
pulumi preview -s prod --diff --refresh --run-program
pulumi preview -s dev --diff --refresh --run-program
```

`--refresh --run-program` is not optional: without them a provider bump shows
false diffs, and the provider's own upgrade guides assume both. The `export`
line names the project billed for API quota: with a personal login, Cloud
Quotas refuses the refresh of the quota preferences (403) without it.

For a major provider version, run the `provider-upgrade` skill of the `pulumi`
plugin instead (cloud-provisioning enables it in `.claude/settings.json`). It
checks state and code against that version's breaking changes, runs the
previews above and classifies every diff. Post its Upgrade Summary as a comment
on the Renovate pull request rather than opening a new one.

Read the resource summary. Replacements and deletions are the ones that matter;
`~ update` on a monitoring dashboard is not the same event as `-` on a Cloud SQL
instance. If anything would be replaced or deleted, do not merge — work out why
a provider bump wants to do that first.

**A preview of `main` is not empty.** These resources show as `~ update` on
every preview, including one taken right after a successful `pulumi up`:

| Stack | Resource | Field | Why it never settles |
|---|---|---|---|
| prod | `pannpers` (`zitadel:HumanUser`) | `firstName`, `preferredLanguage` | The admin Google IdP has `isAutoUpdate: true`, so each sign-in overwrites the profile with the Google account's |
| prod | `liverty-music-oidc-settings` (`zitadel:DefaultOidcSettings`) | `accessTokenLifetime` | The program writes `0h30m0s`; Zitadel returns `30m0s` |
| prod | `instance-default-login-policy` (`zitadel:DefaultLoginPolicy`) | `multiFactors`, `secondFactors` | Zitadel keeps factors the program does not declare |
| prod | `specification` (`github:Repository`) | `template` | GitHub uses `template` at creation only and never returns it |
| prod | `github-provider` and the four `github-provider-<repository>-prod` providers (`pulumi:providers:github`) | `token` (`- token: [secret]`) | Pulumi Cloud Deployments sets `GITHUB_TOKEN` (a short-lived installation token of the Pulumi GitHub App) in every deployment, and the provider records it as its `token` input, so the state holds a different value after each `pulumi up`. A local shell has no `GITHUB_TOKEN`, so the program's input is empty and the preview shows the removal. The token is not used: with `appAuth` set the provider authenticates as `liverty-music-pulumi` and reads `token` only when `appAuth` is absent. Not a provider upgrade |

Measured on 2026-10-12: prod `pulumi up` (version 260) succeeded, and a
`--refresh --run-program` preview minutes later listed exactly these, with dev
showing only its `deployment-settings-dev` row. The two resources this section
named before (`organizer-media-backend-bucket`, `dashboard-zitadel-observability`)
no longer appear.

Measured again on 2026-12-01 (prod `pulumi up`, version 313, then a local `--refresh --run-program` preview of `main`): 583 unchanged and 10 updates: the rows above (the provider row counts five) and `deployment-settings-prod`.

Measured on 2026-12-16 (a local `--refresh --run-program` preview of `main` at
`caa13c26`): 634 unchanged and 9 updates, exactly the rows above (the provider
row counts five).

The first preview of that day listed a tenth: `vulnerabilityAlerts: false =>
true` on `cloud-provisioning` and `specification`. Dependabot alerts had been
switched off on those two repositories outside Pulumi, while the stack's state
still said `true`. A plain `pulumi up` (a Pulumi Cloud deployment) does not read
the live setting, so it saw no difference and did nothing; only a preview with
`--refresh` showed the drift. It was fixed with `gh api -X PUT
repos/liverty-music/<repo>/vulnerability-alerts` (204 afterwards), after which
the preview listed only the nine rows. Who switched the alerts off is not
known. A row beyond this table is drift to explain, not part of the baseline.

Since `@pulumi/pulumiservice` 1.10.1 (cloud-provisioning#841, 2026-12-07) the
`deployment-settings-<stack>` row that this table used to hold no longer shows
a diff.

Compare a pull request's preview against this baseline rather than against an
empty one, and treat anything beyond it as attributable to the pull request. If
the baseline itself changes, take a preview of `main` before blaming the pull
request, and update this table.

That is a workaround, not a resolution. A reviewer who learns to read these
updates as normal is being trained out of the signal this whole control
depends on; the right fix is to make each row converge.

**Never** widen the Pulumi Cloud trigger `paths` to make previews run on
dependency PRs. That is the exposure the exclusion exists to prevent; see the
comment in `cloud-provisioning/src/pulumi-cloud/deployment-settings.ts`.

---

## An update is being held by the release-age delay

**Why:** an ordinary update is proposed only after it has been published for 3
days, which gives registries and scanners time to pull a compromised release.
The dashboard lists it under "Pending Status Checks".

**A security update does not wait.** When Dependabot alerts report a vulnerable
npm package, Go module or Action, Renovate opens the pull request at once: it
skips the schedule, the concurrency limits and the delay. Dependabot alerts do
**not** cover container images and Helm charts, so a security fix of Zitadel or
Argo CD arrives as an ordinary update, three days after its release at the
earliest.

**What to do** when a fix under "Pending Status Checks" cannot wait: tick its
checkbox on the dependency dashboard, which creates the pull request now, or
apply the fix by hand in a normal reviewed pull request.

**Do not** lower `minimumReleaseAge` or add an exemption to get one update
through. An exemption is a standing change to the policy made under time
pressure, and it will outlive the incident.

**When an update stays there for more than 3 days,** its registry gives no
publish date, so its age never counts. Docker Hub is the only container registry
that gives one. For a project that publishes GitHub releases with the same
version, add a rule with `overrideDatasource: github-releases` next to the first
four in [`renovate-config.json`](renovate-config.json). Without such a rule, an
image from another registry is proposed at once and a person merges it.

---

## A Terraform provider SDK in `Pulumi.yaml` needs updating

**Why:** `cloud-provisioning/sdks/posthog` and `sdks/stripe` are generated from
Terraform providers. Renovate raises the versions in `Pulumi.yaml` (group
`terraform-provider sdks`) but cannot run the generator, and CI does not notice
that the SDK is still the old one.

**What to do** on the Renovate branch, for each provider the pull request
changes (`<bridge>` is the `version:` of its entry in `Pulumi.yaml`):

```bash
cd cloud-provisioning
pulumi package add terraform-provider@<bridge> PostHog/posthog <version>
pulumi package add terraform-provider@<bridge> stripe/stripe <version>
pulumi preview -s prod --diff
```

Commit the regenerated `sdks/` with the pull request, and read the preview as
described in "A Pulumi preview reports resource changes" above. Pulumi Cloud
does not preview these pull requests, for the reason given there.

---

## A BSR-generated Go module needs updating

**Why:** same root cause as `buf.lock` below, different symptom. The
`buf.build/gen/go/**` modules are ordinary `gomod` entries, so Renovate *reads*
them — but their version format defeats the lookup.
`v1.20.0-20260826021924-0ff29b2b0335.1` resembles a Go pseudo-version, so
Renovate splits the embedded commit out as a digest and then cannot resolve a
new one, the module being generated output with no repository behind it.

They are disabled rather than left failing, because an axis that looks
automated while proposing nothing is indistinguishable from one that is up to
date.

`liverty-music/schema/*` is a different case and needs nothing here — it is
advanced by the OpenSpec change that alters the schema, together with the code
migration, and `backend` and `frontend` must land on the same build.

**What to do** for `pocketsign/apis/*`, periodically:

```bash
cd backend
go get buf.build/gen/go/pocketsign/apis/connectrpc/go@latest
go get buf.build/gen/go/pocketsign/apis/protocolbuffers/go@latest
go mod tidy
make check
```

This is a third-party schema on someone else's cadence, so falling behind is
the risk here, not the safeguard. Both modules stay on the dependency dashboard
as disabled-with-an-update-available, so the dashboard is where you notice.

> If Renovate ever gains Buf Schema Registry support, re-enable `pocketsign`
> and leave `liverty-music/schema` excluded. The two are disabled for opposite
> reasons — one because automating it does not work, the other because
> automating it would be wrong.

---

## `buf.lock` needs updating

**Why:** one of two axes with no automation, both rooted in the Buf Schema
Registry (the other is above). Renovate ships no BSR manager or datasource, and
`buf.lock` records
registry commit identifiers rather than versions, so no generic mechanism
applies either. Nothing will raise a PR and nothing will appear on the
dashboard.

Its contents are third-party modules — `bufbuild/protovalidate`,
`googleapis/googleapis` — so falling behind is the risk here, not the safeguard.

**What to do**, periodically (a good moment is when you are in the repo anyway):

```bash
cd specification
buf dep update
buf lint && buf breaking --against '.git#branch=main'
```

Commit the `buf.lock` change as an ordinary reviewed PR.

---

## A schema SDK shows on the dashboard as "disabled, update available"

**Why:** `buf.build/gen/go/liverty-music/schema/*` and
`@buf/liverty-music_schema.*` are disabled on purpose, with `enabled: false`
rather than `ignoreDeps` precisely so they stay visible. Seeing one here is the
feature working: it means a schema release exists that its consumers have not
adopted.

**What to do:** do NOT bump it from the dashboard. These advance as part of the
OpenSpec change that alters the schema, together with the code migration that
change requires — `backend` and `frontend` are meant to sit on the same build,
and bumping them independently opens a skew window with the migration undone.

Treat the dashboard entry as a prompt to ask whether that OpenSpec change
stalled.

`buf.build/gen/go/pocketsign/apis/*` also appears there, and is a DIFFERENT
case: it is disabled because Renovate cannot read the BSR version format, not
because it should not be bumped. Seeing it here IS the prompt to bump it — see
"A BSR-generated Go module needs updating" above.

---

## A pull request that waits for a person is behind `main`

**Why:** Renovate rebases a pull request onto `main` only when it merges itself
(`rebaseWhen: behind-base-branch` on the rules that turn `automerge` on) or when
it conflicts (`conflicted`, the default). A pull request that waits for you — a
Pulumi provider group, a lock file refresh, a Playwright bump, a Zitadel server
upgrade, a major — is left alone, because every rebase re-runs its whole CI and
a private repository is billed for those minutes. The rulesets require branches
to be up to date, so GitHub shows such a pull request as behind `main` and
blocks the merge.

**What to do:** press **Update branch** on the pull request, wait for CI once,
then merge. Renovate does not mind a branch it did not rebase itself, because
it only rebases when it has to.

**If you add a rule that turns `automerge` off** for something an earlier
automerge rule matches (a group you review by hand, for instance), set
`"rebaseWhen": "conflicted"` on it too. The earlier rule's `behind-base-branch`
survives otherwise and the pull request is rebased after every push to `main`.
`scripts/check-automerge-policy.mjs` fails when a dependency it lists ends up
with the wrong pair. The kill switch below turns `automerge` off but leaves
`rebaseWhen`, so while it is in place the pull requests it stops keep being
rebased; that is temporary and harmless.

---

## Turning automerge off in a hurry

One commit, appending these two rules to the END of `packageRules` in
[`renovate-config.json`](renovate-config.json):

```json
{
  "description": "EMERGENCY: stop all unattended merges. Remove to restore.",
  "matchPackageNames": ["**"],
  "automerge": false
},
{
  "description": "EMERGENCY: stop lock file maintenance automerge. Remove to restore.",
  "matchUpdateTypes": ["lockFileMaintenance"],
  "automerge": false
}
```

The second rule is not redundant. Lock file maintenance has no package name,
so `matchPackageNames: ["**"]` never matches it, and with the first rule alone
an automerging lock refresh would keep merging.

It is inherited by every repository, so this stops unattended merges everywhere
at once. PR creation keeps running, so nothing is lost — updates simply queue
for a human. Remove the rules to restore.

**Two details decide whether this works, and both are easy to get wrong.**

*It must go at the end.* Renovate applies `packageRules` in array order and each
match overwrites the last, so a rule only overrides what precedes it. Appended,
it follows every rule in the preset that turns `automerge` on. It does not follow
a repository's own rules, which Renovate applies after the preset's. That is why
a repository's `renovate.json` may only turn `automerge` off: a rule there that
turned it on would keep merging with the switch in place. Put such a rule in the
preset, with `matchRepositories` when it is for one repository. The check below
fails when a repository holds one.

*Editing the top-level `"automerge": false` does nothing.* That key is already
`false`; automerge is granted by `packageRules` that override it per group, and
setting a value to what it already is changes nothing. This runbook said to do
exactly that until task 10.7 checked it — the kill switch was a no-op for as
long as it was documented, and nobody would have found out until they pulled it.

**Verify it, rather than trusting either this page or the diff:**

```bash
cd .github
npx --package renovate -- node scripts/check-automerge-policy.mjs
```

The script evaluates the real rules through Renovate's own `applyPackageRules`
and asserts what each of a set of representative dependencies is allowed to do —
including that the kill switch above reduces every one of them to `human`. Run
it before merging any change to `renovate-config.json` or to a repository's
`renovate.json`.

It is worth running for ordinary policy changes too, not just emergencies. The
rules are written against shapes — a manager, a `depType`, an update type —
while the decisions they encode are about packages, and the two drift apart
quietly. `vite-plugin-pwa` is the case that motivated the script: a rule naming
`devDependencies` enabled automerge on a package an exclusion list had
explicitly named as forbidden. Nothing failed. Nothing could fail, because "no
pull request has merged itself yet" and "no pull request can merge itself" look
identical right up until one does.
