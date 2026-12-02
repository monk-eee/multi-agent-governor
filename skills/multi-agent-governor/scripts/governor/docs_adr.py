"""Gate 6: Doc & ADR housekeeping plus README workflow badge hygiene."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
import re

from .git_ops import batch_read_git_files, run_git
from .models import DocsAdrReport, WorktreeReport

ADR_NUM_RE = re.compile(r"^(\d{3,4})[-_].+\.md$", re.IGNORECASE)
ADR_STATUS_RE = re.compile(
    r"(?im)^(?:\s*[-*]\s*)?(?:\*\*)?Status(?:\*\*)?\s*:\s*(?:\*\*)?\s*([A-Za-z][A-Za-z0-9 _/-]*)"
)
STALE_ADR_STATUSES = frozenset({"proposed", "draft", "wip", "tbd", "pending"})
STALE_UNRELEASED_CLAIM_RE = re.compile(
    r"(?i)\b(no\s+`?v\*?`?\s+release\s+tags?\s+have\s+been\s+published\s+yet|"
    r"no\s+releases?\s+have\s+been\s+published\s+yet|"
    r"no\s+github\s+releases?\s+yet|"
    r"not\s+yet\s+released\s+on\s+github)\b"
)
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
GH_BADGE_RE = re.compile(
    r"https://github\.com/[^/\s]+/[^/\s]+/actions/workflows/([^/\s?]+)/badge\.svg(\?[^\s)\"]*)?",
    re.IGNORECASE,
)
DEFAULT_VERSION_PIN_DOCS = (
    "README.md", "docs/integrations.md", "docs/migrating-from-azurite.md",
    "docs/releases.md", "docs/testcontainers.md",
)
VERSION_PIN_YAML = (".github/workflows/release-smoke.yml", ".github/actions/setup/action.yml")
_NUMBER = r"(?:0|[1-9][0-9]*)"
_PRE_ID = rf"(?:{_NUMBER}|[0-9]*[a-zA-Z-][a-zA-Z0-9-]*)"
_SEMVER = (
    rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}(?:-{_PRE_ID}(?:\.{_PRE_ID})*)?"
    r"(?:\+[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*)?"
)
VERSION_TAG_RE = re.compile(rf"v{_SEMVER}")
_PIN = rf"""[`'"]?(?<![\w.+-])v?(?P<version>{_SEMVER})(?![\w+-]|\.[\w-])"""
DOC_PIN_RE = re.compile(
    r"(?:\bcurrently\b.*?|\bghcr\.io/[\w./-]+:|@(?=v)|\breleases/(?:tag|download)/(?=v)|"
    r"(?<![\w-])version\s*:\s*)" + _PIN, re.IGNORECASE | re.ASCII,
)
YAML_PIN_RE = re.compile(r"(?:\bdefault\s*:\s*|\bfor example,?\s+)" + _PIN, re.IGNORECASE | re.ASCII)
UNPUBLISHED_PIN_RE = re.compile(r"\bnot\s+a\s+published\s+" + _PIN, re.IGNORECASE | re.ASCII)
HISTORY_RE = re.compile(r"upgrade|fixture|predates|historical|changelog|\bbaseline\b|--from-version", re.I)
HISTORY_HEADING_RE = re.compile(r"\b(?:historical|fixtures?|changelog|baselines?|upgrade[- ]rehearsals?)\b", re.I)


def _semver_sort_key(tag: str) -> tuple[int, int, int, tuple[tuple[int, int | str], ...]]:
    if not VERSION_TAG_RE.fullmatch(tag):
        return (-1, -1, -1, ())
    core, sep, pre = tag[1:].partition("+")[0].partition("-")
    major, minor, patch = map(int, core.split("."))
    # Numeric prerelease identifiers precede text; a final release follows both.
    suffix = tuple((0, int(p)) if p.isdigit() else (1, p) for p in pre.split(".")) if sep else ((2, ""),)
    return major, minor, patch, suffix


def find_adr_dir(repo: Path, config: dict[str, object]) -> Path | None:
    custom = config.get("adr_dir")
    candidates = [custom] if isinstance(custom, str) and custom else []
    candidates.extend(["docs/adr.d", "docs/adr", "docs/adrs", "adr"])
    for rel in candidates:
        candidate = repo / rel
        if candidate.is_dir():
            return candidate
    return None


def strip_fenced_code_blocks(text: str) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    in_fence = False
    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if not in_fence:
            lines.append((idx, line))
    return lines


def audit_readme_badges(repo: Path, compare_ref: str, base: str) -> list[str]:
    """Flag GitHub Actions workflow badges in README.md missing event=push filtering."""
    blobs = batch_read_git_files(repo, compare_ref, ["README.md"])
    text = blobs.get("README.md")
    if text is None:
        readme = repo / "README.md"
        if not readme.is_file():
            return []
        text = readme.read_text(encoding="utf-8", errors="replace")

    warnings: list[str] = []
    for lineno, line in strip_fenced_code_blocks(text):
        for wf_file, query in GH_BADGE_RE.findall(line):
            q = (query or "").lower()
            if "event=push" not in q:
                if "release" in wf_file.lower():
                    hint = "?event=push"
                else:
                    hint = f"?branch={base}&event=push"
                warnings.append(
                    f"README.md:{lineno} badge `{wf_file}` lacks `event=push` (use `{hint}` so PR/dispatch runs cannot taint the badge)"
                )
    return warnings


def audit_docs_and_adrs(
    repo: Path,
    compare_ref: str,
    config: dict[str, object],
    worktree_reports: list[WorktreeReport],
) -> DocsAdrReport:
    report = DocsAdrReport()
    adr_dir = find_adr_dir(repo, config)
    adr_rel_prefix = ""
    if adr_dir is not None:
        adr_rel_prefix = adr_dir.relative_to(repo).as_posix()
        report.adr_dir = adr_rel_prefix

        tree_proc = run_git(repo, "ls-tree", "--name-only", compare_ref, f"{adr_rel_prefix}/")
        if tree_proc.returncode == 0 and tree_proc.stdout.strip():
            adr_names = sorted(
                Path(line.strip()).name
                for line in tree_proc.stdout.splitlines()
                if ADR_NUM_RE.match(Path(line.strip()).name)
            )
            read_from_git = True
        else:
            adr_names = sorted(p.name for p in adr_dir.glob("*.md") if ADR_NUM_RE.match(p.name))
            read_from_git = False

        report.adr_count = len(adr_names)
        by_num: dict[int, list[str]] = defaultdict(list)
        status_counts: dict[str, int] = defaultdict(int)

        git_texts: dict[str, str] = {}
        if read_from_git:
            batch_paths = [f"{adr_rel_prefix}/{name}" for name in adr_names]
            batch_paths.extend([f"{adr_rel_prefix}/README.md", f"{adr_rel_prefix}/INDEX.md"])
            git_texts = batch_read_git_files(repo, compare_ref, batch_paths)

        for name in adr_names:
            m = ADR_NUM_RE.match(name)
            if not m:
                continue
            num = int(m.group(1))
            by_num[num].append(name)
            rel = f"{adr_rel_prefix}/{name}"
            text = (
                git_texts.get(rel, "")
                if read_from_git
                else (adr_dir / name).read_text(encoding="utf-8", errors="replace")
            )
            sm = ADR_STATUS_RE.search(text[:2000])
            status_val = sm.group(1).strip() if sm else "Missing"
            primary = status_val.split("(")[0].strip().rstrip(".")
            status_counts[primary] += 1
            if primary.lower() in STALE_ADR_STATUSES:
                report.stale_proposed_adrs.append(f"{rel} ({primary})")

        report.adr_status_counts = dict(sorted(status_counts.items()))
        if by_num:
            hi = max(by_num)
            report.missing_adr_numbers = [n for n in range(1, hi + 1) if n not in by_num]
            for num, names in sorted(by_num.items()):
                if len(names) > 1:
                    report.duplicate_adr_numbers.append(f"{num:04d}: {', '.join(names)}")

        for index_name in ("README.md", "INDEX.md"):
            idx_rel = f"{adr_rel_prefix}/{index_name}"
            if read_from_git:
                if idx_rel not in git_texts:
                    continue
                idx_text = git_texts[idx_rel]
            else:
                idx_path = adr_dir / index_name
                if not idx_path.is_file():
                    continue
                idx_text = idx_path.read_text(encoding="utf-8", errors="replace")

            linked_targets: set[str] = set()
            for _, line in strip_fenced_code_blocks(idx_text):
                for target in MD_LINK_RE.findall(line):
                    clean = target.split("#", 1)[0].split("?", 1)[0]
                    if not clean or "://" in clean or clean.startswith("mailto:"):
                        continue
                    fname = Path(clean).name
                    if ADR_NUM_RE.match(fname):
                        linked_targets.add(fname)
                        if fname not in adr_names:
                            report.broken_adr_index_links.append(f"{idx_rel} -> {clean}")
            for name in adr_names:
                if name not in linked_targets:
                    report.unindexed_adrs.append(f"{adr_rel_prefix}/{name}")
            break

        wt_adr_nums: dict[int, list[str]] = defaultdict(list)
        for wt in worktree_reports:
            touched = sorted(set(wt.dirty_files) | set(wt.branch_files))
            for rel in touched:
                if not rel.startswith(f"{adr_rel_prefix}/"):
                    continue
                fname = Path(rel).name
                m = ADR_NUM_RE.match(fname)
                if m:
                    wt_adr_nums[int(m.group(1))].append(f"{wt.branch}:{fname}")
        for num, owners in sorted(wt_adr_nums.items()):
            distinct_branches = {o.split(":", 1)[0] for o in owners}
            if len(distinct_branches) > 1:
                report.cross_worktree_adr_collisions.append(f"{num:04d}: {', '.join(owners)}")

    tags_proc = run_git(repo, "tag", "-l", "v*")
    tags_proc.check_returncode()
    release_tags = sorted(tags_proc.stdout.splitlines(), key=_semver_sort_key)
    latest_tag = release_tags[-1] if release_tags else ""

    md_files: list[Path] = []
    for top_name in ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "AGENTS.md"):
        p = repo / top_name
        if p.is_file():
            md_files.append(p)
    docs_dir = repo / "docs"
    if docs_dir.is_dir():
        md_files.extend(sorted(docs_dir.rglob("*.md")))

    for md_path in md_files:
        rel_md = md_path.relative_to(repo).as_posix()
        try:
            text = md_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in strip_fenced_code_blocks(text):
            for target in MD_LINK_RE.findall(line):
                clean = target.split("#", 1)[0].split("?", 1)[0]
                if not clean or "://" in clean or clean.startswith(("mailto:", "<")):
                    continue
                resolved = (md_path.parent / clean).resolve()
                if not resolved.exists():
                    report.broken_doc_links.append(f"{rel_md}:{lineno} -> {target}")
            if release_tags and STALE_UNRELEASED_CLAIM_RE.search(line):
                report.stale_release_claims.append(
                    f"{rel_md}:{lineno} (tags exist: {latest_tag}): {line.strip()[:100]}"
                )

    changelog = repo / "CHANGELOG.md"
    if changelog.is_file() and release_tags:
        cl_text = changelog.read_text(encoding="utf-8", errors="replace")
        latest_ver = release_tags[-1].lstrip("v")
        if re.search(rf"(?im)^##\s*\[?{re.escape(latest_ver)}\]?\s*-\s*Unreleased\b", cl_text):
            report.changelog_issues.append(
                f"CHANGELOG.md still marks released tag {release_tags[-1]} as Unreleased"
            )

    _audit_release_pins(repo, config, release_tags, report)
    _audit_agents_md_freshness(repo, compare_ref, config, release_tags, report)

    report.broken_doc_links = report.broken_doc_links[:25]
    return report


def _doc_pin_lines(text: str) -> Iterator[tuple[int, str]]:
    # Headings inside code are examples, not changes of section.
    headings = {
        n: (len(m[1]), m[2]) for n, line in strip_fenced_code_blocks(text)
        if (m := re.match(r"^ {0,3}(#{1,6})[ \t]+(.+)", line))
    }
    history_depth = 0
    for n, line in enumerate(text.splitlines(), 1):
        if n in headings:
            depth, title = headings[n]
            if not history_depth or depth <= history_depth:
                history_depth = depth if HISTORY_HEADING_RE.search(title) else 0
        if not history_depth:
            yield n, line


def _audit_release_pins(
    repo: Path, config: dict[str, object], tags: list[str], report: DocsAdrReport
) -> None:
    if len(tags) < 2:
        return
    latest = tags[-1]
    latest_key = _semver_sort_key(latest)
    older = {t[1:] for t in tags if VERSION_TAG_RE.fullmatch(t) and _semver_sort_key(t) < latest_key}
    if not older:
        return

    docs = config.get("version_pin_docs", list(DEFAULT_VERSION_PIN_DOCS))
    if not isinstance(docs, list) or not all(isinstance(p, str) and p.strip() for p in docs):
        raise ValueError("version_pin_docs must be a list of repository-relative file paths")
    targets = {Path(p): DOC_PIN_RE for p in docs}
    targets.update({Path(p): YAML_PIN_RE for p in VERSION_PIN_YAML})
    root = repo.resolve()
    for rel, pattern in targets.items():
        path = root / rel
        if rel.is_absolute() or not path.resolve().is_relative_to(root):
            raise ValueError(f"release pin scan path must be inside the repository (version_pin_docs): {rel}")
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = _doc_pin_lines(text) if pattern is DOC_PIN_RE else enumerate(text.splitlines(), 1)
        for lineno, line in lines:
            # A current pin and an unrelated historical note can share a Markdown paragraph.
            sentences = [s for s in re.split(r"(?<=[.!?])\s+", line) if not HISTORY_RE.search(s)]
            pins = {m["version"] for s in sentences for m in pattern.finditer(s)} & older
            denied = pattern is DOC_PIN_RE and any(
                m["version"] == latest[1:] for s in sentences for m in UNPUBLISHED_PIN_RE.finditer(s)
            )
            reasons = []
            if pins:
                reasons.append("pins " + ", ".join(sorted(f"v{v}" for v in pins)))
            if denied:
                reasons.append("describes the tagged release as unpublished")
            if reasons:
                report.stale_release_claims.append(
                    f"{rel.as_posix()}:{lineno} (latest tag is {latest}; {'; '.join(reasons)}): {line.strip()[:100]}"
                )


def _audit_agents_md_freshness(
    repo: Path,
    compare_ref: str,
    config: dict[str, object],
    release_tags: list[str],
    report: DocsAdrReport,
) -> None:
    """Audit AGENTS.md (or .github/copilot-instructions.md) for commit/release/governor drift."""
    candidates = ("AGENTS.md", ".github/copilot-instructions.md")
    pointers = (".github/governor.json", ".github/governor.md")
    blobs = batch_read_git_files(repo, compare_ref, [*candidates, *pointers])
    target_rel = next((c for c in candidates if c in blobs), None)
    if target_rel is None:
        return

    max_stale = config.get("agents_md_max_stale_commits", 50)
    if not isinstance(max_stale, int) or isinstance(max_stale, bool) or max_stale < 0:
        raise ValueError("agents_md_max_stale_commits must be a non-negative integer")
    report.agents_md_path = target_rel
    last_proc = run_git(repo, "log", "-1", "--format=%H", compare_ref, "--", target_rel)
    last_proc.check_returncode()
    last_sha = last_proc.stdout.strip()
    if not last_sha:
        raise RuntimeError(f"could not find the last edit to {target_rel} at {compare_ref}")
    count = run_git(repo, "rev-list", "--count", f"{last_sha}..{compare_ref}")
    count.check_returncode()
    stale = int(count.stdout.strip())
    report.agents_md_commits_stale = stale
    if stale >= max_stale:
        report.agents_md_warnings.append(
            f"{target_rel} has not been updated in {stale} commits (threshold: {max_stale}); "
            "review it and route any changes through a refresh PR"
        )
    elif stale >= 10 and release_tags:
        merged = run_git(repo, "tag", "--list", "--merged", compare_ref, "v*")
        merged.check_returncode()
        reachable = set(merged.stdout.splitlines())
        latest_tag = next((t for t in reversed(release_tags) if t in reachable), None)
        if latest_tag:
            ancestor = run_git(repo, "merge-base", "--is-ancestor", f"refs/tags/{latest_tag}", last_sha)
            if ancestor.returncode == 1:
                report.agents_md_warnings.append(
                    f"{target_rel} has not been updated since before {latest_tag} ({stale} commits since last edit)"
                )
            else:
                ancestor.check_returncode()

    pointer = next((p for p in pointers if p in blobs), None)
    if pointer and "governor" not in blobs[target_rel].casefold():
        report.agents_md_warnings.append(
            f"{target_rel} does not reference {pointer} or multi-agent-governor"
        )
