"""Gate 6: Doc & ADR housekeeping plus README workflow badge hygiene."""

from __future__ import annotations

from collections import defaultdict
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
    release_tags = (
        sorted(ln.strip() for ln in tags_proc.stdout.splitlines() if ln.strip())
        if tags_proc.returncode == 0
        else []
    )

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
                    f"{rel_md}:{lineno} (tags exist: {release_tags[-1]}): {line.strip()[:100]}"
                )

    changelog = repo / "CHANGELOG.md"
    if changelog.is_file() and release_tags:
        cl_text = changelog.read_text(encoding="utf-8", errors="replace")
        latest_ver = release_tags[-1].lstrip("v")
        if re.search(rf"(?im)^##\s*\[?{re.escape(latest_ver)}\]?\s*-\s*Unreleased\b", cl_text):
            report.changelog_issues.append(
                f"CHANGELOG.md still marks released tag {release_tags[-1]} as Unreleased"
            )

    report.broken_doc_links = report.broken_doc_links[:25]
    report.stale_release_claims = report.stale_release_claims[:25]
    return report
