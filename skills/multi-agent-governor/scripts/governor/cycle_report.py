"""Fixed-layout Markdown cycle report for the coordinator to complete."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .models import AuditReport, WorktreeReport


def _count(number: int, singular: str, plural: str = "") -> str:
    return f"{number} {singular if number == 1 else plural or singular + 's'}"


def _row(*cells: str) -> str:
    return "| " + " | ".join(" ".join(c.split()).replace("|", "\\|") for c in cells) + " |"


def _branch(wt: WorktreeReport) -> str:
    return f"detached at {wt.head} in {Path(wt.path).name}" if wt.branch == "(detached)" else wt.branch


def _base_position(report: AuditReport, wt: WorktreeReport) -> str:
    status = report.git_hygiene.base_ref_status
    if status in ("stale", "missing"):
        return "Unknown, fetch and audit again"
    if not wt.behind_base:
        position = "Up to date"
    elif wt.dirty_files:
        position = f"{wt.behind_base} behind, commit then sync"
    else:
        position = f"{wt.behind_base} behind, sync first"
    return position if status == "current" else f"{position} (last fetch)"


def _gates(report: AuditReport, workers: list[WorktreeReport]) -> list[tuple[str, str]]:
    gh, docs, st = report.git_hygiene, report.docs_adr, report.structure
    maint, ci, disk = report.maintenance, report.ci_health, report.disk_health
    cleanup = sum(map(len, (
        gh.merged_local_branches, gh.merged_remote_branches, gh.idle_merged_worktrees, gh.prunable_worktrees,
    )))
    free = f"{disk.free_gb:.0f} GiB free" if disk.checked_path in disk.disk_free_gib else "free disk unknown"
    if gh.base_ref_status in ("stale", "missing"):
        behind = f"drift unknown because {gh.compare_ref} is {gh.base_ref_status}"
    else:
        behind = (f"{_count(sum(w.behind_base > 0 for w in workers), 'worker branch', 'worker branches')} behind; "
                  f"local {report.base} {gh.local_base_behind_remote} behind")
    worktrees = "; ".join((
        f"{_count(len(report.overlapping_any_files), 'overlapping file')}",
        _count(sum(w.merge_clean is False for w in workers), "merge conflict"),
        behind,
        _count(cleanup, "cleanup candidate"),
        free,
        _count(report.resource_budget.new_heavy, "build slot") + " open",
    ))

    proofs = [p.status for p in ci.required_evidence]
    conformance = [f"{c.service} " + ", ".join(f"{k}={v}" for k, v in c.states.items()) for c in report.conformance]
    if proofs:
        conformance.append("CI evidence " + ", ".join(
            f"{proofs.count(s)} {s}" for s in ("pass", "fail", "unverified")
        ))

    index_problems = sum(map(len, (
        docs.missing_adr_numbers, docs.duplicate_adr_numbers, docs.cross_worktree_adr_collisions,
        docs.unindexed_adrs, docs.broken_adr_index_links,
    )))
    documentation = "; ".join((
        f"{_count(len(docs.stale_proposed_adrs), 'merged ADR')} still proposed",
        _count(index_problems, "ADR index problem"),
        _count(len(docs.broken_doc_links), "broken link"),
        _count(len(docs.stale_release_claims) + len(docs.changelog_issues), "stale release claim"),
        _count(len(docs.agents_md_warnings), "agent instruction warning"),
    ))

    if maint.source in ("skipped", "unsupported"):
        maintenance = f"Not checked: {maint.note}"
    else:
        maintenance = (f"{_count(len(maint.dependency_prs), 'dependency PR')}; "
                       f"{_count(len(maint.open_issues), 'open issue')}")
        maintenance += f"; note: {maint.note}" if maint.note else ""
    if ci.source in ("skipped", "unsupported"):
        runs = f"Not checked: {ci.note}"
    else:
        superseded = sum(f.superseded for f in ci.failed_runs)
        runs = (f"latest {report.base} push: {ci.base_branch_latest_status}; "
                f"{_count(len(ci.failed_runs) - superseded, 'active failure')}; "
                f"{_count(superseded, 'superseded failure')}")
        runs += f"; note: {ci.note}" if ci.note else ""
    runs += f"; {_count(len(ci.readme_badge_warnings), 'badge warning')}"

    extensions = [f"{c.name} {'passed' if c.ok else 'failed'}" for c in report.extra_checks]
    extensions += [f"{t.name} {t.total}" for t in report.tallies]
    return [
        ("1. Worktrees", worktrees),
        ("2. Conformance", "; ".join(conformance) or "No manifests or CI evidence rules configured"),
        ("3. Assumptions", f"{_count(len(report.adr_unverified_files), 'ADR')} with unverified behavior"),
        ("4. Code changes", "; ".join((
            _count(sum(len(w.safety_hits) for w in report.worktrees), "safety hit"),
            _count(sum(len(w.hotspots) for w in report.worktrees), "large-file alert"),
            f"{_count(len(st.over_ceiling_files), 'file')} over the line limit",
            _count(len(st.duplicate_signals), "duplication signal"),
        ))),
        ("5. Maintenance", maintenance),
        ("6. Documentation", documentation),
        ("7. CI", runs),
        ("Project checks", "; ".join(extensions) or "None configured"),
    ]


def cycle_report(report: AuditReport, now: datetime | None = None) -> str:
    """Fill in audited facts and leave ``{{...}}`` where the coordinator must judge or report."""
    gh = report.git_hygiene
    checked = (now or datetime.now().astimezone()).strftime("%Y-%m-%d %H:%M %z").strip()
    workers = [w for w in report.worktrees if w.branch != report.base or w.dirty_files]
    agents = [
        _row("{{agent}}", _branch(w), "{{Working, Blocked, Idle or Done}}", _base_position(report, w),
             "{{current work}}", "{{next step}}")
        for w in workers
    ] or [_row("None", "-", "-", "-", "-", "-")]
    return "\n".join([
        f"## Cycle report: {Path(report.repo).name}",
        "",
        f"**Checked:** {checked} against {gh.compare_ref} at {gh.compare_sha[:12] or 'unknown'} "
        f"({gh.base_ref_status}: {gh.base_ref_note})",
        "",
        "**Summary:** {{one or two sentences: what changed since the last cycle and what matters now}}",
        "",
        "### 1. Agents",
        "",
        _row("Agent", "Branch", "Status", "Against base", "Current work", "Next step"),
        "| --- | --- | --- | --- | --- | --- |",
        *agents,
        "",
        "### 2. Gates",
        "",
        _row("Gate", "Result", "Evidence"),
        "| --- | --- | --- |",
        *(_row(name, "{{Pass, Watch or Fail}}", evidence) for name, evidence in _gates(report, workers)),
        "",
        "### 3. Merges",
        "",
        _row("PR", "Result", "Blocker or next step"),
        "| --- | --- | --- |",
        _row("{{every open or newly merged PR, or None}}", "{{Merged, Queued, Blocked or Not authorized}}",
             "{{blocker or next step}}"),
        "",
        "### 4. Actions taken",
        "",
        "- **Authority:** {{audit only, or the repository and actions covered}}",
        "- **Base sync:** {{branches confirmed current, sync requests sent, or None}}",
        "- **Other:** {{dispatches, cleanup and reruns with verified results, or None}}",
        "",
        "### 5. Needs you",
        "",
        "- {{decision or permission needed from the user, or Nothing}}",
    ])


def print_cycle_report(report: AuditReport) -> None:
    print("\n=== Cycle report: replace every {{...}} and post everything below this line ===\n")
    print(cycle_report(report))
