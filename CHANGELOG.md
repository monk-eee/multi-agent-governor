# Changelog

## Unreleased

## [0.6.1] - 2026-12-29

- Forcing a queued message stops the coordinator's turn and cancels every `task` worker it is running. The coordinator now tells you not to use **Send Immediately** or **Stop and Send**. Sending a message normally is safe; it arrives when the turn ends.
- The coordinator calls `list_agents` after every new message and before it says workers are running. If any were cancelled, it tells you first, checks their files and relaunches them, unless you meant to stop that work.
- It keeps turns short instead of waiting for workers or CI, and keeps a restart list on disk so interrupted work can be picked up again.
- Short messages that matter now go to busy peers with `steer`, which joins their current turn without stopping it. New assignments and base syncs are still queued.
- These are instruction changes only; the auditor and its report format are unchanged. For copy installs, rerun the installer and start a new coordinator chat.

## [0.6.0] - 2026-12-24

- Every `next cycle` now gets the same report: agents, gates, merges, actions taken, and what needs you. The new `--cycle-report` option prints it with the audited facts filled in, so the layout no longer depends on what the coordinator remembers.
- Workers now sync with `origin/<base>` before they start or resume, and confirm it before editing. The coordinator fetches before every audit.
- The audit warns when your last-fetched base branch is out of date instead of reporting workers as up to date. This adds a read-only `git ls-remote` lookup, which `--skip-forge` turns off. In JSON, see `git_hygiene.base_ref_status`.
- For copy installs, rerun the installer and start a new coordinator chat.

## [0.5.0] - 2026-12-21

- Reuse external build outputs across worktrees with exclusive slots. Releasing a slot keeps the build output for the next worker.
- Gate 1 reports cache sizes even on healthy disks, flags orphaned leases and defers builds when the pool is full or its volume is low on space.
- For copy installs, rerun the installer and start a new coordinator chat. Set `MAG_CACHE_ROOT` or pass `--cache-root` to enable the pool. Existing unmanaged directories are left alone.

## [0.4.0] - 2026-12-18

- Gate 1 now tells you how many more builds your machine can take and how many parallel jobs to give each one. Pass `--active-heavy N` to account for work already running or promised.
- Use `--docker-stats` to see what local containers are using. The auditor leaves Docker alone by default.
- Fix a crash when scanning build caches on a nearly full drive. Each worktree's drive is now checked separately.
- Upgrading a copy install? Rerun the installer and start a new coordinator chat. No configuration changes are required.

## [0.3.1] - 2026-12-04

- Separate the read-only auditor from authorized coordinator actions. Standing authority now explicitly carries across `next cycle` follow-ups, with an execution step for all eligible PRs, verified merge and cleanup results, and exact blockers instead of repeated permission activation.
- Clarify that copy installs need reinstalling and a new coordinator chat to load updated rules.

## [0.3.0] - 2026-12-04

- Add opt-in `required_ci_evidence` rules for exact-commit GitHub Actions jobs and steps. The audit reports passed, failed, and unverified evidence separately under `ci_health.required_evidence`; `worktrees[].head_sha` records the full commit SHA.
- Add a quick start using Oxidizer's `arty` runtime rule to show how to prove a repository-specific requirement without imposing it on every Rust project.

## [0.2.1] - 2026-12-03

- Clarify local skill-authoring versus live governance, explicit repository/action authority, file ownership, and stop-on-scope-correction behavior.
- Add qualitative coordinator reviews for PR checklists, ADR track dependencies, curated release notes, and zero-clone adoption recipes. The deterministic auditor and its report format are unchanged.

## [0.2.0] - 2026-12-02

- Gate 4 lists large source files for review starting at 1,000 lines. A non-exempt file triggers an alert at 2,000 lines, or if it grows by at least 150 net lines into or within the watch band. `hotspot_lines` and `--hotspot-lines` remain aliases for the soft limit.
- **JSON migration:** In `structure`, use `watch_band_files`, `over_ceiling_files`, and `exempted_large_files` instead of `shaving_zone_files` and `over_threshold_files`. The thresholds are now `soft_threshold`, `hard_threshold`, and `large_file_growth_threshold`, replacing `hotspot_threshold` and `shaving_zone_floor`.
- Gate 6 flags agent instructions that may need a review. It reports stale release claims and pins by file and line, including fenced quickstarts and setup defaults, without flagging labeled upgrade baselines. It does not edit the audited files.

## [0.1.2] - 2026-12-02

- CI and releases now use the Node 24 versions of the checkout, uv setup, and artifact upload and download actions. The auditor, installer, and their runtime requirements are unchanged.

## [0.1.1] - 2026-12-02

- The README now shows how to set up two workers from one clone, when the coordinator can see their chats, and what the overlap and merge checks tell you.
- The source archive includes the README logo so it displays in an unpacked copy. The auditor and installer are unchanged.

## [0.1.0] - 2026-12-02

- Initial seven-gate coordinator skill, custom agent, and standard-library auditor for GitHub and Azure DevOps worktrees.
- Cross-platform copy, development symlink and uninstall modes. The wheel installs the skill, agent and MIT notice together.
- Locked uv and Poetry development environments, contributor checks, and version-tagged GitHub Releases with verified wheel, source archive and SHA-256 checksums.

[0.6.1]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.6.1
[0.6.0]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.6.0
[0.5.0]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.5.0
[0.4.0]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.4.0
[0.3.1]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.3.1
[0.3.0]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.3.0
[0.2.1]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.2.1
[0.2.0]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.2.0
[0.1.2]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.1.2
[0.1.1]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.1.1
[0.1.0]: https://github.com/monk-eee/multi-agent-governor/releases/tag/v0.1.0
