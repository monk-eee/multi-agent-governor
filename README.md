# Multi-Agent Governor

<p align="center">
  <img src="assets/logo.jpg" width="600" alt="Multi-Agent Governor: a smiling robot inside a gear, with the tagline 7-Gate Copilot">
</p>

[![CI](https://github.com/monk-eee/multi-agent-governor/actions/workflows/ci.yml/badge.svg?branch=main&event=push)](https://github.com/monk-eee/multi-agent-governor/actions/workflows/ci.yml)
[![Release build](https://github.com/monk-eee/multi-agent-governor/actions/workflows/release.yml/badge.svg?event=push)](https://github.com/monk-eee/multi-agent-governor/actions/workflows/release.yml)
[![Release version](https://img.shields.io/github/v/release/monk-eee/multi-agent-governor)](https://github.com/monk-eee/multi-agent-governor/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

A strictly read-only **7-Gate Copilot Coordinator Skill & Custom Agent** for running multiple AI coding agents in parallel across isolated Git worktrees without merge collisions, structural bloat, doc/ADR drift, Dependabot rot, or silent CI flakes.

Works out of the box with **GitHub** (`gh` CLI) and **Azure DevOps** (`az` CLI / ADO MCP), across **Rust, Python, TypeScript/JavaScript, C#/.NET, and Go** repositories. Zero external Python dependencies (pure standard library, Python 3.10+, PEP 723 compatible with `uv run`).

[Onboarding](ONBOARDING.md) · [Developer guide](DEVELOPER.md) · [Contributing](CONTRIBUTING.md) · [Agent instructions](AGENTS.md) · [Decisions](docs/adr.d/README.md) · [Release guide](docs/releases.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md)

---

## Why Use a Read-Only Governor?

When you run 2–5 coding agents in parallel worktrees on one repository, velocity explodes — and five subtle failure modes appear fast:

1. **Silent merge collisions & Git/disk rot** — two workers edit the same module, stale branches pile up, and duplicate `target/` / `node_modules/` directories eat 100+ GB of disk space.
2. **Horizontal file-shaving bloat** — workers split files at 790 lines to dodge an 800-line lint rule instead of extracting shared abstractions, duplicating test harnesses and helpers across 10–30 files.
3. **Doc & ADR drift** — ADRs ship as `Proposed`, two branches pick the same ADR number, index links break, or `README.md` still says "no releases yet" after `v0.1.0` ships.
4. **Silent CI flakes & red badges** — PR checks look green while a nightly/release workflow fails, a flaky job succeeds on retry without getting fixed, or a README workflow badge turns red because it lacks `?event=push`.
5. **Parked workers & Dependabot backlog** — a worker finishes or hits a blocker and sits idle while Dependabot PRs and open issues pile up.

The **Multi-Agent Governor** runs in its own coordinator chat, never touches another worker's worktree, runs one deterministic read-only audit script every cycle, and keeps every worker cleanly utilized and moving in lockstep.

---

## Recommended Model Setup

- **Coordinator (Governor) chat:** Use a Copilot model that can run tools, read Git output and follow the seven-gate checklist. No specific model is required.
- **Worker chats:** Use whichever coding model best fits each worker's track (feature implementation, refactoring/consolidation, live testing, or docs). Each worker runs in its own isolated Git worktree.

---

## The Seven Gates

| Gate | What It Audits Every Cycle |
| --- | --- |
| **1. Isolation, Merge, Git & Disk Hygiene** | Cross-worktree dirty/committed file overlaps, `git merge-tree` dry-runs, rebase drift, merged local/remote branches, unmerged orphans, completed worktrees, and free disk space + per-worktree build cache GB (`min_free_gb`). |
| **2. Conformance & Evidence Honesty** | Optional `specs/conformance/*.json` manifests and repo-declared `extra_checks` scripts — rejects parity over-claiming without recorded evidence. |
| **3. Anti-Fossilization** | Tracks unverified ADR assumptions, temporary workarounds, and `known-difference` debt ratios so shortcuts cannot harden permanently. |
| **4. Complexity, Structure & Safety** | Multi-language safety scans on added non-test lines (**Rust, Python, JS/TS, C#/.NET, Go**), `>800`-line hotspots, **shaving-zone detection** (`720–799` lines), **Rule-of-Three duplication signals** (`>= 3` files + custom `duplication_probes`), dependency diffs, and periodic **Net-Negative-LOC Consolidation Passes**. |
| **5. Maintenance Leg** | Open Dependabot / Renovate PRs (diff-verified before merge, detects lockstep pins like `Dockerfile` vs `rust-toolchain.toml` / `.python-version` / `global.json`) and open GitHub issues / ADO work items (highlighting issues already fixed in recent commits). |
| **6. Doc & ADR Housekeeping** | Merged ADRs left `Proposed`/`Draft`, ADR numbering gaps/duplicates, cross-worktree ADR number collisions before merge, unindexed ADRs, broken relative Markdown links, and stale post-release claims / `CHANGELOG.md` headers. |
| **7. CI Health & Badge Hygiene** | Recent runs across **all** GitHub Actions workflows (`gh run list`) or Azure Pipelines (`az pipelines runs list`), base-branch push status, active vs. superseded flakes, recurring failed job counts, and README workflow badge `?event=push` hygiene. |

---

## Quick Start

### 1. Install into `~/.copilot/`

Download a wheel from [GitHub Releases](https://github.com/monk-eee/multi-agent-governor/releases) and [verify its checksum](docs/releases.md#verify-a-download). For example, to install v0.1.0 without installing anything into system Python:

```sh
uvx --from ./multi_agent_governor-0.1.0-py3-none-any.whl multi-agent-governor-install
```

The installer copies the skill, custom agent, and MIT notice. Pass `--target` to try it in a different directory or `--uninstall` to remove those files. The release workflow does not publish to PyPI.

From a clone, use the project environment instead:

```sh
uv sync --locked
uv run --locked python install.py
# For live development from a persistent clone, add --symlink.
```

For the Poetry equivalent, see the [developer guide](DEVELOPER.md).

### 2. Optional: Add Per-Repo Extensions

Copy one of the starter presets from `examples/` into your repository's `.github/governor.json` (and optionally `.github/governor.md`):

- [examples/rust.governor.json](examples/rust.governor.json)
- [examples/dotnet.governor.json](examples/dotnet.governor.json)
- [examples/typescript.governor.json](examples/typescript.governor.json)
- [examples/python.governor.json](examples/python.governor.json)
- [examples/governor.md](examples/governor.md)

### 3. Run the Audit Script Directly

```bash
# Full 7-gate audit (with GitHub/ADO forge checks)
uv run ~/.copilot/skills/multi-agent-governor/scripts/audit_governance.py --repo /path/to/repo

# Offline / local-only audit (skip GitHub/ADO CLI calls)
uv run ~/.copilot/skills/multi-agent-governor/scripts/audit_governance.py --repo /path/to/repo --skip-forge

# Machine-readable JSON output
uv run ~/.copilot/skills/multi-agent-governor/scripts/audit_governance.py --repo /path/to/repo --json
```

Run audits only on repositories you trust: configured `extra_checks` execute local commands even with `--skip-forge`. See the [security policy](SECURITY.md).

### 4. Use in Copilot / VS Code

1. Open a coordinator chat using the **`multi-agent-governor`** custom agent.
2. Open 2–5 worker chats in separate Git worktrees on independent tracks.
3. Ask the coordinator to run an initial audit, then drive coordination with **`"next cycle"`** whenever you want a fresh 7-gate sweep, merge order, CI/Dependabot triage, and next-track worker routing.

---

## Repository Layout

```text
multi-agent-governor/
├── agents/
│   └── multi-agent-governor.agent.md          # Custom agent definition
├── skills/
│   └── multi-agent-governor/
│       ├── SKILL.md                           # 7-gate workflow & scorecard spec
│       └── scripts/
│           ├── audit_governance.py            # Thin PEP 723 CLI entrypoint
│           └── governor/
│               ├── models.py                  # Typed dataclasses for all 7 gates
│               ├── git_ops.py                 # Worktrees, merge-tree, Git hygiene, URL parsers
│               ├── safety_structure.py        # Multi-lang safety, shaving zone, Rule-of-Three, disk health
│               ├── docs_adr.py                # ADR lifecycle/numbering/collisions, links, badge hygiene
│               ├── forge.py                   # GitHub (gh) & Azure DevOps (az) maintenance + CI health
│               ├── extensions.py              # .github/governor.json checks, tallies, conformance
│               └── render.py                  # Compact scorecard renderer
├── examples/                                  # Rust, .NET, TypeScript, Python presets + governor.md
├── tests/
│   └── test_audit_governance.py               # Zero-dependency unittest suite
├── install.py                                 # Checkout installer entry point
├── multi_agent_governor/                      # Packaged installer
├── pyproject.toml                             # Version, build metadata, license and CLI
└── .github/workflows/                         # Cross-platform CI and tag-gated releases
```

---

## Running Tests

```bash
uv run --locked python -m unittest discover -s tests -v
```

The tests need Git but no third-party Python packages. See [DEVELOPER.md](DEVELOPER.md) for Poetry, pre-commit, and a clean-wheel smoke test.

---

## License

MIT — see [LICENSE](LICENSE).
