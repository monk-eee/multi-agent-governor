"""Human-readable text rendering for the 7-gate AuditReport."""

from __future__ import annotations

from .models import AuditReport


def print_text(report: AuditReport) -> None:
    gh = report.git_hygiene
    print(
        f"=== Governance Audit: {report.repo} "
        f"(base: {report.base}, compare: {gh.compare_ref}, host: {gh.remote_host}) ==="
    )
    print(f"  {gh.compare_ref} @ {gh.compare_sha[:12] or 'unknown'}: {gh.base_ref_status.upper()} ({gh.base_ref_note})")
    for wt in report.worktrees:
        merge_str = (
            "n/a"
            if wt.merge_clean is None
            else ("CLEAN" if wt.merge_clean else f"CONFLICT: {wt.merge_note}")
        )
        print(
            f"\n[worktree] {wt.branch} @ {wt.head} ({wt.path})\n"
            f"  vs {gh.compare_ref}: -{wt.behind_base} / +{wt.ahead_base} | merge-tree: {merge_str}\n"
            f"  dirty: {len(wt.dirty_files)} file(s) | branch diff: {len(wt.branch_files)} file(s)"
        )
        if wt.dep_changes:
            print(f"  dep files touched: {', '.join(wt.dep_changes)}")
        if wt.hotspots:
            print(f"  large-file alerts: {', '.join(wt.hotspots)}")
        if wt.safety_hits:
            print(f"  SAFETY HITS ({len(wt.safety_hits)}):")
            for hit in wt.safety_hits[:10]:
                print(f"    - {hit}")

    print("\n=== Overlap Check ===")
    print(f"  overlapping dirty files: {len(report.overlapping_dirty_files)}")
    for rel, branches in report.overlapping_dirty_files.items():
        print(f"    - {rel}: {', '.join(branches)}")
    print(f"  overlapping committed branch files: {len(report.overlapping_branch_files)}")
    for rel, branches in report.overlapping_branch_files.items():
        print(f"    - {rel}: {', '.join(branches)}")
    print(f"  overlapping dirty/committed cross-branch files: {len(report.overlapping_any_files)}")
    for rel, branches in report.overlapping_any_files.items():
        print(f"    - {rel}: {', '.join(branches)}")

    print("\n=== Git Hygiene & Disk Guardrail ===")
    print(f"  local {report.base} behind {gh.compare_ref}: {gh.local_base_behind_remote}")
    print(f"  merged local branches to prune: {len(gh.merged_local_branches)}")
    for b in gh.merged_local_branches[:15]:
        print(f"    - {b}")
    print(f"  merged remote branches to prune: {len(gh.merged_remote_branches)}")
    for b in gh.merged_remote_branches[:15]:
        print(f"    - {b}")
    print(f"  unmerged local orphan branches (verify PR or retire): {len(gh.unmerged_local_orphans)}")
    for b in gh.unmerged_local_orphans[:15]:
        print(f"    - {b}")
    print(f"  unmerged remote branches without active worktree (verify open PR): {len(gh.unmerged_remote_branches)}")
    for b in gh.unmerged_remote_branches[:15]:
        print(f"    - {b}")
    print(f"  idle merged linked worktrees (remove when session done): {len(gh.idle_merged_worktrees)}")
    for w in gh.idle_merged_worktrees:
        print(f"    - {w}")
    print(f"  prunable worktree metadata entries: {len(gh.prunable_worktrees)}")
    for w in gh.prunable_worktrees:
        print(f"    - {w}")

    dh = report.disk_health
    disk_flag = " [LOW DISK SPACE]" if dh.low_space else ""
    workspace = f"{dh.free_gb:.2f} GB" if dh.checked_path in dh.disk_free_gib else "unknown"
    print(f"  workspace disk free: {workspace} (min threshold: {dh.min_free_gb:.1f} GB){disk_flag}")
    for wt_name, gb in sorted(dh.worktree_cache_gb.items(), key=lambda kv: -kv[1]):
        print(f"    - build cache in {wt_name}: {gb:.2f} GiB")
    if dh.cache_pool:
        total = sum(slot.bytes for slot in dh.cache_slots)
        print(f"  external cache pool: {dh.cache_pool} ({total / 1024**3:.2f} GiB logical)")
        for slot in dh.cache_slots:
            print(f"    - {slot.state}: {slot.path} ({slot.bytes / 1024**3:.2f} GiB)")
            if slot.lease:
                print(f"      {slot.worker}: {slot.branch} at {slot.worktree}; lease {slot.lease}")
    else:
        print("  external caches not audited; specify --cache-root or MAG_CACHE_ROOT")
    for path in dh.partial_scans:
        print(f"  Partial scan (lower bound): {path}")

    budget = report.resource_budget
    print("\n=== Gate 1: Host resource budget (advisory) ===")
    print(f"  CPU demand: {budget.busy_cpus} / {budget.logical_cpus} logical CPUs; "
          f"available memory: {budget.available_gib} GiB ({budget.memory_pressure})")
    for path, free in dh.disk_free_gib.items():
        if path != dh.checked_path:
            print(f"  disk free: {free:.2f} GiB at {path}")
    if budget.containers is not None:
        print(f"  local Docker: {budget.containers} containers, "
              f"{budget.docker_cpu_percent}% CPU, {budget.docker_memory_gib} GiB used")
    print(f"  heavy reservations: {budget.active_heavy}/{budget.max_heavy}; "
          f"new heavy slots: {budget.new_heavy}; jobs per new build: {budget.jobs_per_build}")
    if not budget.new_heavy:
        print("  Defer heavy starts; continue lightweight work and recheck before dispatch.")
    for reason in budget.reasons:
        print(f"  - {reason}")

    maint = report.maintenance
    print(f"\n=== Maintenance Leg: Dependabot PRs & Open Issues ({maint.source}) ===")
    if maint.note:
        print(f"  note: {maint.note}")
    print(f"  open bot dependency PRs: {len(maint.dependency_prs)}")
    for pr in maint.dependency_prs:
        files_str = f" [{', '.join(pr.files[:3])}]" if pr.files else ""
        print(
            f"    - #{pr.number} [{pr.recommended_action}] {pr.ci_summary} | "
            f"merge={pr.merge_state}{files_str} | {pr.title}"
        )
    print(f"  open issues: {len(maint.open_issues)}")
    for iss in maint.open_issues[:15]:
        lbl = f" ({', '.join(iss.labels)})" if iss.labels else ""
        ref = " [referenced in recent git]" if iss.referenced_in_recent_git else ""
        print(f"    - #{iss.number}{lbl} ({iss.created_at}){ref}: {iss.title}")

    ci = report.ci_health
    print(f"\n=== CI Health: All Workflows ({ci.source}, checked={ci.runs_checked}) ===")
    if ci.note:
        print(f"  note: {ci.note}")
    print(f"  latest push on {report.base}: {ci.base_branch_latest_status}")
    print(f"  in-progress runs: {len(ci.in_progress_runs)}")
    for item in ci.in_progress_runs[:10]:
        print(f"    - {item}")
    active_fails = [f for f in ci.failed_runs if not f.superseded]
    superseded_fails = [f for f in ci.failed_runs if f.superseded]
    print(
        f"  failed runs in last {ci.runs_checked}: {len(ci.failed_runs)} "
        f"(active/base/scheduled={len(active_fails)}, superseded-flakes={len(superseded_fails)})"
    )
    for f in ci.failed_runs[:10]:
        tag = "BASE/SCHED" if f.is_base_or_scheduled else ("SUPERSEDED" if f.superseded else "ACTIVE")
        jobs_str = f" -> {'; '.join(f.failed_jobs)}" if f.failed_jobs else ""
        print(
            f"    - [{tag}] run {f.run_id} | {f.workflow} [{f.event}] {f.branch}@{f.sha} "
            f"({f.conclusion}, {f.created_at}){jobs_str}"
        )
    if ci.recurring_failed_jobs:
        recur = ", ".join(f"{k}={v}" for k, v in ci.recurring_failed_jobs.items())
        print(f"  failed job frequency: {recur}")
    print(f"  README workflow badge warnings: {len(ci.readme_badge_warnings)}")
    for w in ci.readme_badge_warnings[:10]:
        print(f"    - {w}")
    if ci.required_evidence:
        print(f"\n=== Required CI Evidence (policy: {gh.compare_ref}:.github/governor.json) ===")
        for proof in ci.required_evidence:
            link = f" | {proof.url}" if proof.url else ""
            print(f"  [{proof.status.upper()}] {proof.name} | {proof.branch}@{proof.sha[:12]}: {proof.note}{link}")

    da = report.docs_adr
    print("\n=== Doc & ADR Housekeeping ===")
    if da.adr_dir:
        status_summary = ", ".join(f"{k}={v}" for k, v in da.adr_status_counts.items()) or "none"
        print(f"  ADR directory: {da.adr_dir} (count={da.adr_count} | {status_summary})")
        if da.missing_adr_numbers:
            print(f"  missing ADR numbers: {', '.join(f'{n:04d}' for n in da.missing_adr_numbers)}")
        if da.duplicate_adr_numbers:
            print(f"  duplicate ADR numbers: {'; '.join(da.duplicate_adr_numbers)}")
        if da.cross_worktree_adr_collisions:
            print(f"  CROSS-WORKTREE ADR NUMBER COLLISIONS: {'; '.join(da.cross_worktree_adr_collisions)}")
        print(f"  merged ADRs still Proposed/Draft: {len(da.stale_proposed_adrs)}")
        for item in da.stale_proposed_adrs[:8]:
            print(f"    - {item}")
        if da.unindexed_adrs:
            print(f"  ADRs missing from index: {len(da.unindexed_adrs)}")
            for item in da.unindexed_adrs[:10]:
                print(f"    - {item}")
        if da.broken_adr_index_links:
            print(f"  broken ADR index links: {len(da.broken_adr_index_links)}")
            for item in da.broken_adr_index_links[:10]:
                print(f"    - {item}")
    else:
        print("  ADR directory: (none detected)")
    print(f"  broken relative Markdown links: {len(da.broken_doc_links)}")
    for item in da.broken_doc_links[:10]:
        print(f"    - {item}")
    print(f"  stale release claims and version pins: {len(da.stale_release_claims)}")
    for item in da.stale_release_claims:
        print(f"    - {item}")
    for item in da.changelog_issues:
        print(f"  CHANGELOG issue: {item}")
    if da.agents_md_commits_stale >= 0 or da.agents_md_warnings:
        age = f"{da.agents_md_commits_stale} commits since last edit" if da.agents_md_commits_stale >= 0 else "n/a"
        print(f"  {da.agents_md_path or 'AGENTS.md'} freshness: {age} (warnings={len(da.agents_md_warnings)})")
        for item in da.agents_md_warnings:
            print(f"    - {item}")

    st = report.structure
    print(f"\n=== Structural Health & Duplication (Gate 4, {gh.compare_ref}) ===")
    print(
        f"  codebase size: src={st.source_files} files ({st.source_lines:,} lines) | "
        f"tests={st.test_files} files ({st.test_lines:,} lines)"
    )
    print(f"  src files >= {st.hard_threshold} lines (hard ceiling): {len(st.over_ceiling_files)}")
    for item in st.over_ceiling_files[:8]:
        print(f"    - {item}")
    print(
        f"  src files in soft watch band ({st.soft_threshold}-{st.hard_threshold - 1} lines, informational): "
        f"{len(st.watch_band_files)}"
    )
    for item in st.watch_band_files[:8]:
        print(f"    - {item}")
    if st.exempted_large_files:
        print(f"  exempted large src files: {len(st.exempted_large_files)}")
        for item in st.exempted_large_files[:8]:
            print(f"    - {item}")
    print(f"  Rule-of-Three duplication signals: {len(st.duplicate_signals)}")
    for item in st.duplicate_signals[:10]:
        print(f"    - {item}")

    if report.conformance:
        print("\n=== Conformance Manifests (main checkout) ===")
        for item in report.conformance:
            summary = ", ".join(f"{k}={v}" for k, v in item.states.items())
            print(f"  {item.service:<8} total={item.total:<3} ({summary})")

    if report.adr_unverified_files:
        print(f"\n=== ADRs Mentioning Unverified/Undocumented Behavior ({len(report.adr_unverified_files)}) ===")
        for adr in report.adr_unverified_files:
            print(f"  - {adr}")

    if report.extra_checks:
        print("\n=== Repo Extension Checks (.github/governor.json) ===")
        for chk in report.extra_checks:
            status = "PASS" if chk.ok else "FAIL"
            print(f"  [{status}] {chk.name}: {chk.summary}")

    if report.tallies:
        print("\n=== Repo Running Tallies (.github/governor.json) ===")
        for tally in report.tallies:
            cats = ", ".join(f"{k}={v}" for k, v in tally.by_category.items())
            print(f"  {tally.name} ({tally.path}): total={tally.total} ({cats})")
