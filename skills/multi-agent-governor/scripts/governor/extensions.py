"""Per-repo `.github/governor.json` extensions, extra checks, tallies, and conformance manifests."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess

from .git_ops import batch_read_git_files
from .models import ConformanceReport, ExtraCheckResult, TallyReport

ADR_UNVERIFIED_RE = re.compile(r"(?i)\b(not documented|unverified|still a guess|unknown)\b")


def load_repo_config(repo: Path, *, ref: str | None = None) -> dict[str, object]:
    path = ".github/governor.json"
    if ref is None:
        cfg_path = repo / path
        if not cfg_path.is_file():
            return {}
        source = str(cfg_path)
        try:
            content = cfg_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"invalid {source}: {exc}") from exc
    else:
        source = f"{ref}:{path}"
        content = batch_read_git_files(repo, ref, [path]).get(path)
        if content is None:
            return {}
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid {source}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"{source} must be a JSON object")
    return data


def audit_conformance(repo: Path) -> tuple[list[ConformanceReport], list[str]]:
    reports: list[ConformanceReport] = []
    conf_dir = repo / "specs" / "conformance"
    if conf_dir.is_dir():
        for path in sorted(conf_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            ops = data.get("operations", [])
            counts: dict[str, int] = defaultdict(int)
            for op in ops:
                state = str(op.get("state") or op.get("status") or "unknown")
                counts[state] += 1
            reports.append(
                ConformanceReport(
                    service=path.stem,
                    total=len(ops),
                    states=dict(sorted(counts.items())),
                )
            )
    adr_unverified: list[str] = []
    adr_dir = repo / "docs" / "adr.d"
    if adr_dir.is_dir():
        for adr in sorted(adr_dir.glob("[0-9]*.md")):
            text = adr.read_text(encoding="utf-8", errors="replace")
            if ADR_UNVERIFIED_RE.search(text):
                adr_unverified.append(f"docs/adr.d/{adr.name}")
    return reports, adr_unverified


def run_extra_checks(repo: Path, config: dict[str, object]) -> list[ExtraCheckResult]:
    results: list[ExtraCheckResult] = []
    checks = config.get("extra_checks", [])
    if not isinstance(checks, list):
        return results
    for entry in checks:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "unnamed"))
        when_exists = entry.get("when_exists")
        if isinstance(when_exists, str) and not (repo / when_exists).exists():
            results.append(
                ExtraCheckResult(name=name, ok=True, summary=f"skipped ({when_exists} not present)")
            )
            continue
        command = entry.get("command")
        if not isinstance(command, list) or not all(isinstance(x, str) for x in command):
            results.append(ExtraCheckResult(name=name, ok=False, summary="invalid command list"))
            continue
        proc = subprocess.run(
            command,
            cwd=str(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        output = (proc.stdout or proc.stderr).strip().splitlines()
        summary = output[-1][:140] if output else f"exit={proc.returncode}"
        results.append(ExtraCheckResult(name=name, ok=proc.returncode == 0, summary=summary))
    return results


def run_tallies(repo: Path, config: dict[str, object]) -> list[TallyReport]:
    reports: list[TallyReport] = []
    tallies = config.get("tallies", [])
    if not isinstance(tallies, list):
        return reports
    for entry in tallies:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name", "tally"))
        rel_path = str(entry.get("path", ""))
        items_key = str(entry.get("items_key", "entries"))
        cat_key = str(entry.get("category_key", "category"))
        full = repo / rel_path
        if not rel_path or not full.is_file():
            continue
        try:
            data = json.loads(full.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        items = data.get(items_key, []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            continue
        counts: dict[str, int] = defaultdict(int)
        for item in items:
            if isinstance(item, dict):
                counts[str(item.get(cat_key, "uncategorized"))] += 1
        reports.append(
            TallyReport(
                name=name,
                path=rel_path,
                total=len(items),
                by_category=dict(sorted(counts.items())),
            )
        )
    return reports
