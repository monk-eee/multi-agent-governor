# Your first audit

1. Clone the repository and create a virtualenv using either column in the [developer guide](DEVELOPER.md).
2. Run the offline audit command there. In the first worktree row, compare the reported branch and dirty files with `git status --short --branch`. A skipped forge lookup means **not checked**, not “no failures”.
3. Add `--json` and find the same information under `worktrees`. Follow it from [the report model](skills/multi-agent-governor/scripts/governor/models.py) to [the renderer](skills/multi-agent-governor/scripts/governor/render.py).
4. Read the [skill](skills/multi-agent-governor/SKILL.md) for how a coordinator uses the report. The auditor collects evidence; it does not merge a PR, delete a worktree, or dispatch a worker.
5. If your repository requires proof of a specific behavior, try the [CI evidence quick start](README.md#verify-a-project-specific-ci-rule-optional). An offline run reports configured evidence as `UNVERIFIED`, not `PASS`.

One checkout is enough for this first run. Before comparing multiple workers, [set up the agents](README.md#set-up-the-agents) and check that `git worktree list` shows each worker's branch.

For a first contribution, change one observable result and exercise it against a disposable repository in the [test suite](tests/test_audit_governance.py). The [contribution guide](CONTRIBUTING.md) covers sign-off and review.
