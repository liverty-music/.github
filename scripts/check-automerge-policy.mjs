// Evaluate the organization's Renovate rules against a fixed set of
// dependencies and assert what each one is allowed to do.
//
// This exists because the rules are written against SHAPES — a manager, a
// depType, an update type — while the decisions they encode are about
// PACKAGES. `vite-plugin-pwa` is the case that motivated it: a rule naming
// `devDependencies` swept in a package an exclusion list had named as
// forbidden, and nothing failed, because "no pull request merged itself yet"
// and "no pull request can merge itself" look identical until one does.
//
// Run it before merging a change to `renovate-config.json` or to any
// repository's `renovate.json`:
//
//   node scripts/check-automerge-policy.mjs [path-to-checkout-root]
//
// The root defaults to the parent of this repository's directory and must
// contain the five repositories side by side. Renovate must be installed
// (`npx --package renovate -- node scripts/check-automerge-policy.mjs` works).
//
// It checks `rebaseWhen` against the same verdicts: a pull request that merges
// itself must keep up with its base branch (`behind-base-branch`), because the
// rulesets require branches to be up to date, and every other pull request
// must not (`conflicted`), because each rebase re-runs the whole CI for a
// pull request that waits for a person. A repository rule that turns
// `automerge` off does not undo the `rebaseWhen` the organization's rule set
// for it, so the two have to be changed together and this check says when
// they are not.
//
// It also checks the kill switch documented in renovate-runbook.md still
// zeroes every automerge, which is the property that makes the rollback in
// that runbook a rollback rather than a no-op.

import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'

const require = createRequire(import.meta.url)
const here = path.dirname(fileURLToPath(import.meta.url))
const root = process.argv[2] ?? path.resolve(here, '..', '..')

const renovateEntry = pathToFileURL(
  require.resolve('renovate/dist/util/package-rules/index.js'),
).href
const { applyPackageRules } = await import(renovateEntry)

const read = (p) => JSON.parse(fs.readFileSync(p, 'utf8'))
const preset = read(path.join(root, '.github', 'renovate-config.json'))

// The kill switch from renovate-runbook.md. A packageRule with no matchers is
// rejected by renovate-config-validator, so the first rule matches on `**`,
// which matches bare names as well as slashed ones. Lock file maintenance has
// no package name for `**` to match, so it needs the second rule.
const KILL_SWITCH = [
  {
    description: 'EMERGENCY: stop all unattended merges. See renovate-runbook.md.',
    matchPackageNames: ['**'],
    automerge: false,
  },
  {
    description: 'EMERGENCY: stop lock file maintenance automerge. See renovate-runbook.md.',
    matchUpdateTypes: ['lockFileMaintenance'],
    automerge: false,
  },
]

// depName, and every field a rule in this organization matches on.
const dep = (repo, depName, extra) => ({ repo, depName, packageName: depName, ...extra })
const npm = { datasource: 'npm', manager: 'npm' }
// frontend installs with Bun, so Renovate reads its package.json with the `bun`
// manager, not `npm`. A case has to name the manager Renovate really uses, or it
// passes while the real dependency falls outside the rules.
const bun = { datasource: 'npm', manager: 'bun' }
const gomod = { datasource: 'go', manager: 'gomod', depType: 'require' }

