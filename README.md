# Multi-Agent Governor

<p align="center">
  <img src="assets/logo.jpg" width="600" alt="Multi-Agent Governor: a smiling robot inside a gear, with the tagline 7-Gate Copilot">
</p>

[![CI](https://github.com/monk-eee/multi-agent-governor/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/monk-eee/multi-agent-governor/actions/workflows/ci.yml)
[![Release build](https://github.com/monk-eee/multi-agent-governor/actions/workflows/release.yml/badge.svg?event=push)](https://github.com/monk-eee/multi-agent-governor/actions/workflows/release.yml)
[![Release version](https://img.shields.io/github/v/release/monk-eee/multi-agent-governor)](https://github.com/monk-eee/multi-agent-governor/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Multi-Agent Governor shows what coding agents are changing in separate Git worktrees. If two agents edit the same file, the report names the file and both branches. An overlap doesn't necessarily mean there's a conflict, but it tells you which changes to review together.

You can read the report yourself or ask the [Copilot agent](agents/multi-agent-governor.agent.md) to coordinate reviews and merges. The [skill](skills/multi-agent-governor/SKILL.md) describes how it uses the report. The audit itself doesn't merge pull requests or delete branches; the coordinator can do those things with your authorization.

## Quick start

### Install

The installer and audit are tested on [Linux and Windows](.github/workflows/ci.yml) before each release, and on [macOS](.github/workflows/macos.yml) when a hosted Mac is available. The audit needs Git and Python 3.10 or later and uses only the standard library. Download the wheel from [GitHub Releases](https://github.com/monk-eee/multi-agent-governor/releases) and [verify its checksum](docs/releases.md#verify-a-download). For v0.6.0, run:

```sh
uvx --from ./multi_agent_governor-0.6.0-py3-none-any.whl multi-agent-governor-install
```

This copies the skill, agent, and license into `~/.copilot/`. Use `--target` to choose another directory or `--uninstall` to remove the installed files. The package isn't published to PyPI.

From a clone, use the project environment instead:

```sh
uv sync --locked
uv run --locked python install.py
```

Add `--symlink` to the installer command if you want your edits in the clone to show up in Copilot. If you use Poetry, follow the [developer guide](DEVELOPER.md).

Copy installs don't update when the clone changes. Rerun the installer after updating, then start a new coordinator chat to load the updated skill and agent.

### Set up the agents

You can run the audit on one checkout without Copilot. To coordinate multiple workers:

1. Give each worker a task and a named branch in a separate Git worktree **from the same clone**. For example, from the checkout you'll use for the coordinator:

   ```sh
   git fetch origin
   git worktree add --no-track -b docs/guide ../worker-docs origin/main
   git worktree add --no-track -b fix/installer ../worker-installer origin/main
   git worktree list
   ```

2. Open one worker in `../worker-docs` and the other in `../worker-installer`. They can use different models. Check that `git worktree list` shows both branches and that the coordinator can read both folders. Two chats sharing one folder look like one set of edits. A separate clone won't appear, even if it points to the same remote.
3. Open a separate Copilot chat with the `multi-agent-governor` agent. To know who is finished or blocked, it needs to be able to list and read the worker sessions. If your host doesn't expose those sessions, you can still read the Git report and relay instructions yourself. The coordinator asks before messaging workers unless you've already given it permission for the session.

### Run an audit

Start in a repository you trust. Its `.github/governor.json` can define `extra_checks` that run commands with your permissions, even with `--skip-forge`. See [Security](SECURITY.md) for details.

To check the current repository without looking up pull requests, issues, or CI runs:

```sh
uv run ~/.copilot/skills/multi-agent-governor/scripts/audit_governance.py --repo . --skip-forge
```

No GitHub or Azure DevOps login is needed for the local checks. To include PRs, issues, and CI, leave out `--skip-forge` and sign in with `gh` for GitHub or `az` with the Azure DevOps extension. Your account needs read access to that data. Add `--json` for machine-readable output.

The base branch defaults to `main`. Use `--base develop`, for example, if that's where you merge. The audit doesn't fetch: it uses the last-fetched `origin/<base>` if available, otherwise the local base branch. Run `git fetch origin` first, or the number of commits each worker is behind can be wrong. Since v0.6.0, the audit checks this for you and warns if the base branch has moved.

The **overlap check** sees saved, uncommitted edits; workers don't have to commit or push first. The **merge check** compares each worker's committed branch with the base. A clean result doesn't tell you whether two workers' branches will merge with each other or whether their code passes tests.

In the coordinator chat, ask which branches to review together or which to merge first. Say `next cycle` to run the audit again. Since v0.6.0, the reply always has the same five sections: agents, gates, merges, actions taken, and what needs you. To see that layout yourself, add `--cycle-report` to the command.

### Keep workers on the latest base

A worker that starts from an old `main` can redo work that has already merged or run into conflicts later. The coordinator asks each worker to sync before it starts or resumes, but it can't do that for chats you start yourself. To cover those, add this to the `AGENTS.md` in your repository, changing `main` if you use another base branch:

```markdown
- Before you start or resume work, run `git fetch origin --prune`. Branch new work from `origin/main`, not local `main`. On an existing branch, commit your own work, then run `git merge origin/main` before editing. If the branch's PR has already merged, start a new branch. If you can't fetch or resolve a conflict, stop and say so.
```

### Authorize ongoing coordination

For audit-and-execute cycles, give the coordinator standing permission with a bounded scope, for example:

> In this repository, on every next cycle, merge audited PRs once required checks, reviews, evidence, and prerequisites pass; arrange branch updates with their owners; clean up verified merged branches and inactive clean worktrees; and dispatch workers onto already approved tasks. Do not publish releases or expand scope.

That permission carries across follow-up cycles; you don't need to repeat "merge and dispatch." The coordinator must verify actual merges and report exact blockers for PRs it leaves open, rather than only listing them as ready. It still needs working forge/session tools and your account's permissions. Say `audit only` to suspend actions for a request or explicitly revoke standing permission to stop future execution. Without action permission, an audit remains read-only.

### Verify a project-specific CI rule (optional)

Starting with v0.3.0, you can require a named CI step as proof of a repository rule. No CI evidence rules are enabled by default.

1. Describe the rule and what would prove it in `.github/governor.md`. For example, [Oxidizer's Rust runtime rule](#example-oxidizers-arty-runtime) requires a real request and spawned tasks to execute on `arty`.
2. Set up a GitHub Actions workflow on `push` that checks out the pushed commit and runs the required tests. Give the proof job and test step unique display names. For the example below, use `.github/workflows/runtime-evidence.yml`, the job name `Arty runtime conformance`, and the step name `Verify arty execution`. Make that step fail if a required test fails, is skipped, or never runs.
3. Add this to `.github/governor.json` on the comparison branch, alongside any existing options. Governor reads the rule from the chosen comparison ref, not the worker's copy.

   ```json
   {
     "required_ci_evidence": [
       {
         "name": "oxidizer/arty-runtime",
         "workflow": "runtime-evidence.yml",
         "job": "Arty runtime conformance",
         "step": "Verify arty execution"
       }
     ]
   }
   ```

4. Once the policy is on `main` and the proof workflow has run on your worker branch, run from a trusted checkout with a current `gh` CLI signed in:

   ```sh
   git fetch origin main
   uv run ~/.copilot/skills/multi-agent-governor/scripts/audit_governance.py --repo . --base main
   ```

Read **Required CI Evidence**. `PASS` means both the exact job and step succeeded on the latest push run for a clean worktree's full commit SHA. `FAIL` names the required job or step that failed. Missing, skipped, pending, stale, or unavailable evidence is `UNVERIFIED`; neither a green workflow nor a result for a different commit substitutes for the proof. In `--json` output, see `ci_health.required_evidence` and `worktrees[].head_sha`.

The policy comes from the same comparison ref as the audit, normally the last-fetched `origin/<base>`. These checks use read-only GitHub Actions lookups independent of `--ci-runs`. A PR-only workflow, Azure Pipelines, or `--skip-forge` cannot verify this policy today; the existing CI health checks are unchanged. Review the CI definition and tests as well: the audit verifies recorded results, not which assertions the job actually made.

#### Example: Oxidizer's `arty` runtime

This is an Oxidizer rule, not a Rust default. In review, look for a production worker per core, no normal HTTP/domain path that spawns on Tokio, a single passive Tokio I/O/timer reactor, and monitoring disabled by default with an opt-in. Test-only Tokio fallback is not proof of production routing.

The `Verify arty execution` step should exercise the production wiring with a real request and assert runtime worker identity in its handler, in `exec::spawn`, and in `exec::spawn_blocking` on the blocking pool. Also assert in-flight work drains on shutdown and TLS and `ConnectInfo` still work. Do not rely on thread names, startup success, or a grep for disallowed calls in place of those tests.

## What the audit checks

| Check | What you'll find in the report |
| --- | --- |
| 1. Worktrees | Overlapping files, dry-run merges, cleanup candidates, and [how much work the machine can take on](#how-gate-1-budgets-local-builds). |
| 2. Conformance | Counts of operations by their recorded status, if the repository has conformance manifests. The counts don't independently verify those operations. |
| 3. Assumptions in decision records | Architecture decision records (ADRs) containing phrases like "unverified" or "still a guess". ADRs aren't required to run the audit. |
| 4. Code changes | Large files (informational soft watch band, hard ceiling, and net growth alerts on branches), repeated helpers, dependency file changes, and patterns to review in new Rust, Python, JavaScript/TypeScript, C#, or Go code. |
| 5. Maintenance | Open Dependabot or Renovate pull requests and their check status, plus GitHub issues or Azure DevOps work items. |
| 6. Documentation | ADR numbering and index problems, broken links, agent instructions that may need a refresh, and release examples that still point readers to an older version. |
| 7. CI | Recent GitHub Actions or Azure Pipelines runs, jobs that fail repeatedly, README badges that aren't scoped to push events, and optional per-commit GitHub Actions evidence. |

You don't need a config file to get started. To change the base branch or thresholds, copy a [Python](examples/python.governor.json), [Rust](examples/rust.governor.json), [.NET](examples/dotnet.governor.json), or [TypeScript](examples/typescript.governor.json) example to `.github/governor.json`. For instructions specific to your project, add a `.github/governor.md` like [this example](examples/governor.md).

### How Gate 1 budgets local builds

Two agents can work in separate worktrees without touching the same file
and still bring your laptop to a crawl. Each compiler sees the same CPUs
and assumes it can use them all. Starting a third build can make all three
take longer, especially once the machine starts swapping.

Suppose one agent is compiling, another is reviewing a PR, and a third
wants to build. Count **one** heavy operation. Include a build you've
already promised to a worker, even if it hasn't started yet. Otherwise two
workers can claim the same spare capacity. The auditor doesn't discover
reservations itself; `--active-heavy` defaults to zero.

```sh
python ~/.copilot/skills/multi-agent-governor/scripts/audit_governance.py --repo . --skip-forge --active-heavy 1
```

Here's how to read a possible result:

```text
heavy reservations: 1/2; new heavy slots: 1; jobs per new build: 3
```

Start **one more build** with up to three parallel jobs, for example
`cargo build -j 3`. Leave the first build alone. If three agents are
waiting, only one gets that slot. If the report says zero, don't pass
`-j 0` to a build tool: defer the build, pick up a review or a small edit,
and check again when the running job finishes. The coordinator keeps track
of those promises; the audit doesn't enforce a lock across sessions.

#### Tuning the defaults

Optional `.github/governor.json` defaults (positive integers):

```json
{
  "resource_budget": {
    "max_heavy": 2,
    "jobs_per_build": 4,
    "reserve_gib": 4,
    "heavy_gib": 4
  }
}
```

`max_heavy` limits simultaneous operations. `jobs_per_build` limits how
much parallelism each gets. If your editor still lags during a single
build, lower the job cap. If two builds finish compiling but run out of
memory when both link, raise `heavy_gib` to the peak you observe or set
`max_heavy` to 1. Run an unbounded integration suite on its own.

`reserve_gib` leaves room for the desktop and other tools. With 12 GiB
available and one reservation, the defaults leave 4 GiB for the desktop,
4 GiB for the existing build and 4 GiB for one more. That's deliberately
cautious: the first build may already be using some of its allowance, but
it might also be about to start its most expensive phase.

The auditor keeps one logical CPU free where possible, subtracts the larger
of observed whole-CPU demand and reserved jobs, then divides the rest among
new builds. A worktree below `min_free_gb`, unavailable host data or macOS
warning/critical memory pressure stops new heavy starts. Check external
cache drives separately. A shared download cache saves space, but give
each worktree its own writable build outputs.

#### What's measured

Run on the host: Linux/macOS use one-minute load (not utilization); Windows
samples system CPU time over 200 ms. Memory uses Linux `MemAvailable`,
Windows available physical memory, or macOS free plus inactive pages and
kernel pressure. These estimates are not container quotas. `--docker-stats`
optionally samples aggregate CPU and memory via the local Docker socket or
Windows named pipe, ignoring remote contexts. Missing Docker is reported
without blocking host assessment. No daemon access by default.

Docker totals help explain a busy machine. They aren't subtracted again
because the host already accounts for that work. For automation, read
`resource_budget.new_heavy`, `resource_budget.jobs_per_build` and
`resource_budget.reasons` from `--json`. A zero budget isn't a failed PR.

### Reuse external build outputs

Removing a Git worktree does not remove an external Cargo target. Use one
existing, private, non-linked directory outside the checkouts on the build
volume (for example `D:\governor-cache` on Windows). Give every coordinator
the same absolute `MAG_CACHE_ROOT` or pass `--cache-root` explicitly. The
repository cannot choose the root. Each Git common directory gets its own
pool with `resource_budget.max_heavy` slots (default two, supported 1-128).
This bounds directory count, not bytes. Only reuse outputs across trusted,
compatible builds. Keep runtime binaries and evidence outside the pool.

From the installed skill's scripts directory, with the root in the environment:

```sh
python audit_governance.py --repo "$main" --active-heavy 0
# Only after admission, using the actual current reservation count above:
python build_cache.py --repo "$main" claim "$worktree" --worker worker-a
# Use the JSON path for this job only, e.g. CARGO_TARGET_DIR="$path" cargo check
# After confirming all consumers have stopped, use the returned slot and lease:
python build_cache.py --repo "$main" release "$slot" "$lease" --confirmed-idle
python audit_governance.py --repo "$main"
```

The audit never creates or releases leases. It measures managed slots even
on healthy disks; logical bytes can count hard links more than once and are
not reclaimable space. Scans stop at 50,000 entries per output and flag
truncation, inaccessible paths and skipped links. Without a root only local
caches are scanned. Legacy directories outside this repository's pool are
not adopted or deleted. Reconcile these separately with worker history.
An orphaned lease still occupies its slot. Investigate incomplete leases
manually; never steal one. Release removes only the matching ownership
record, not the output. Lowering the limit leaves excess idle slots retired.

### How Gate 4 handles large files

At `soft_lines` (default `1000`), a non-test source file is listed for review. That alone isn't a reason to split it. A worktree raises an alert when a touched file reaches `hard_lines` (default `2000`) or a file in the watch band gains at least `large_file_growth_lines` net lines (default `150`). Use `large_file_exemptions` for generated files or tables that you expect to be large. `hotspot_lines` remains an alias for `soft_lines`; the ceiling cannot be lower than the soft limit. If you consume the JSON report, see the [key migration](CHANGELOG.md#020---2026-12-02).

### What triggers a Gate 6 warning?

The audit checks the committed `AGENTS.md` on the comparison branch, falling back to `.github/copilot-instructions.md`. It flags the file after 50 commits without an edit (`agents_md_max_stale_commits` overrides this). It can warn earlier, at 10 commits, if the file hasn't been refreshed since the latest release tag on that branch. It also flags a missing mention of `governor` when `.github/governor.json` or `.github/governor.md` is present there. Age is a reason to review the instructions, not proof they're wrong. The audit never rewrites them; a worker can propose a refresh in a PR.

With two or more SemVer tags, Gate 6 checks `README.md`, `docs/integrations.md`, `docs/migrating-from-azurite.md`, `docs/releases.md`, and `docs/testcontainers.md` for stale pins. It includes fenced quickstarts but skips labeled historical examples, fixtures, and upgrade baselines.

To replace that list, set `version_pin_docs` to repository-relative paths, for example `["README.md", "guides/install.md"]`. The audit also checks defaults and example versions in `.github/workflows/release-smoke.yml` and `.github/actions/setup/action.yml`. Each finding includes the file and line.

## Development

From a clone, run the tests with:

```sh
uv run --locked python -m unittest discover -s tests -v
```

The [onboarding guide](ONBOARDING.md) walks through a report. The [developer guide](DEVELOPER.md) covers uv, Poetry, pre-commit, and testing a built wheel.

[Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Agent instructions](AGENTS.md) · [Architecture decisions](docs/adr.d/README.md) · [Changelog](CHANGELOG.md) · [Release guide](docs/releases.md)

## License

[MIT](LICENSE).
