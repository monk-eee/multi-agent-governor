# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Coordinator-only cache reservations. Never delete build output or a worktree."""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))

from governor.cache_pool import audit_pool, check_directory, inspect_slot, pool_path
from governor.extensions import load_repo_config
from governor.git_ops import list_worktrees
from governor.models import DiskHealthReport
from governor.resources import resource_limits


def claim(repo: Path, root: Path, worktree: Path, worker: str) -> dict[str, str]:
    if not worker.strip() or not worker.isprintable() or len(worker) > 128:
        raise ValueError("Expected a worker name of 1-128 printable characters")
    live = {p.resolve(): branch for p, branch, _, stale in list_worktrees(repo)
            if not stale and p.is_dir()}
    worktree = worktree.resolve(strict=True)
    if worktree not in live:
        raise ValueError("Not a live worktree of this repository")
    pool = pool_path(repo, root)
    pool.mkdir(mode=0o700, exist_ok=True)
    check_directory(pool)
    lock = pool / "claiming"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise ValueError("Concurrent or interrupted claim; refresh the audit") from exc
    try:
        return _reserve(repo, root, worktree, worker, live)
    finally:
        lock.rmdir()


def _reserve(repo: Path, root: Path, worktree: Path, worker: str,
             live: dict[Path, str]) -> dict[str, str]:
    config = load_repo_config(repo)
    report = DiskHealthReport(min_free_gb=float(config.get("min_free_gb", 25)))
    if not math.isfinite(report.min_free_gb) or report.min_free_gb < 0:
        raise ValueError("min_free_gb must be finite and non-negative")
    audit_pool(report, repo, root, live, resource_limits(config)["max_heavy"], measure=False)
    if report.errors or report.low_space:
        raise ValueError("; ".join(report.errors) or "Cache volume below free-space threshold")
    if any(row.worker == worker or (row.worktree and Path(row.worktree) == worktree)
           for row in report.cache_slots):
        raise ValueError("Worker or worktree already has a lease; reconcile it before claiming again")
    for row in report.cache_slots:
        if row.state != "available":
            continue
        output = Path(row.path)
        slot = output.parent
        slot.mkdir(mode=0o700, exist_ok=True)
        check_directory(slot)
        lease = slot / "lease"
        try:
            lease.mkdir(mode=0o700)
        except FileExistsError as exc:
            raise ValueError("Concurrent claim; refresh the audit") from exc
        token = uuid.uuid4().hex
        owner = {"worktree": str(worktree), "branch": live[worktree], "worker": worker}
        # A crash leaves an incomplete lease, not a slot another build may enter.
        with (lease / token).open("x", encoding="utf-8") as stream:
            json.dump(owner, stream)
        output.mkdir(exist_ok=True)
        check_directory(output)
        return {**owner, "slot": slot.name, "lease": token, "path": str(output)}
    raise ValueError("No available cache slot; defer the build")


def release(repo: Path, root: Path, name: str, token: str) -> None:
    if not re.fullmatch(r"slot-[1-9][0-9]*", name):
        raise ValueError("Invalid cache slot")
    pool = pool_path(repo, root)
    check_directory(pool)
    slot = pool / name
    row = inspect_slot(slot, {}, measure=False)
    if not row.lease or token != row.lease:
        raise ValueError("Lease changed or missing; refusing release")
    # A delayed release can never unlink a newer owner's differently named record.
    (slot / "lease" / row.lease).unlink()
    (slot / "lease").rmdir()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--cache-root", type=Path, default=os.getenv("MAG_CACHE_ROOT"))
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("claim")
    start.add_argument("worktree", type=Path)
    start.add_argument("--worker", required=True)
    end = commands.add_parser("release")
    end.add_argument("slot")
    end.add_argument("lease")
    end.add_argument("--confirmed-idle", required=True, action="store_true")
    args = parser.parse_args()
    if not args.cache_root:
        parser.error("Specify --cache-root or MAG_CACHE_ROOT")
    try:
        if args.action == "claim":
            print(json.dumps(claim(args.repo, args.cache_root, args.worktree, args.worker)))
        else:
            release(args.repo, args.cache_root, args.slot, args.lease)
            print(json.dumps({"released": args.slot}))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
