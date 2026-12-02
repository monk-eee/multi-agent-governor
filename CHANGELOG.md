# Changelog

## Unreleased

## [0.1.2] - 2026-12-02

- CI and releases now use the Node 24 versions of the checkout, uv setup, and artifact upload and download actions. The auditor, installer, and their runtime requirements are unchanged.

## [0.1.1] - 2026-12-02

- The README now shows how to set up two workers from one clone, when the coordinator can see their chats, and what the overlap and merge checks tell you.
- The source archive includes the README logo so it displays in an unpacked copy. The auditor and installer are unchanged.

## [0.1.0] - 2026-12-02

- Initial seven-gate coordinator skill, custom agent, and standard-library auditor for GitHub and Azure DevOps worktrees.
- Cross-platform copy, development symlink and uninstall modes. The wheel installs the skill, agent and MIT notice together.
- Locked uv and Poetry development environments, contributor checks, and version-tagged GitHub Releases with verified wheel, source archive and SHA-256 checksums.

[0.1.2]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.1.2
[0.1.1]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.1.1
[0.1.0]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.1.0
