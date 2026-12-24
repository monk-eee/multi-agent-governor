# Releasing Multi-Agent Governor

GitHub Releases is the distribution channel. The [release workflow](../.github/workflows/release.yml) attaches the universal Python wheel, source distribution and `SHA256SUMS`. There is no PyPI publishing job or PyPI credential.

## Preview and publish

1. Choose a stable [SemVer](https://semver.org/) `MAJOR.MINOR.PATCH`. Change `project.version` in [pyproject.toml](../pyproject.toml), refresh both lockfiles, and date the release entry in the [changelog](../CHANGELOG.md). Keep the README installation example current.
2. Run the [local checks and wheel smoke test](../DEVELOPER.md), then land the reviewed release commit on `main`. Run **Release → Run workflow** on that commit's branch to preview. The preview runs [CI](../.github/workflows/ci.yml) and uploads `governor-dist` without creating a tag or a release.
3. Tag exactly the reviewed commit. For example, with 0.6.0 checked out:

   ```sh
   git tag -a v0.6.0 -m "Release v0.6.0"
   git push origin refs/tags/v0.6.0
   ```

4. The tag reruns CI. Publication requires the Linux and Windows tests, the Poetry check, pre-commit, and the isolated wheel install to pass. A tag that differs from `v` plus `project.version` fails before publication. The release job verifies the checksums and uploads **those same artifacts**, not a rebuild.
5. Open the [release](https://github.com/monk-eee/multi-agent-governor/releases), check the target commit and three assets, and verify a fresh download. Do not move an existing release tag: fix forward with a new patch version. Restrict tag creation to release maintainers in the hosting repository.
6. Check the [macOS run](../.github/workflows/macos.yml) for the tagged commit. It doesn't block a merge or a release, because hosted Macs can be unavailable for a long time. If GitHub cancelled a job because no Mac was free, rerun it with `gh run rerun <run-id> --failed`. If a test failed, fix it in a new patch version. Until the run passes, treat macOS as untested for that release.

## Verify a download

In an empty directory, download the assets for the version you chose:

```sh
gh release download v0.6.0 --repo monk-eee/multi-agent-governor
```

On Linux run `sha256sum --check SHA256SUMS`; on macOS run `shasum -a 256 -c SHA256SUMS`. Both archives must pass. On Windows use `Get-FileHash -Algorithm SHA256` on each archive and compare both digests to `SHA256SUMS`. Then install the wheel with the [README command](../README.md#quick-start). These checks detect corrupted downloads; they are not an independent publisher signature.
