"""Read-only Git operations, worktree discovery, dry-run merges, and Gate 1 hygiene."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess

from .models import BaseRefStatus, GitHygieneReport, WorktreeReport

GH_REPO_RE = re.compile(r"github\.com[:/](?P<slug>[^/]+/[^/\s]+?)(?:\.git)?/?$", re.IGNORECASE)
ADO_REPO_RE = re.compile(
    r"(?:dev\.azure\.com/(?P<org>[^/]+)/(?P<proj>[^/]+)/_git/(?P<repo>[^/\s]+)|"
    r"(?P<org2>[^/@.]+)\.visualstudio\.com/(?P<proj2>[^/]+)/_git/(?P<repo2>[^/\s]+))",
    re.IGNORECASE,
)


def run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "--no-pager", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def list_worktrees(repo: Path) -> list[tuple[Path, str, str, bool]]:
    proc = run_git(repo, "worktree", "list", "--porcelain")
    if proc.returncode != 0:
        raise RuntimeError(f"git worktree list failed: {proc.stderr.strip()}")
    entries: list[tuple[Path, str, str, bool]] = []
    current_path: Path | None = None
    current_head = ""
    current_branch = "(detached)"
    current_prunable = False
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            if current_path is not None:
                entries.append((current_path, current_branch, current_head, current_prunable))
            current_path = Path(line.removeprefix("worktree ").strip())
            current_head = ""
            current_branch = "(detached)"
            current_prunable = False
        elif line.startswith("HEAD "):
            current_head = line.removeprefix("HEAD ").strip()
        elif line.startswith("branch "):
            ref = line.removeprefix("branch ").strip()
            current_branch = ref.removeprefix("refs/heads/")
        elif line.startswith("prunable"):
            current_prunable = True
    if current_path is not None:
        entries.append((current_path, current_branch, current_head, current_prunable))
    return entries


def detect_remote_host(repo: Path) -> str:
    proc = run_git(repo, "remote", "get-url", "origin")
    if proc.returncode != 0:
        return "none"
    url = proc.stdout.strip().lower()
    if "github.com" in url:
        return "github"
    if "dev.azure.com" in url or "visualstudio.com" in url or "ssh.dev.azure.com" in url:
        return "azure-devops"
    return "other"


def parse_github_repo(repo: Path) -> str | None:
    proc = run_git(repo, "remote", "get-url", "origin")
    if proc.returncode != 0:
        return None
    match = GH_REPO_RE.search(proc.stdout.strip())
    return match.group("slug") if match else None


def parse_ado_repo(repo: Path) -> tuple[str, str, str] | None:
    """Return (org_url, project, repo_name) for Azure DevOps origin URLs."""
    proc = run_git(repo, "remote", "get-url", "origin")
    if proc.returncode != 0:
        return None
    match = ADO_REPO_RE.search(proc.stdout.strip())
    if not match:
        return None
    org = match.group("org") or match.group("org2")
    proj = match.group("proj") or match.group("proj2")
    repo_name = (match.group("repo") or match.group("repo2") or "").removesuffix(".git")
    if not (org and proj and repo_name):
        return None
    return (f"https://dev.azure.com/{org}", proj, repo_name)


def resolve_compare_ref(repo: Path, base: str) -> tuple[str, int]:
    remote_ref = f"origin/{base}"
    has_remote = run_git(repo, "rev-parse", "--verify", "--quiet", remote_ref).returncode == 0
    if not has_remote:
        return (base, 0)
    behind = 0
    if run_git(repo, "rev-parse", "--verify", "--quiet", base).returncode == 0:
        proc = run_git(repo, "rev-list", "--count", f"{base}..{remote_ref}")
        if proc.returncode == 0 and proc.stdout.strip().isdigit():
            behind = int(proc.stdout.strip())
    return (remote_ref, behind)


def check_base_ref(repo: Path, base: str, compare_ref: str, offline: bool) -> tuple[str, BaseRefStatus, str]:
    """Return the compared SHA and whether it still matches the base branch on origin."""
    local = run_git(repo, "rev-parse", "--verify", "--quiet", f"{compare_ref}^{{commit}}")
    sha = local.stdout.strip()
    if local.returncode != 0:
        return ("", "missing", f"{compare_ref} does not exist locally")
    if offline:
        return (sha, "unverified", "remote lookup skipped via --skip-forge")
    if run_git(repo, "remote", "get-url", "origin").returncode != 0:
        return (sha, "unverified", "no origin remote")
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "ls-remote", "--exit-code", "origin", f"refs/heads/{base}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return (sha, "unverified", f"git ls-remote unavailable: {exc}")
    if proc.returncode == 2:
        return (sha, "unverified", f"origin has no {base} branch")
    if proc.returncode != 0 or not proc.stdout.strip():
        return (sha, "unverified", "git ls-remote could not read origin")
    remote_sha = proc.stdout.split()[0]
    if remote_sha == sha:
        return (sha, "current", f"matches {base} on origin")
    return (sha, "stale", f"origin has {base} at {remote_sha[:12]}; run git fetch origin --prune and audit again")


def is_patch_equivalent(repo: Path, compare_ref: str, branch: str) -> bool:
    proc = run_git(repo, "cherry", compare_ref, branch)
    if proc.returncode != 0:
        return False
    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    return bool(lines) and all(ln.startswith("- ") for ln in lines)


def dirty_files(wt: Path) -> list[str]:
    proc = run_git(wt, "status", "--porcelain")
    files: list[str] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1]
        files.append(path_part.replace("\\", "/"))
    return sorted(set(files))


def branch_changed_files(wt: Path, base: str) -> list[str]:
    proc = run_git(wt, "diff", "--name-only", f"{base}...HEAD")
    if proc.returncode != 0:
        return []
    return sorted({ln.strip().replace("\\", "/") for ln in proc.stdout.splitlines() if ln.strip()})


def divergence(wt: Path, base: str) -> tuple[int, int]:
    proc = run_git(wt, "rev-list", "--left-right", "--count", f"{base}...HEAD")
    if proc.returncode != 0:
        return (0, 0)
    parts = proc.stdout.strip().split()
    return (int(parts[0]), int(parts[1])) if len(parts) == 2 else (0, 0)


def dry_run_merge(repo: Path, base: str, branch: str) -> tuple[bool | None, str]:
    if branch in (base, "(detached)"):
        return (None, "base/detached")
    proc = run_git(repo, "merge-tree", "--write-tree", "--messages", base, branch)
    if proc.returncode == 0:
        return (True, "clean")
    lines = [ln for ln in proc.stdout.splitlines() if "CONFLICT" in ln]
    note = "; ".join(lines[:3]) if lines else proc.stderr.strip()[:120] or "conflicts"
    return (False, note)


def batch_read_git_files(repo: Path, compare_ref: str, rel_paths: list[str]) -> dict[str, str]:
    """Read multiple blobs at compare_ref in a single `git cat-file --batch` process."""
    if not rel_paths:
        return {}
    specs = "\n".join(f"{compare_ref}:{p}" for p in rel_paths) + "\n"
    proc = subprocess.run(
        ["git", "--no-pager", "-C", str(repo), "cat-file", "--batch"],
        input=specs.encode("utf-8"),
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return {}
    data = proc.stdout
    out: dict[str, str] = {}
    pos = 0
    for rel in rel_paths:
        nl = data.find(b"\n", pos)
        if nl == -1:
            break
        header = data[pos:nl].decode("utf-8", errors="replace").strip()
        pos = nl + 1
        parts = header.split()
        if len(parts) >= 3 and parts[1] == "blob" and parts[2].isdigit():
            size = int(parts[2])
            blob = data[pos : pos + size]
            pos += size + 1
            out[rel] = blob.decode("utf-8", errors="replace")
    return out


def audit_git_hygiene(
    repo: Path,
    base: str,
    compare_ref: str,
    local_base_behind: int,
    worktrees: list[tuple[Path, str, str, bool]],
    worktree_reports: list[WorktreeReport],
) -> GitHygieneReport:
    hygiene = GitHygieneReport(
        remote_host=detect_remote_host(repo),
        compare_ref=compare_ref,
        local_base_behind_remote=local_base_behind,
    )
    checked_out = {branch for _, branch, _, _ in worktrees if branch != "(detached)"}
    primary_wt = worktrees[0][0].resolve() if worktrees else repo.resolve()

    merged_local_proc = run_git(repo, "branch", "--merged", compare_ref, "--format=%(refname:short)")
    merged_local_set = (
        {ln.strip() for ln in merged_local_proc.stdout.splitlines() if ln.strip()}
        if merged_local_proc.returncode == 0
        else set()
    )

    all_local_proc = run_git(
        repo,
        "for-each-ref",
        "refs/heads",
        "--format=%(refname:short)\t%(upstream:short)\t%(upstream:trackshort)",
    )
    for line in all_local_proc.stdout.splitlines():
        parts = line.split("\t")
        if not parts or not parts[0].strip():
            continue
        branch = parts[0].strip()
        upstream = parts[1].strip() if len(parts) > 1 else ""
        if branch == base or branch in checked_out:
            continue
        if branch in merged_local_set:
            hygiene.merged_local_branches.append(branch)
        elif is_patch_equivalent(repo, compare_ref, branch):
            hygiene.merged_local_branches.append(f"{branch} (patch-equivalent)")
        else:
            ahead_proc = run_git(repo, "rev-list", "--count", f"{compare_ref}..{branch}")
            ahead_n = ahead_proc.stdout.strip() if ahead_proc.returncode == 0 else "?"
            tag = f"ahead {ahead_n}, no upstream" if not upstream else f"ahead {ahead_n}, tracks {upstream}"
            hygiene.unmerged_local_orphans.append(f"{branch} ({tag})")

    merged_remote_proc = run_git(repo, "branch", "-r", "--merged", compare_ref, "--format=%(refname:short)")
    merged_remote_set = (
        {ln.strip() for ln in merged_remote_proc.stdout.splitlines() if ln.strip()}
        if merged_remote_proc.returncode == 0
        else set()
    )

    all_remote_proc = run_git(repo, "for-each-ref", "refs/remotes/origin", "--format=%(refname:short)")
    for line in all_remote_proc.stdout.splitlines():
        ref = line.strip()
        if not ref or ref in ("origin", "origin/HEAD", f"origin/{base}"):
            continue
        short = ref.removeprefix("origin/")
        if short in checked_out:
            continue
        if ref in merged_remote_set:
            hygiene.merged_remote_branches.append(ref)
        else:
            hygiene.unmerged_remote_branches.append(ref)

    dirty_by_path = {Path(w.path).resolve(): len(w.dirty_files) for w in worktree_reports}
    for wt_path, branch, head, prunable in worktrees:
        resolved = wt_path.resolve()
        if prunable:
            hygiene.prunable_worktrees.append(f"{wt_path} ({branch})")
            continue
        if resolved == primary_wt or dirty_by_path.get(resolved, 1) > 0:
            continue
        if branch in merged_local_set or (
            branch == "(detached)"
            and run_git(repo, "merge-base", "--is-ancestor", head, compare_ref).returncode == 0
        ):
            hygiene.idle_merged_worktrees.append(f"{wt_path} ({branch} @ {head[:12]})")

    hygiene.merged_local_branches.sort()
    hygiene.merged_remote_branches.sort()
    hygiene.unmerged_local_orphans.sort()
    hygiene.unmerged_remote_branches.sort()
    hygiene.idle_merged_worktrees.sort()
    hygiene.prunable_worktrees.sort()
    return hygiene