// `expect` is what the dependency is allowed to do, and each entry names the
// decision it encodes. 'disabled' means Renovate must not propose it at all.
const CASES = [
  [dep('frontend', 'vite-plugin-pwa', { ...bun, depType: 'devDependencies', updateType: 'minor' }),
    'automerge', 'install prompt and caching are covered in CI; the hold was lifted in frontend#817'],
  [dep('frontend', '@playwright/test', { ...bun, depType: 'devDependencies', updateType: 'minor' }),
    'human', 'invalidates committed screenshot baselines Renovate cannot regenerate'],
  [dep('frontend', 'mcr.microsoft.com/playwright',
    { datasource: 'docker', manager: 'github-actions', updateType: 'minor' }),
    'disabled', 'the custom manager moves this tag with @playwright/test; a second path would split them'],
  [dep('frontend', 'fflate', { ...bun, depType: 'overrides', updateType: 'minor' }),
    'human', 'an override is resolved by removal as often as by upgrade'],
  [dep('frontend', 'posthog-js', { ...bun, depType: 'dependencies', updateType: 'major' }),
    'human', 'no major update automerges'],
  [dep('frontend', 'workbox-precaching', { ...bun, depType: 'devDependencies', updateType: 'minor' }),
    'automerge', 'the pwa Playwright project covers what a workbox upgrade breaks'],
  [dep('frontend', 'workbox-background-sync', { ...bun, depType: 'dependencies', updateType: 'minor' }),
    'automerge', 'same family as workbox-precaching, different depType — both must agree'],
  [dep('frontend', 'aurelia', { ...bun, depType: 'dependencies', updateType: 'minor' }),
    'automerge', 'app-shell tests repaired in task 2.8 (design D17)'],
  [dep('frontend', '@fontsource/anton', { ...bun, depType: 'dependencies', updateType: 'patch' }),
    'automerge', 'a runtime patch merges itself whichever tool installs it (frontend#1275 waited for a person)'],
  [dep('cloud-provisioning', '@google-cloud/pubsub', { ...npm, depType: 'dependencies', updateType: 'minor' }),
    'automerge', 'the npm manager stays covered beside bun'],
  [dep('cloud-provisioning', '@pulumi/gcp', { ...npm, depType: 'dependencies', updateType: 'minor' }),
    'human', 'needs a pulumi preview a reviewer runs themselves (design D6)'],
  [dep('cloud-provisioning', 'asia-northeast2-docker.pkg.dev/liverty-music-prod/backend/api',
    { datasource: 'docker', manager: 'kustomize', updateType: 'minor' }),
    'disabled', 'changing a newTag is a deployment; bump-prod-pin.yml owns these (design D7)'],
  [dep('cloud-provisioning', 'postgres', { datasource: 'docker', manager: 'kubernetes', currentValue: '18.0', updateType: 'minor' }),
    'human', 'no rule automerges a Docker image in a manifest; it waits for a person'],
  [dep('backend', 'postgres', { datasource: 'docker', manager: 'kubernetes', currentValue: '18', updateType: 'digest' }),
    'automerge', 'an Atlas scratch database image moves with the CI and compose digest in one pull request'],
  [dep('cloud-provisioning', 'external-secrets', { datasource: 'helm', manager: 'kustomize', depType: 'HelmChart', updateType: 'minor' }),
    'automerge', 'stage 3: a chart minor deploys through ArgoCD, accepted while there are no users'],
  [dep('cloud-provisioning', 'argo-cd', { datasource: 'docker', manager: 'kustomize', depType: 'HelmChart', updateType: 'patch' }),
    'automerge', 'an OCI chart resolves through the docker datasource and must match the same rule'],
  [dep('cloud-provisioning', 'reloader', { datasource: 'helm', manager: 'kustomize', depType: 'HelmChart', updateType: 'major' }),
    'human', 'no major update automerges'],
  [{ repo: 'frontend', manager: 'bun', updateType: 'lockFileMaintenance' },
    'automerge', 'CI Success gates a lock refresh like any other update'],
  [{ repo: 'cloud-provisioning', manager: 'npm', updateType: 'lockFileMaintenance' },
    'human', 'a lock refresh would move the ranged Pulumi providers past their preview gate'],
  [dep('backend', 'google.golang.org/genproto', { ...gomod, updateType: 'digest' }),
    'automerge', 'a pseudo-version commit move passes the same go build/test gate'],
  [dep('backend', 'go', { datasource: 'golang-version', manager: 'gomod', depType: 'toolchain', updateType: 'patch' }),
    'automerge', 'a Go patch release (task 10.5)'],
  [dep('backend', 'go', { datasource: 'golang-version', manager: 'gomod', depType: 'golang', updateType: 'minor' }),
    'human', 'Renovate calls 1.27 -> 1.28 a minor; Go calls it a language release'],
  [dep('backend', 'go.opentelemetry.io/otel', { ...gomod, updateType: 'minor' }),
    'automerge', 'go build, go test and golangci-lint all gate the merge'],
  [dep('backend', 'buf.build/gen/go/liverty-music/schema/protocolbuffers/go', { ...gomod, updateType: 'minor' }),
    'disabled', 'advances with its OpenSpec change and that change code migration'],
  [dep('specification', 'actions/checkout', { datasource: 'github-tags', manager: 'github-actions', updateType: 'patch' }),
    'automerge', 'stage 1 (task 10.3)'],
  [dep('.github', 'actions/checkout', { datasource: 'github-tags', manager: 'github-actions', updateType: 'patch' }),
    'human', 'this repository has no CI and no branch protection (design D11)'],
]

