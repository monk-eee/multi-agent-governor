# Security policy

Report a suspected vulnerability through [GitHub private vulnerability reporting](https://github.com/monk-eee/multi-agent-governor/security/advisories/new), not in a public issue or PR. If the form is unavailable, ask a maintainer for a private channel without disclosing the issue. Include the affected version or commit, operating system, impact, and a minimal synthetic example. Do not attach live tokens, internal repository names, or unredacted audit output.

Dependabot alerts and security updates are enabled for this repository. Where a fix is available, Dependabot can open a PR; it still has to pass the usual checks. Routine GitHub Actions bumps are [grouped monthly](.github/dependabot.yml).

## What to trust

`--docker-stats` runs the Docker CLI against the local socket or named pipe.
Use it only if you already have permission to inspect that engine. The totals
cover all running containers, not just this checkout. Repository settings
cannot turn it on. Leave it off on shared hosts where those totals are private.

The auditor invokes local Git and can query a forge using credentials already available to `gh` or `az`. It also asks `origin` for the base branch's current commit with `git ls-remote`, using your Git credentials without prompting; `--skip-forge` turns that off. The auditor's own checks do not change the target repository. **It is not a sandbox:** a target's `.github/governor.json` can specify `extra_checks` that run with your user's permissions. Inspect that file before auditing a repository you did not author. `--skip-forge` does not disable those commands.

`required_ci_evidence` is different from `extra_checks`: it reads the rule from the comparison ref and queries GitHub Actions with read-only requests. It does not execute workflow steps locally. Use a trusted checkout, pass `--base` explicitly if auditing from a worker checkout, and review changes to proof workflows and tests before trusting their results.

The installer replaces this project's named skill, agent and license entries in the selected Copilot directory. Use a temporary `--target` to inspect a release before installing it for your account. Get distributions from [GitHub Releases](https://github.com/monk-eee/multi-agent-governor/releases) and [check their SHA-256 digests](docs/releases.md#verify-a-download). A checksum is not a signature.
