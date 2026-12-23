# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Read-only 7-gate governance audit for multi-agent git worktrees.

Checks worktree isolation, dry-run merges, Git/disk hygiene, multi-language
safety regressions, soft/hard large-file bands & Rule-of-Three duplication, Dependabot/issues,
cross-workflow CI health, required CI evidence, README badges, and doc/ADR housekeeping. Never
modifies the target repository.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

# Ensure sibling `governor` package resolves whether invoked via `uv run`, `python`, or symlink.
_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from governor.cache_pool import audit_pool
from governor.ci_evidence import audit_ci_evidence
from governor.cycle_report import print_cycle_report
from governor.docs_adr import audit_docs_and_adrs
from governor.extensions import audit_conformance, load_repo_config, run_extra_checks, run_tallies
from governor.forge import audit_ci_health, audit_maintenance
from governor.git_ops import (
    audit_git_hygiene,
    branch_changed_files,
    check_base_ref,
    dirty_files,
    divergence,
    dry_run_merge,
    list_worktrees,
    resolve_compare_ref,
)
from governor.models import AuditReport, WorktreeReport
from governor.render import print_text
from governor.resources import audit_resources, resource_limits
from governor.safety_structure import (
    audit_disk_health,
    audit_structure,
    is_dep_file,
    parse_large_file_exemptions,
    scan_diff_safety,
    scan_hotspots,
)


