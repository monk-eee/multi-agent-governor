"""Verify repo-owned conformance checks against the exact audited commit."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
import json
from pathlib import Path
import re
import subprocess

from .extensions import load_repo_config
from .git_ops import parse_github_repo
from .models import CiEvidenceResult, CiEvidenceStatus, WorktreeReport


@dataclass(frozen=True)
class _Rule:
    name: str
    workflow: str
    job: str
    step: str


def _load_rules(repo: Path, compare_ref: str) -> list[_Rule]:
    config = load_repo_config(repo, ref=compare_ref)
    entries = config.get("required_ci_evidence", [])
    source = f"{compare_ref}:.github/governor.json required_ci_evidence"
    if not isinstance(entries, list):
        raise ValueError(f"{source} must be an array")

    fields = ("name", "workflow", "job", "step")
    rules: list[_Rule] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        label = f"{source}[{index}]"
        if not isinstance(entry, dict) or entry.keys() != set(fields):
            raise ValueError(f"{label} must contain exactly name, workflow, job, and step")
        values: list[str] = []
        for key in fields:
            value = entry[key]
            if not isinstance(value, str) or not value.strip() or not value.isprintable():
                raise ValueError(f"{label}.{key} must be a nonblank printable string")
            values.append(value)
        name, workflow, job, step = values
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.ya?ml", workflow):
            raise ValueError(f"{label}.workflow must be a .yml or .yaml filename, not a path or display name")
        if name in seen:
            raise ValueError(f"{label}.name duplicates {name!r}")
        seen.add(name)
        rules.append(_Rule(name, workflow, job, step))
    return rules


class _Unavailable(Exception):
    """The forge did not return usable evidence for this requirement."""


@dataclass
class _Attempt:
    jobs: list[dict[str, object]] = field(default_factory=list)
    url: str = ""
    note: str = ""


def _github_json(endpoint: str, *, paginate: bool = False) -> object:
    command = ["gh", "api", "--hostname", "github.com", "--method", "GET"]
    if paginate:
        command.extend(["--paginate", "--slurp"])
    try:
        proc = subprocess.run(
            [*command, endpoint],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise _Unavailable(f"GitHub Actions lookup unavailable: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.strip()[:160] or f"exit={proc.returncode}"
        raise _Unavailable(f"GitHub Actions lookup failed: {detail}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise _Unavailable("GitHub Actions returned invalid JSON") from exc


def _records(data: object, key: str) -> list[dict[str, object]]:
    items = data.get(key) if isinstance(data, dict) else None
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise _Unavailable(f"GitHub Actions returned an invalid {key} list")
    return items


def _github_attempt(slug: str, workflow: str, sha: str) -> _Attempt:
    url = ""
    try:
        runs = _records(
            _github_json(f"repos/{slug}/actions/workflows/{workflow}/runs?head_sha={sha}&event=push&per_page=1"),
            "workflow_runs",
        )
        if not runs:
            raise _Unavailable("no push workflow run for this commit")
        run = runs[0]
        if run.get("head_sha") != sha or run.get("event") != "push":
            raise _Unavailable("workflow run is not a push for this exact commit")
        run_id, attempt = run.get("id"), run.get("run_attempt")
        if type(run_id) is not int or type(attempt) is not int or run_id < 1 or attempt < 1:
            raise _Unavailable("GitHub Actions did not identify a valid run attempt")
        url = f"https://github.com/{slug}/actions/runs/{run_id}/attempts/{attempt}"
        if run.get("status") != "completed":
            raise _Unavailable(f"workflow run is {run.get('status') or 'not completed'}")
        if run.get("conclusion") not in ("success", "failure"):
            raise _Unavailable(f"workflow run concluded {run.get('conclusion') or 'unknown'}")
        pages = _github_json(f"repos/{slug}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", paginate=True)
        if not isinstance(pages, list) or not pages:
            raise _Unavailable("GitHub Actions returned invalid workflow job pages")
        return _Attempt(jobs=[job for page in pages for job in _records(page, "jobs")], url=url)
    except _Unavailable as exc:
        return _Attempt(url=url, note=str(exc))


def _named_record(records: list[dict[str, object]], kind: str, name: str) -> dict[str, object]:
    matches = [record for record in records if record.get("name") == name]
    if not matches:
        raise _Unavailable(f"{kind} {name!r} is missing from this run attempt")
    if len(matches) != 1:
        raise _Unavailable(f"{kind} {name!r} is ambiguous in this run attempt")
    return matches[0]


def _check_status(record: dict[str, object], label: str) -> tuple[CiEvidenceStatus, str]:
    status = record.get("status")
    if status != "completed":
        return ("unverified", f"{label} is {status or 'not completed'}")
    conclusion = record.get("conclusion")
    if conclusion == "success":
        return ("pass", f"{label} passed")
    state: CiEvidenceStatus = "fail" if conclusion in ("failure", "timed_out", "startup_failure") else "unverified"
    return (state, f"{label} concluded {conclusion or 'unknown'}")


def _evaluate(attempt: _Attempt, result: CiEvidenceResult) -> None:
    result.url = attempt.url
    if attempt.note:
        result.note = attempt.note
        return
    try:
        job = _named_record(attempt.jobs, "job", result.job)
        result.status, result.note = _check_status(job, f"job {result.job!r}")
        if result.status == "pass":
            step = _named_record(_records(job, "steps"), "step", result.step)
            result.status, result.note = _check_status(step, f"step {result.step!r}")
    except _Unavailable as exc:
        result.status, result.note = "unverified", str(exc)


def audit_ci_evidence(
    repo: Path,
    compare_ref: str,
    remote_host: str,
    worktrees: list[WorktreeReport],
    skip_forge: bool,
) -> list[CiEvidenceResult]:
    rules = _load_rules(repo, compare_ref)
    if not rules:
        return []

    slug = parse_github_repo(repo) if not skip_forge and remote_host == "github" else None
    lookup = cache(_github_attempt)
    results: list[CiEvidenceResult] = []
    for wt in worktrees:
        for rule in rules:
            result = CiEvidenceResult(rule.name, wt.branch, wt.head_sha, rule.workflow, rule.job, rule.step)
            if skip_forge:
                result.note = "skipped via --skip-forge"
            elif wt.dirty_files:
                result.note = "worktree has uncommitted changes"
            elif remote_host != "github":
                result.note = f"no CI evidence adapter for {remote_host}; check required evidence manually"
            elif not slug:
                result.note = "could not parse GitHub owner/repo from origin"
            elif not re.fullmatch(r"[0-9a-f]{40}", wt.head_sha):
                result.note = "worktree does not have a full GitHub commit SHA"
            else:
                _evaluate(lookup(slug, rule.workflow, wt.head_sha), result)
            results.append(result)
    return results
