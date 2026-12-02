"""Gate 5 (Dependabot/Issues) & Gate 7 (CI Health) across GitHub (gh) and Azure DevOps (az)."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess

from .docs_adr import audit_readme_badges
from .git_ops import parse_ado_repo, parse_github_repo, run_git
from .models import (
    CiHealthReport,
    CiRunFailure,
    DependencyPrReport,
    MaintenanceReport,
    OpenIssueReport,
)

BOT_DEP_AUTHORS = frozenset(
    {
        "dependabot",
        "dependabot[bot]",
        "app/dependabot",
        "renovate",
        "renovate[bot]",
        "app/renovate",
    }
)
BOT_DEP_BRANCH_PREFIXES = ("dependabot/", "renovate/")


def classify_dependency_pr(
    repo: Path, ci_status: str, merge_state: str, mergeable: str, files: list[str]
) -> str:
    if ci_status == "failing":
        return "CI_FAILING"
    if mergeable == "CONFLICTING" or merge_state == "DIRTY":
        return "CONFLICT_OR_LOCKSTEP"
    file_names = {Path(p).name for p in files}
    if "Dockerfile" in file_names:
        for pin in ("rust-toolchain.toml", ".python-version", "global.json"):
            if (repo / pin).is_file() and pin not in file_names:
                return f"LOCKSTEP_CHECK(Dockerfile vs {pin})"
    if ci_status == "running":
        return "CI_RUNNING"
    if ci_status == "green" and merge_state == "CLEAN" and mergeable != "CONFLICTING":
        return "READY_TO_MERGE"
    if ci_status == "green" and merge_state == "BEHIND":
        return "REBASE_OR_UPDATE"
    if ci_status == "green" and merge_state == "UNKNOWN":
        return "VERIFY_MERGEABLE"
    return "INSPECT"


def _audit_ado_maintenance(repo: Path) -> MaintenanceReport:
    parsed = parse_ado_repo(repo)
    if not parsed:
        return MaintenanceReport(
            source="azure-devops",
            note="could not parse ADO org/project/repo; use ADO MCP tools",
        )
    org_url, project, repo_name = parsed
    report = MaintenanceReport(source=f"ado:{project}/{repo_name}")
    try:
        proc = subprocess.run(
            [
                "az",
                "repos",
                "pr",
                "list",
                "--org",
                org_url,
                "--project",
                project,
                "--repository",
                repo_name,
                "--status",
                "active",
                "--top",
                "50",
                "-o",
                "json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        report.note = f"az repos pr list unavailable ({exc}); use ADO MCP tools"
        return report

    if proc.returncode != 0:
        report.note = f"az repos pr list failed: {proc.stderr.strip()[:100]}"
        return report

    try:
        prs = json.loads(proc.stdout)
    except json.JSONDecodeError:
        report.note = "az repos pr list returned invalid JSON"
        return report

    for pr in prs if isinstance(prs, list) else []:
        if not isinstance(pr, dict):
            continue
        author = str((pr.get("createdBy") or {}).get("displayName", "")).lower()
        branch = str(pr.get("sourceRefName", "")).removeprefix("refs/heads/")
        is_bot = any(b in author for b in ("dependabot", "renovate")) or branch.lower().startswith(
            BOT_DEP_BRANCH_PREFIXES
        )
        if not is_bot:
            continue
        merge_status = str(pr.get("mergeStatus", "unknown")).upper()
        merge_state = "DIRTY" if "CONFLICT" in merge_status else ("CLEAN" if merge_status == "SUCCEEDED" else "UNKNOWN")
        report.dependency_prs.append(
            DependencyPrReport(
                number=int(pr.get("pullRequestId", 0)),
                title=str(pr.get("title", "")),
                branch=branch,
                author=author or "bot",
                ci_status="unknown",
                ci_summary="inspect ADO policies",
                merge_state=merge_state,
                recommended_action=classify_dependency_pr(repo, "unknown", merge_state, merge_state, []),
            )
        )
    report.note = "for ADO open bugs/work items, also query via ado-wit_query"
    return report


def audit_maintenance(
    repo: Path, remote_host: str, compare_ref: str, skip_forge: bool
) -> MaintenanceReport:
    if skip_forge:
        return MaintenanceReport(source="skipped", note="skipped via --skip-forge")
    if remote_host == "azure-devops":
        return _audit_ado_maintenance(repo)
    if remote_host != "github":
        return MaintenanceReport(source="unsupported", note=f"remote host={remote_host}")
    slug = parse_github_repo(repo)
    if not slug:
        return MaintenanceReport(source="github", note="could not parse GitHub owner/repo from origin")

    report = MaintenanceReport(source=f"github:{slug}")
    notes: list[str] = []

    try:
        pr_proc = subprocess.run(
            [
                "gh",
                "pr",
                "list",
                "-R",
                slug,
                "--state",
                "open",
                "--limit",
                "50",
                "--json",
                "number,title,headRefName,author,mergeStateStatus,mergeable,files,statusCheckRollup",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return MaintenanceReport(source=f"github:{slug}", note=f"gh pr list unavailable: {exc}")

    if pr_proc.returncode != 0:
        notes.append(f"gh pr list failed: {pr_proc.stderr.strip()[:100]}")
    else:
        try:
            prs = json.loads(pr_proc.stdout)
        except json.JSONDecodeError:
            prs = []
            notes.append("gh pr list returned invalid JSON")
        for pr in prs:
            if not isinstance(pr, dict):
                continue
            author_obj = pr.get("author") or {}
            author = str(author_obj.get("login", "") if isinstance(author_obj, dict) else "").lower()
            branch = str(pr.get("headRefName", ""))
            if author not in BOT_DEP_AUTHORS and not branch.lower().startswith(BOT_DEP_BRANCH_PREFIXES):
                continue
            rollup = pr.get("statusCheckRollup") or []
            ok = run = fail = 0
            for chk in rollup:
                if not isinstance(chk, dict):
                    continue
                status = str(chk.get("status", "")).upper()
                concl = str(chk.get("conclusion", "")).upper()
                state = str(chk.get("state", "")).upper()
                if status and status != "COMPLETED":
                    run += 1
                elif concl in ("SUCCESS", "NEUTRAL", "SKIPPED") or state == "SUCCESS":
                    ok += 1
                elif concl or state in ("FAILURE", "ERROR"):
                    fail += 1
                else:
                    run += 1
            total = ok + run + fail
            ci_status = (
                "none" if total == 0 else ("failing" if fail > 0 else ("running" if run > 0 else "green"))
            )
            merge_state = str(pr.get("mergeStateStatus", "UNKNOWN")).upper()
            mergeable = str(pr.get("mergeable", "UNKNOWN")).upper()
            files = [
                str(f.get("path", ""))
                for f in (pr.get("files") or [])
                if isinstance(f, dict) and f.get("path")
            ]
            report.dependency_prs.append(
                DependencyPrReport(
                    number=int(pr.get("number", 0)),
                    title=str(pr.get("title", "")),
                    branch=branch,
                    author=author or "bot",
                    ci_status=ci_status,
                    ci_summary=f"{ok}/{total} green (running={run}, fail={fail})",
                    merge_state=merge_state,
                    files=files[:10],
                    recommended_action=classify_dependency_pr(repo, ci_status, merge_state, mergeable, files),
                )
            )
        report.dependency_prs.sort(key=lambda item: item.number)

    try:
        iss_proc = subprocess.run(
            [
                "gh",
                "issue",
                "list",
                "-R",
                slug,
                "--state",
                "open",
                "--limit",
                "30",
                "--json",
                "number,title,labels,createdAt",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        notes.append(f"gh issue list unavailable: {exc}")
        iss_proc = None

    if iss_proc is not None and iss_proc.returncode != 0:
        notes.append(f"gh issue list failed: {iss_proc.stderr.strip()[:100]}")
    elif iss_proc is not None:
        recent_log = run_git(repo, "log", "-n", "40", "--pretty=%s", compare_ref).stdout
        try:
            issues = json.loads(iss_proc.stdout)
        except json.JSONDecodeError:
            issues = []
            notes.append("gh issue list returned invalid JSON")
        for iss in issues:
            if not isinstance(iss, dict):
                continue
            num = int(iss.get("number", 0))
            labels = [
                str(lb.get("name", ""))
                for lb in (iss.get("labels") or [])
                if isinstance(lb, dict) and lb.get("name")
            ]
            referenced = bool(re.search(rf"(?<!\w)#{num}\b", recent_log))
            report.open_issues.append(
                OpenIssueReport(
                    number=num,
                    title=str(iss.get("title", "")),
                    labels=labels,
                    created_at=str(iss.get("createdAt", ""))[:10],
                    referenced_in_recent_git=referenced,
                )
            )
        report.open_issues.sort(key=lambda item: item.number)

    report.note = "; ".join(notes)
    return report


def _audit_ado_ci_health(repo: Path, base: str, limit: int) -> CiHealthReport:
    parsed = parse_ado_repo(repo)
    if not parsed:
        return CiHealthReport(
            source="azure-devops",
            note="could not parse ADO org/project/repo; use ado-pipelines_build(action='list')",
        )
    org_url, project, repo_name = parsed
    report = CiHealthReport(source=f"ado:{project}/{repo_name}")
    try:
        proc = subprocess.run(
            [
                "az",
                "pipelines",
                "runs",
                "list",
                "--org",
                org_url,
                "--project",
                project,
                "--top",
                str(max(1, limit)),
                "-o",
                "json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        report.note = f"az pipelines runs list unavailable ({exc}); use ado-pipelines_build"
        return report

    if proc.returncode != 0:
        report.note = f"az pipelines runs list failed: {proc.stderr.strip()[:100]}"
        return report

    try:
        runs = json.loads(proc.stdout)
    except json.JSONDecodeError:
        report.note = "az pipelines runs list returned invalid JSON"
        return report

    if not isinstance(runs, list):
        return report

    report.runs_checked = len(runs)
    newer_green: set[tuple[str, str]] = set()
    base_found = False
    for r in runs:
        if not isinstance(r, dict):
            continue
        rid = int(r.get("id", 0))
        wf = str((r.get("definition") or {}).get("name", "pipeline"))
        reason = str(r.get("reason", ""))
        branch = str(r.get("sourceBranch", "")).removeprefix("refs/heads/")
        sha = str(r.get("sourceVersion", ""))[:7]
        status = str(r.get("status", "")).lower()
        result = str(r.get("result", "") or "").lower()
        created = str(r.get("queueTime", ""))[:19].replace("T", " ")

        if status != "completed":
            report.in_progress_runs.append(f"{wf} [{reason}] {branch}@{sha} (build {rid}, {status})")
            continue
        if not base_found and branch == base:
            report.base_branch_latest_status = f"{result or 'unknown'} ({wf}@{sha}, build {rid})"
            base_found = True
        if result == "succeeded":
            newer_green.add((wf, branch))
            continue
        if result in ("failed", "partiallysucceeded"):
            is_base_or_sched = branch == base or "schedule" in reason.lower()
            superseded = (wf, branch) in newer_green and not is_base_or_sched
            report.failed_runs.append(
                CiRunFailure(
                    run_id=rid,
                    workflow=wf,
                    event=reason,
                    branch=branch,
                    sha=sha,
                    conclusion=result,
                    created_at=created,
                    is_base_or_scheduled=is_base_or_sched,
                    superseded=superseded,
                )
            )
    return report


def audit_ci_health(
    repo: Path,
    remote_host: str,
    base: str,
    compare_ref: str,
    skip_forge: bool,
    limit: int = 20,
) -> CiHealthReport:
    badge_warnings = audit_readme_badges(repo, compare_ref, base)
    if skip_forge:
        return CiHealthReport(
            source="skipped",
            note="skipped via --skip-forge",
            readme_badge_warnings=badge_warnings,
        )
    if remote_host == "azure-devops":
        rep = _audit_ado_ci_health(repo, base, limit)
        rep.readme_badge_warnings = badge_warnings
        return rep
    if remote_host != "github":
        return CiHealthReport(
            source="unsupported",
            note=f"remote host={remote_host}",
            readme_badge_warnings=badge_warnings,
        )
    slug = parse_github_repo(repo)
    if not slug:
        return CiHealthReport(
            source="github",
            note="could not parse GitHub owner/repo from origin",
            readme_badge_warnings=badge_warnings,
        )

    report = CiHealthReport(source=f"github:{slug}", readme_badge_warnings=badge_warnings)
    notes: list[str] = []
    try:
        proc = subprocess.run(
            [
                "gh",
                "run",
                "list",
                "-R",
                slug,
                "--limit",
                str(max(1, limit)),
                "--json",
                "databaseId,workflowName,event,headBranch,headSha,status,conclusion,createdAt",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        report.note = f"gh run list unavailable: {exc}"
        return report

    if proc.returncode != 0:
        report.note = f"gh run list failed: {proc.stderr.strip()[:120]}"
        return report

    try:
        runs = json.loads(proc.stdout)
    except json.JSONDecodeError:
        report.note = "gh run list returned invalid JSON"
        return report

    if not isinstance(runs, list):
        return report

    report.runs_checked = len(runs)
    newer_green_keys: set[tuple[str, str]] = set()
    base_latest_found = False
    job_fail_counts: dict[str, int] = defaultdict(int)
    failed_to_inspect: list[CiRunFailure] = []

    for run in runs:
        if not isinstance(run, dict):
            continue
        run_id = int(run.get("databaseId", 0))
        wf = str(run.get("workflowName", "unknown"))
        event = str(run.get("event", ""))
        branch = str(run.get("headBranch", ""))
        sha = str(run.get("headSha", ""))[:7]
        status = str(run.get("status", "")).lower()
        concl = str(run.get("conclusion", "") or "").lower()
        created = str(run.get("createdAt", ""))[:19].replace("T", " ")

        if status != "completed":
            report.in_progress_runs.append(f"{wf} [{event}] {branch}@{sha} (run {run_id}, {status})")
            continue
        if not base_latest_found and branch == base and event == "push":
            report.base_branch_latest_status = f"{concl or 'unknown'} ({wf}@{sha}, run {run_id})"
            base_latest_found = True
        if concl == "success":
            newer_green_keys.add((wf, branch))
            continue
        if concl in ("failure", "timed_out", "startup_failure", "action_required"):
            is_base_or_sched = (
                branch == base
                or event in ("schedule", "workflow_dispatch", "release")
                or branch.startswith("v")
            )
            superseded = (wf, branch) in newer_green_keys and not is_base_or_sched
            failure = CiRunFailure(
                run_id=run_id,
                workflow=wf,
                event=event,
                branch=branch,
                sha=sha,
                conclusion=concl,
                created_at=created,
                is_base_or_scheduled=is_base_or_sched,
                superseded=superseded,
            )
            report.failed_runs.append(failure)
            if len(failed_to_inspect) < 6:
                failed_to_inspect.append(failure)

    for failure in failed_to_inspect:
        try:
            jproc = subprocess.run(
                ["gh", "run", "view", str(failure.run_id), "-R", slug, "--json", "jobs"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            notes.append(f"job inspect timeout for run {failure.run_id}: {exc}")
            continue
        if jproc.returncode != 0:
            continue
        try:
            jdata = json.loads(jproc.stdout)
        except json.JSONDecodeError:
            continue
        for job in jdata.get("jobs") or []:
            if not isinstance(job, dict):
                continue
            jconcl = str(job.get("conclusion", "") or "").lower()
            if jconcl not in ("failure", "timed_out", "startup_failure"):
                continue
            jname = str(job.get("name", "unknown"))
            job_fail_counts[jname] += 1
            bad_steps = [
                str(st.get("name", ""))
                for st in (job.get("steps") or [])
                if isinstance(st, dict) and str(st.get("conclusion", "") or "").lower() == "failure"
            ]
            step_suffix = f": {', '.join(bad_steps[:2])}" if bad_steps else ""
            failure.failed_jobs.append(f"{jname} ({jconcl}{step_suffix})")

    report.recurring_failed_jobs = dict(
        sorted(job_fail_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    )
    report.note = "; ".join(notes)
    return report