def _line_limit(name: str, override: int | None, configured: object) -> int:
    value = configured if override is None else override
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def run_audit(
    repo: Path,
    base: str | None = None,
    hotspot_lines: int | None = None,
    skip_forge: bool = False,
    ci_runs: int = 20,
    min_free_gb: float | None = None,
    *,
    soft_lines: int | None = None,
    hard_lines: int | None = None,
    large_file_growth_lines: int | None = None,
    active_heavy: int = 0,
    docker_stats: bool = False,
    cache_root: Path | None = None,
) -> AuditReport:
    config = load_repo_config(repo)
    effective_base = base or str(config.get("base", "main"))
    compare_ref, local_base_behind = resolve_compare_ref(repo, effective_base)
    effective_soft = _line_limit(
        "soft_lines", soft_lines if soft_lines is not None else hotspot_lines,
        config.get("soft_lines", config.get("hotspot_lines", 1000)),
    )
    effective_hard = _line_limit("hard_lines", hard_lines, config.get("hard_lines", max(2000, effective_soft)))
    if effective_hard < effective_soft:
        raise ValueError("hard_lines must be at least soft_lines")
    effective_growth = _line_limit(
        "large_file_growth_lines", large_file_growth_lines, config.get("large_file_growth_lines", 150)
    )
    large_file_exemptions = parse_large_file_exemptions(config)

    effective_min_free_gb = (
        min_free_gb
        if min_free_gb is not None
        else float(config.get("min_free_gb", 25.0))  # type: ignore[arg-type]
    )

    report = AuditReport(repo=str(repo), base=effective_base, config_loaded=bool(config))
    dirty_owners: dict[str, list[str]] = defaultdict(list)
    branch_owners: dict[str, list[str]] = defaultdict(list)
    any_owners: dict[str, list[str]] = defaultdict(list)
    raw_worktrees = list_worktrees(repo)
    live_wt_paths: list[Path] = []

    for wt_path, branch, head, prunable in raw_worktrees:
        if prunable or not wt_path.exists():
            continue
        live_wt_paths.append(wt_path)
        behind, ahead = divergence(wt_path, compare_ref)
        d_files = dirty_files(wt_path)
        b_files = branch_changed_files(wt_path, compare_ref)
        merged, note = dry_run_merge(repo, compare_ref, branch)
        all_touched = sorted(set(d_files) | set(b_files))
        dep_hits = [f for f in all_touched if is_dep_file(f)]

        for rel in d_files:
            dirty_owners[rel].append(branch)
        for rel in b_files:
            branch_owners[rel].append(branch)
        for rel in all_touched:
            any_owners[rel].append(branch)

        report.worktrees.append(
            WorktreeReport(
                path=str(wt_path),
                branch=branch,
                head=head[:12],
                behind_base=behind,
                ahead_base=ahead,
                dirty_files=d_files,
                branch_files=b_files,
                merge_clean=merged,
                merge_note=note,
                safety_hits=scan_diff_safety(wt_path, compare_ref),
                hotspots=scan_hotspots(
                    wt_path,
                    all_touched,
                    effective_soft,
                    hard_threshold=effective_hard,
                    compare_ref=compare_ref,
                    growth_threshold=effective_growth,
                    exemptions=large_file_exemptions,
                ),
                dep_changes=dep_hits,
                head_sha=head,
            )
        )

    report.overlapping_dirty_files = {k: v for k, v in sorted(dirty_owners.items()) if len(v) > 1}
    report.overlapping_branch_files = {k: v for k, v in sorted(branch_owners.items()) if len(v) > 1}
    report.overlapping_any_files = {k: v for k, v in sorted(any_owners.items()) if len(set(v)) > 1}

    report.git_hygiene = audit_git_hygiene(
        repo, effective_base, compare_ref, local_base_behind, raw_worktrees, report.worktrees
    )
    hygiene = report.git_hygiene
    hygiene.compare_sha, hygiene.base_ref_status, hygiene.base_ref_note = check_base_ref(
        repo, effective_base, compare_ref, skip_forge
    )
    report.disk_health = audit_disk_health(repo, live_wt_paths, min_free_gb=effective_min_free_gb)
    if cache_root is not None:
        live = {Path(w.path).resolve(): w.branch for w in report.worktrees}
        audit_pool(report.disk_health, repo, cache_root, live, resource_limits(config)["max_heavy"])
    report.resource_budget = audit_resources(report.disk_health, config, active_heavy, docker_stats)
    report.maintenance = audit_maintenance(repo, report.git_hygiene.remote_host, compare_ref, skip_forge)
    report.ci_health = audit_ci_health(
        repo, report.git_hygiene.remote_host, effective_base, compare_ref, skip_forge, limit=ci_runs
    )
    report.ci_health.required_evidence = audit_ci_evidence(
        repo, compare_ref, report.git_hygiene.remote_host, report.worktrees, skip_forge
    )
    report.docs_adr = audit_docs_and_adrs(repo, compare_ref, config, report.worktrees)
    report.structure = audit_structure(
        repo,
        compare_ref,
        effective_soft,
        config,
        hard_threshold=effective_hard,
        growth_threshold=effective_growth,
    )
    report.conformance, report.adr_unverified_files = audit_conformance(repo)
    report.extra_checks = run_extra_checks(repo, config)
    report.tallies = run_tallies(repo, config)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Path to git repository root")
    parser.add_argument("--base", default=None, help="Base branch (overrides .github/governor.json)")
    parser.add_argument(
        "--soft-lines",
        type=int,
        default=None,
        help="Soft watch-band floor for large source files (informational, default: 1000)",
    )
    parser.add_argument(
        "--hard-lines",
        type=int,
        default=None,
        help="Hard ceiling for oversized source files (default: 2000)",
    )
    parser.add_argument(
        "--large-file-growth",
        type=int,
        default=None,
        help="Net added lines on a >= soft-lines file that triggers a worktree growth alert (default: 150)",
    )
    parser.add_argument(
        "--hotspot-lines",
        type=int,
        default=None,
        help="Deprecated alias for --soft-lines",
    )
    parser.add_argument(
        "--min-free-gb",
        type=float,
        default=None,
        help="Warn if free disk space on the repo drive drops below this GB threshold (default: 25)",
    )
    parser.add_argument(
        "--skip-forge",
        action="store_true",
        help="Skip remote lookups: base branch freshness, dependency PRs, open issues, and CI runs/evidence",
    )
    parser.add_argument(
        "--ci-runs",
        type=int,
        default=20,
        help="Number of recent workflow runs across all workflows to inspect (default: 20)",
    )
    parser.add_argument("--active-heavy", type=int, default=0,
                        help="Heavy jobs running or reserved on this host (default: 0)")
    parser.add_argument("--docker-stats", action="store_true",
                        help="Include aggregate stats from the local Docker socket only")
    parser.add_argument("--cache-root", type=Path, default=os.getenv("MAG_CACHE_ROOT"),
                        help="Host-owned external output pool parent (default: MAG_CACHE_ROOT)")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="Emit JSON output")
    output.add_argument("--cycle-report", action="store_true",
                        help="After the audit, print the coordinator's Markdown report to complete")
    args = parser.parse_args()
    if args.active_heavy < 0:
        parser.error("--active-heavy must be non-negative")

    repo = Path(args.repo).resolve()
    report = run_audit(
        repo,
        base=args.base,
        soft_lines=args.soft_lines,
        hard_lines=args.hard_lines,
        large_file_growth_lines=args.large_file_growth,
        hotspot_lines=args.hotspot_lines,
        skip_forge=args.skip_forge,
        ci_runs=args.ci_runs,
        min_free_gb=args.min_free_gb,
        active_heavy=args.active_heavy,
        docker_stats=args.docker_stats,
        cache_root=args.cache_root,
    )
    if args.json:
        print(json.dumps(asdict(report), indent=2))
    else:
        print_text(report)
        if args.cycle_report:
            print_cycle_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
