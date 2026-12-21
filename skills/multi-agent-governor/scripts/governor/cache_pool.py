"""Read-only inventory of host-selected, repository-scoped build output slots."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat

from .git_ops import run_git
from .models import CacheSlot, DiskHealthReport


def linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def footprint(path: Path, max_entries: int = 50_000) -> tuple[int, bool]:
    """Logical bytes, plus whether the count is only a lower bound."""
    total = 0
    partial = False
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            if linked(current.lstat()):
                partial = True
                continue
            with os.scandir(current) as entries:
                for entry in entries:
                    if not max_entries:
                        return total, True
                    max_entries -= 1
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        partial = True
                        continue
                    if linked(info):
                        partial = True
                    elif stat.S_ISDIR(info.st_mode):
                        stack.append(Path(entry.path))
                    elif stat.S_ISREG(info.st_mode):
                        total += info.st_size
        except OSError:
            partial = True
    return total, partial


def pool_path(repo: Path, root: Path) -> Path:
    if not root.is_absolute() or not root.is_dir() or root.resolve(strict=True) != root:
        raise ValueError("Cache root must be an existing absolute, non-linked directory")
    result = run_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if result.returncode or not result.stdout.strip():
        raise ValueError("Cannot identify the shared Git directory")
    identity = os.path.normcase(str(Path(result.stdout.strip()).resolve(strict=True)))
    key = hashlib.sha256(os.fsencode(identity)).hexdigest()[:20]
    return root / f"governor-{key}"


def check_directory(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if linked(info) or not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Not a private cache directory: {path}")
    return True


def inspect_slot(slot: Path, live: dict[Path, str], *, measure: bool = True) -> CacheSlot:
    output = slot / "output"
    lease = slot / "lease"
    exists = check_directory(slot)
    size, partial = footprint(output) if exists and check_directory(output) and measure else (0, False)
    row = CacheSlot(str(output), "available", size, partial)
    if not exists or not check_directory(lease):
        return row
    files = list(lease.iterdir())
    if len(files) != 1 or not re.fullmatch("[0-9a-f]{32}", files[0].name):
        raise ValueError(f"Incomplete cache lease: {lease}")
    record = files[0]
    info = record.lstat()
    if linked(info) or not stat.S_ISREG(info.st_mode) or info.st_size > 16384:
        raise ValueError(f"Invalid cache lease file: {lease}")
    data = json.loads(record.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(
        isinstance(data.get(k), str) and data[k] for k in ("worktree", "branch", "worker")
    ):
        raise ValueError(f"Invalid owner in {lease}")
    row.worktree, row.branch, row.lease = data["worktree"], data["branch"], record.name
    row.worker = data["worker"]
    branch = live.get(Path(row.worktree))
    row.state = "orphaned" if branch is None else "leased" if branch == row.branch else "owner-changed"
    return row


def audit_pool(
    report: DiskHealthReport, repo: Path, root: Path, live: dict[Path, str], limit: int,
    *, measure: bool = True,
) -> None:
    try:
        if not 1 <= limit <= 128:
            raise ValueError("External cache pools support 1 to 128 heavy slots")
        pool = pool_path(repo, root)
        report.cache_pool = str(pool)
        free = shutil.disk_usage(root).free / 1024**3
        report.disk_free_gib[str(root)] = round(free, 2)
        report.low_space |= free < report.min_free_gb
        names = {f"slot-{n}" for n in range(1, limit + 1)}
        if check_directory(pool):
            if measure and check_directory(pool / "claiming"):
                raise ValueError(f"Claim in progress or interrupted at {pool}")
            names.update(p.name for p in pool.iterdir() if re.fullmatch(r"slot-[1-9]\d*", p.name))
        for name in sorted(names):
            row = inspect_slot(pool / name, live, measure=measure)
            if int(name[5:]) > limit and row.state == "available":
                row.state = "retired"
            report.cache_slots.append(row)
            if row.partial:
                report.partial_scans.append(row.path)
    except (OSError, RuntimeError, ValueError) as exc:
        report.errors.append(f"Cache pool unavailable at {root}: {exc}")
