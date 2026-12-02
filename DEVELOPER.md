# Developing Multi-Agent Governor

You need Git and Python 3.10 or later. Pick **one** environment manager per clone. Both use a project-local `.venv` and the same [package metadata](pyproject.toml). The auditor and its tests have no third-party runtime dependencies. You don't need a cloud account or an authenticated forge CLI for local development.

| From the repository root | uv | Poetry |
| --- | --- | --- |
| Install tooling | [Install uv](https://docs.astral.sh/uv/getting-started/installation/) | `pipx install poetry==2.4.1` |
| Create/sync `.venv` | `uv sync --locked` | `poetry sync` |
| Check the active interpreter | `uv run --locked python -c "import sys; print(sys.prefix)"` | `poetry env info --path` |
| Run all tests | `uv run --locked python -m unittest discover -s tests -v` | `poetry run python -m unittest discover -s tests -v` |
| Audit the checkout | `uv run --locked python skills/multi-agent-governor/scripts/audit_governance.py --repo . --skip-forge` | `poetry run python skills/multi-agent-governor/scripts/audit_governance.py --repo . --skip-forge` |
| Build wheel and source archive | `uv build` | `poetry build` |
| Read the package version | `uv version --short` | `poetry version -s` |

CI pins uv 0.11.14 and Poetry 2.4.1. Keep both [uv.lock](uv.lock) and [poetry.lock](poetry.lock) under version control. After changing dependency or version metadata, run `uv lock` and `poetry lock`; check with `uv lock --check` and `poetry check --lock --strict`. Don't install development tools with system `pip`.

## Hooks and tests

Install pre-commit as an isolated tool: `uv tool install pre-commit==4.6.2` or `pipx install pre-commit==4.6.2`. Then run:

```sh
pre-commit install
pre-commit run --all-files
```

The [hooks](.pre-commit-config.yaml) check the manifests and run the [regression suite](tests/test_audit_governance.py) for Python changes. Tests create disposable Git repositories and Copilot targets. Never point an installer test at your real Copilot home.

## Follow a change through the system

The [audit entry point](skills/multi-agent-governor/scripts/audit_governance.py) assembles the report; the [governor modules](skills/multi-agent-governor/scripts/governor/) collect the evidence and render text. When a report field changes, check its JSON shape as well as the human-readable output. The [skill](skills/multi-agent-governor/SKILL.md) and [agent](agents/multi-agent-governor.agent.md) tell Copilot how to use that evidence.

For packaging changes, build into an empty output directory and run the [release smoke test](scripts/verify_dist.py). It installs the wheel without an index in a fresh virtualenv outside the checkout, checks the installed agent, skill and license against source, runs the installed auditor, and uninstalls it. For example, for 0.1.1:

```sh
uv build
uv run --locked python scripts/verify_dist.py 0.1.1 --tag v0.1.1
```

With Poetry use `poetry build` and `poetry run python scripts/verify_dist.py 0.1.1 --tag v0.1.1`. See the [release guide](docs/releases.md) for the actual publication gate.

## Known gaps

- `--skip-forge` skips remote lookups, not repository-supplied commands. Use a trusted checkout; see [SECURITY.md](SECURITY.md).
- On systems that deny symlinks, `--symlink` emits a warning and copies instead. Reinstall after an edit if your developer install fell back to copy mode.
- A local test can't exercise GitHub's release permission or tell you whether a badge is green. Use a manual release preview before pushing a version tag.
