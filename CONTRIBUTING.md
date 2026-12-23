# Contributing

Start with [onboarding](ONBOARDING.md) and get a passing local run using [DEVELOPER.md](DEVELOPER.md). For a new audit gate, a breaking report change, or a change to how the installer writes files, open a [GitHub issue](https://github.com/monk-eee/multi-agent-governor/issues) first. Use the [private reporting path](SECURITY.md) for vulnerabilities. The [code of conduct](CODE_OF_CONDUCT.md) applies to project discussions and reviews.

## From change to pull request

1. Run `git fetch origin` and branch from `origin/main`. Use a short name such as `fix/installer-notice`. Keep unrelated changes out of the branch.
2. Add a regression test that fails for the original behavior. Prefer a disposable repository or `--target` over a mock when the observable behavior is a Git operation or an installed file.
3. Run the tests and `pre-commit run --all-files` from the [developer guide](DEVELOPER.md). If the distribution changes, build it and test the wheel outside the checkout.
4. Update the user-facing docs or [changelog](CHANGELOG.md) if behavior changed. Link a relevant [decision record](docs/adr.d/README.md) for design changes; a typo does not need an ADR.
5. Submit only work you can license under [MIT](LICENSE). Use `git commit --signoff` for contributions you can personally certify under the [Developer Certificate of Origin](https://developercertificate.org/). Choose your public Git identity, including a GitHub no-reply address if preferred, before committing.
6. Open a focused pull request against `main`. Use a descriptive title such as `fix: preserve other tools' license notices`. Describe the failure, the fix, the checks you ran, and anything you could not verify.

Fixtures, logs, screenshots and example configs must be safe to publish. Use synthetic repository names and work items; remove personal paths, credentials, internal links, and private audit output.