const rulesFor = (repo) => [
  // mergeChildConfig concatenates mergeable arrays parent-then-child, and
  // applyPackageRules applies each match over the last — so a repository's own
  // rules are evaluated after the preset's and win. Several exclusions above
  // depend on that and would be silently lost if it stopped being true.
  ...(preset.packageRules ?? []),
  ...(read(path.join(root, repo, 'renovate.json')).packageRules ?? []),
]

const verdict = async (c, withKillSwitch) => {
  const rules = rulesFor(c.repo)
  const resolved = await applyPackageRules({
    ...c,
    repository: `liverty-music/${c.repo}`,
    automerge: false,
    rebaseWhen: preset.rebaseWhen,
    packageRules: withKillSwitch ? [...rules, ...KILL_SWITCH] : rules,
  })
  if (resolved.enabled === false) return { kind: 'disabled' }
  return {
    kind: resolved.automerge === true ? 'automerge' : 'human',
    rebaseWhen: resolved.rebaseWhen,
  }
}

const failures = []
for (const [c, expected, why] of CASES) {
  const { kind: got, rebaseWhen } = await verdict(c, false)
  const line = `${c.repo.padEnd(19)} ${String(c.depName ?? '(lock file)').slice(0, 55).padEnd(56)} ${String(c.updateType).padEnd(6)}`
  if (got !== expected) {
    console.log(`  FAIL ${line} expected ${expected}, got ${got}`)
    failures.push(`${c.repo}/${c.depName} (${c.updateType}): expected ${expected}, got ${got} — ${why}`)
    continue
  }
  // Only a pull request that is proposed has a branch to rebase.
  const wantRebase = expected === 'automerge' ? 'behind-base-branch' : expected === 'human' ? 'conflicted' : undefined
  if (wantRebase && rebaseWhen !== wantRebase) {
    console.log(`  FAIL ${line} ${got}, rebaseWhen ${rebaseWhen} instead of ${wantRebase}`)
    failures.push(`${c.repo}/${c.depName} (${c.updateType}): ${got} needs rebaseWhen ${wantRebase}, got ${rebaseWhen}`)
    continue
  }
  console.log(`  ok   ${line} ${got}${wantRebase ? `, ${wantRebase}` : ''}`)
}

// A dependency that is `disabled` is not proposed at all, so the kill switch
// has nothing to say about it; everything else must land on `human`.
for (const [c, expected] of CASES) {
  if (expected === 'disabled') continue
  const { kind: got } = await verdict(c, true)
  if (got !== 'human') {
    failures.push(`kill switch did not stop ${c.repo}/${c.depName} (${c.updateType}): got ${got}`)
  }
}

if (failures.length > 0) {
  console.error(`\n${failures.length} policy expectation(s) violated:`)
  for (const f of failures) console.error(`  - ${f}`)
  process.exit(1)
}
console.log(`\n${CASES.length} policy expectations hold, and the kill switch zeroes every one of them.`)
