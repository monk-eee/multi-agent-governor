"""Gate 4: Multi-language safety scans, hotspots, structural/duplication health, and disk guardrails."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import re
import shutil

from .git_ops import batch_read_git_files, run_git
from .models import DiskHealthReport, StructureReport

DEP_FILES = frozenset(
    {
        "Cargo.toml",
        "pyproject.toml",
        "package.json",
        "go.mod",
        "Directory.Packages.props",
    }
)
SOURCE_EXTS = frozenset({".rs", ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".cs"})
BUILD_CACHE_DIRS = ("target", "node_modules", ".venv", "obj", "bin")

# Multi-language safety patterns scanned on added non-test lines.
RUST_SAFETY_RE = re.compile(r"\b(unwrap|expect|panic!|todo!|unimplemented!)\s*\(|\bunsafe\s*\{")
RUST_ALLOW_RE = re.compile(r"#\s*\[allow\(")
PY_BARE_EXCEPT_RE = re.compile(r"^\s*except\s*:")
PY_PIP_INSTALL_RE = re.compile(r"\bpip\s+install\b")
TS_SAFETY_RE = re.compile(r"@ts-ignore\b|@ts-nocheck\b|\bas\s+any\b|eslint-disable(?!-next-line\s+\S+\s+--)")
CS_SAFETY_RE = re.compile(r"\.(Result|Wait\(\))(?:\b|$)|catch\s*\{\s*\}|#pragma\s+warning\s+disable\b")
GO_SAFETY_RE = re.compile(r"\bpanic\s*\(|^\s*_\s*=\s*[a-zA-Z0-9_.]+\(")

TRIVIAL_HELPER_NAMES = frozenset(
    {
        "main",
        "new",
        "default",
        "fmt",
        "from",
        "into",
        "run",
        "parse",
        "build",
        "open",
        "close",
        "get",
        "set",
        "list",
        "read",
        "write",
        "delete",
        "create",
        "update",
        "check",
        "init",
        "load",
        "save",
        "validate",
        "handle",
        "dispatch",
        "tests",
        "setup",
        "teardown",
        "is_empty",
        "len",
        "as_str",
        "name",
        "status",
        "error",
        "ok",
    }
)
HELPER_DEF_RE = re.compile(
    r"^(?:pub(?:\([^)]*\))?\s+)?(?:export\s+)?(?:async\s+)?"
    r"(?:fn|def|function|func)\s+([A-Za-z_][A-Za-z0-9_]{2,})\s*\(",
    re.MULTILINE,
)


def is_test_path(rel_path: str) -> bool:
    lower = rel_path.lower().replace("\\", "/")
    parts = lower.split("/")
    fname = parts[-1] if parts else lower
    return (
        lower.startswith("tests/")
        or "/tests/" in lower
        or "/__tests__/" in lower
        or fname.endswith(("_test.rs", "tests.rs", "_test.go", ".test.ts", ".test.tsx", ".test.js", ".spec.ts", ".spec.js", "tests.cs"))
        or fname.startswith("test_")
        or any(p.endswith(".tests") for p in parts[:-1])
    )


def scan_diff_safety(wt: Path, base: str) -> list[str]:
    hits: list[str] = []
    for diff_args in (["diff", "-U0", "HEAD"], ["diff", "-U0", f"{base}...HEAD"]):
        proc = run_git(wt, *diff_args)
        if proc.returncode != 0:
            continue
        current_file = ""
        for line in proc.stdout.splitlines():
            if line.startswith("+++ b/"):
                current_file = line.removeprefix("+++ b/").strip()
                continue
            if not line.startswith("+") or line.startswith("+++"):
                continue
            if not current_file or is_test_path(current_file):
                continue
            added = line[1:]
            ext = Path(current_file).suffix.lower()
            if ext == ".rs":
                if RUST_SAFETY_RE.search(added):
                    hits.append(f"{current_file}: {added.strip()[:100]}")
                elif RUST_ALLOW_RE.search(added) and "//" not in added:
                    hits.append(f"{current_file} (uncommented allow): {added.strip()[:100]}")
            elif ext == ".py":
                if PY_BARE_EXCEPT_RE.search(added) or PY_PIP_INSTALL_RE.search(added):
                    hits.append(f"{current_file}: {added.strip()[:100]}")
            elif ext in (".ts", ".tsx", ".js", ".jsx"):
                if TS_SAFETY_RE.search(added):
                    hits.append(f"{current_file}: {added.strip()[:100]}")
            elif ext == ".cs":
                if CS_SAFETY_RE.search(added) and "//" not in added:
                    hits.append(f"{current_file}: {added.strip()[:100]}")
            elif ext == ".go":
                if GO_SAFETY_RE.search(added):
                    hits.append(f"{current_file}: {added.strip()[:100]}")
    return sorted(set(hits))[:25]


def scan_hotspots(wt: Path, files: list[str], threshold: int) -> list[str]:
    hotspots: list[str] = []
    for rel in files:
        if Path(rel).suffix.lower() not in SOURCE_EXTS or is_test_path(rel):
            continue
        full = wt / rel
        if not full.is_file():
            continue
        try:
            with full.open(encoding="utf-8", errors="replace") as handle:
                count = sum(1 for _ in handle)
        except OSError:
            continue
        if count >= threshold:
            hotspots.append(f"{rel} ({count} lines)")
    return sorted(hotspots)


def is_dep_file(rel_path: str) -> bool:
    name = Path(rel_path).name
    return name in DEP_FILES or name.endswith(".csproj")


def audit_structure(
    repo: Path, compare_ref: str, hotspot_threshold: int, config: dict[str, object]
) -> StructureReport:
    shaving_floor = int(hotspot_threshold * 0.90)
    report = StructureReport(
        hotspot_threshold=hotspot_threshold,
        shaving_zone_floor=shaving_floor,
    )
    tree_proc = run_git(repo, "ls-tree", "-r", "--name-only", compare_ref)
    if tree_proc.returncode != 0:
        return report

    code_paths = [
        ln.strip()
        for ln in tree_proc.stdout.splitlines()
        if ln.strip() and Path(ln.strip()).suffix.lower() in SOURCE_EXTS
    ]
    if not code_paths:
        return report

    blobs = batch_read_git_files(repo, compare_ref, code_paths)
    over_items: list[tuple[int, str]] = []
    shaving_items: list[tuple[int, str]] = []
    src_helpers: dict[str, set[str]] = defaultdict(set)
    test_helpers: dict[str, set[str]] = defaultdict(set)

    custom_probes: list[tuple[str, re.Pattern[str], str, int]] = []
    raw_probes = config.get("duplication_probes", [])
    if isinstance(raw_probes, list):
        for entry in raw_probes:
            if not isinstance(entry, dict):
                continue
            pname = str(entry.get("name", "")).strip()
            ppat = str(entry.get("pattern", "")).strip()
            pscope = str(entry.get("scope", "all")).strip().lower()
            pmin = int(entry.get("min_files", 3))
            if not pname or not ppat:
                continue
            try:
                custom_probes.append((pname, re.compile(ppat, re.MULTILINE), pscope, max(2, pmin)))
            except re.error:
                continue
    probe_hits: dict[str, set[str]] = defaultdict(set)

    for rel, text in blobs.items():
        lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
        in_test = is_test_path(rel)
        if in_test:
            report.test_files += 1
            report.test_lines += lines
        else:
            report.source_files += 1
            report.source_lines += lines
            if lines >= hotspot_threshold:
                over_items.append((lines, rel))
            elif lines >= shaving_floor:
                shaving_items.append((lines, rel))

        target_map = test_helpers if in_test else src_helpers
        for m in HELPER_DEF_RE.finditer(text):
            fname = m.group(1)
            if fname in TRIVIAL_HELPER_NAMES or fname.startswith(("test_", "Test")):
                continue
            target_map[fname].add(rel)

        for pname, regex, pscope, _ in custom_probes:
            if (pscope == "src" and in_test) or (pscope == "tests" and not in_test):
                continue
            if regex.search(text):
                probe_hits[pname].add(rel)

    over_items.sort(reverse=True)
    shaving_items.sort(reverse=True)
    report.over_threshold_files = [f"{rel} ({n} lines)" for n, rel in over_items[:15]]
    report.shaving_zone_files = [f"{rel} ({n} lines)" for n, rel in shaving_items[:15]]

    signals: list[tuple[int, str]] = []
    for pname, _, pscope, pmin in custom_probes:
        matched = probe_hits.get(pname, set())
        if len(matched) >= pmin:
            signals.append((len(matched), f"[probe:{pscope}] {pname}: {len(matched)} files"))
    for fname, fset in src_helpers.items():
        if len(fset) >= 3:
            signals.append((len(fset), f"[src] repeated helper `{fname}()` in {len(fset)} files"))
    for fname, fset in test_helpers.items():
        if len(fset) >= 4:
            signals.append((len(fset), f"[tests] repeated helper `{fname}()` in {len(fset)} files"))

    signals.sort(key=lambda item: (-item[0], item[1]))
    report.duplicate_signals = [desc for _, desc in signals[:12]]
    return report


def _dir_size_gb(path: Path, max_entries: int = 50000) -> float:
    total = 0
    count = 0
    stack = [path]
    while stack and count < max_entries:
        cur = stack.pop()
        try:
            with cur.iterdir() as it:
                for entry in it:
                    count += 1
                    if count >= max_entries:
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir():
                            stack.append(entry)
                        else:
                            total += entry.stat().st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return round(total / (1024**3), 2)


def audit_disk_health(
    repo: Path, worktree_paths: list[Path], min_free_gb: float = 25.0
) -> DiskHealthReport:
    report = DiskHealthReport(checked_path=str(repo), min_free_gb=min_free_gb)
    try:
        usage = shutil.disk_usage(repo)
        report.free_gb = round(usage.free / (1024**3), 2)
        report.low_space = report.free_gb < min_free_gb
    except OSError:
        return report

    # Only measure per-worktree build caches when disk space is getting tight (< 2x threshold)
    # so normal cycles stay sub-second on healthy drives.
    if report.free_gb < min_free_gb * 2:
        for wt in worktree_paths:
            wt_total = 0.0
            for dname in BUILD_CACHE_DIRS:
                cand = wt / dname
                if cand.is_dir():
                    wt_total += _dir_size_gb(cand)
            if wt_total >= 0.5:
                report.worktree_cache_gb[wt.name] = round(wt_total, 2)
    return report
