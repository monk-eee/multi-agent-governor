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

You can read the report yourself or ask the [Copilot agent](agents/multi-agent-governor.agent.md) to suggest a merge order. The [skill](skills/multi-agent-governor/SKILL.md) describes how it uses the report. The audit doesn't merge pull requests or delete branches.

## Quick start

### Install

The installer and audit are [tested on macOS, Linux, and Windows](.github/workflows/ci.yml). The audit needs Git and Python 3.10 or later and uses only the standard library. Download the wheel from [GitHub Releases](https://github.com/monk-eee/multi-agent-governor/releases) and [verify its checksum](docs/releases.md#verify-a-download). For v0.1.1, run:

```sh
uvx --from ./multi_agent_governor-0.1.1-py3-none-any.whl multi-agent-governor-install
```

This copies the skill, agent, and license into `~/.copilot/`. Use `--target` to choose another directory or `--uninstall` to remove the installed files. The package isn't published to PyPI.

From a clone, use the project environment instead:

```sh
uv sync --locked
uv run --locked python install.py
```

Add `--symlink` to the installer command if you want your edits in the clone to show up in Copilot. If you use Poetry, follow the [developer guide](DEVELOPER.md).

### Set up the agents

You can run the audit on one checkout without Copilot. To coordinate multiple workers:

1. Give each worker a task and a named branch in a separate Git worktree **from the same clone**. For example, from the checkout you'll use for the coordinator:

   ```sh
   git worktree add -b docs/guide ../worker-docs main
   git worktree add -b fix/installer ../worker-installer main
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

The base branch defaults to `main`. Use `--base develop`, for example, if that's where you merge. The audit doesn't fetch: it uses the last-fetched `origin/<base>` if available, otherwise the local base branch.

The **overlap check** sees saved, uncommitted edits; workers don't have to commit or push first. The **merge check** compares each worker's committed branch with the base. A clean result doesn't tell you whether two workers' branches will merge with each other or whether their code passes tests.

In the coordinator chat, ask which branches to review together or which to merge first. Say `next cycle` to run the audit again.

## What the audit checks

| Check | What you'll find in the report |
| --- | --- |
| 1. Worktrees | Files changed in more than one worktree, dry-run merge results against the base branch, branches to review for cleanup, and disk usage. |
| 2. Conformance | Counts of operations by their recorded status, if the repository has conformance manifests. The counts don't independently verify those operations. |
| 3. Assumptions in decision records | Architecture decision records (ADRs) containing phrases like "unverified" or "still a guess". ADRs aren't required to run the audit. |
| 4. Code changes | Large files, repeated test helpers, dependency file changes, and patterns to review in new Rust, Python, JavaScript/TypeScript, C#, or Go code. |
| 5. Maintenance | Open Dependabot or Renovate pull requests and their check status, plus GitHub issues or Azure DevOps work items. |
| 6. Documentation | Gaps or duplicates in ADR numbering, broken relative links, and release notes that still describe a tagged version as unreleased. |
| 7. CI | Recent GitHub Actions or Azure Pipelines runs, jobs that fail repeatedly, and README badges that aren't scoped to push events. |

You don't need a config file to get started. To change the base branch or thresholds, copy a [Python](examples/python.governor.json), [Rust](examples/rust.governor.json), [.NET](examples/dotnet.governor.json), or [TypeScript](examples/typescript.governor.json) example to `.github/governor.json`. For instructions specific to your project, add a `.github/governor.md` like [this example](examples/governor.md).

## Development

From a clone, run the tests with:

```sh
uv run --locked python -m unittest discover -s tests -v
```

The [onboarding guide](ONBOARDING.md) walks through a report. The [developer guide](DEVELOPER.md) covers uv, Poetry, pre-commit, and testing a built wheel.

[Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Agent instructions](AGENTS.md) · [Architecture decisions](docs/adr.d/README.md) · [Changelog](CHANGELOG.md) · [Release guide](docs/releases.md)

## License

[MIT](LICENSE).
