# Working on Multi-Agent Governor

These are instructions for changing this project. The installed coordinator follows the [skill](skills/multi-agent-governor/SKILL.md) and [custom agent definition](agents/multi-agent-governor.agent.md) instead.

- Keep the auditor standard-library-only on Python 3.10+. It reports evidence; never add a write, push, cleanup, or dispatch operation to the audit itself. Repository-supplied `extra_checks` are a separate trust boundary.
- Before you start or resume work, run `git fetch origin --prune`. Branch new work from `origin/main`, not local `main`; bring an existing branch up to date with `git merge origin/main` before editing.
- Use an isolated environment from [DEVELOPER.md](DEVELOPER.md). Preserve direct execution of the PEP 723 scripts and the installed skill's sibling-module imports.
- Change a gate in its [governor module](skills/multi-agent-governor/scripts/governor/) and cover the observable result in [tests](tests/test_audit_governance.py). Keep the report, skill and agent in agreement; the cycle report layout lives in [cycle_report.py](skills/multi-agent-governor/scripts/governor/cycle_report.py).
- Installer tests must use `--target` with a disposable directory. Verify packaged behavior using the built wheel, not just imports from the checkout.
- The version in [pyproject.toml](pyproject.toml) governs the [release tag](docs/releases.md). Never publish from a PR or mark an ADR accepted on a maintainer's behalf.
