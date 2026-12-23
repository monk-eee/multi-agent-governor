"""Typed report dataclasses for the 7-gate multi-agent governance audit."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class WorktreeReport:
    path: str
    branch: str
    head: str
    behind_base: int
    ahead_base: int
    dirty_files: list[str] = field(default_factory=list)
    branch_files: list[str] = field(default_factory=list)
    merge_clean: bool | None = None
    merge_note: str = ""
    safety_hits: list[str] = field(default_factory=list)
    hotspots: list[str] = field(default_factory=list)
    dep_changes: list[str] = field(default_factory=list)
    build_cache_gb: float = 0.0
    head_sha: str = ""


@dataclass
class CacheSlot:
    path: str
    state: str
    bytes: int
    partial: bool
    worktree: str = ""
    branch: str = ""
    lease: str = ""
    worker: str = ""


@dataclass
class DiskHealthReport:
    checked_path: str = ""
    free_gb: float = 0.0
    min_free_gb: float = 25.0
    low_space: bool = False
    worktree_cache_gb: dict[str, float] = field(default_factory=dict)
    disk_free_gib: dict[str, float] = field(default_factory=dict)
    cache_pool: str = ""
    cache_slots: list[CacheSlot] = field(default_factory=list)
    partial_scans: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class ResourceBudget:
    logical_cpus: int | None = None
    busy_cpus: float | None = None
    available_gib: float | None = None
    memory_pressure: str = "unknown"
    active_heavy: int = 0
    max_heavy: int = 0
    new_heavy: int = 0
    jobs_per_build: int = 0
    docker_cpu_percent: float | None = None
    docker_memory_gib: float | None = None
    containers: int | None = None
    reasons: list[str] = field(default_factory=list)


@dataclass
class ConformanceReport:
    service: str
    total: int
    states: dict[str, int]


@dataclass
class ExtraCheckResult:
    name: str
    ok: bool
    summary: str


@dataclass
class TallyReport:
    name: str
    path: str
    total: int
    by_category: dict[str, int]


BaseRefStatus = Literal["current", "stale", "missing", "unverified"]


@dataclass
class GitHygieneReport:
    remote_host: str = "unknown"
    compare_ref: str = "main"
    compare_sha: str = ""
    base_ref_status: BaseRefStatus = "unverified"
    base_ref_note: str = ""
    local_base_behind_remote: int = 0
    merged_local_branches: list[str] = field(default_factory=list)
    merged_remote_branches: list[str] = field(default_factory=list)
    unmerged_local_orphans: list[str] = field(default_factory=list)
    unmerged_remote_branches: list[str] = field(default_factory=list)
    idle_merged_worktrees: list[str] = field(default_factory=list)
    prunable_worktrees: list[str] = field(default_factory=list)


@dataclass
class DependencyPrReport:
    number: int
    title: str
    branch: str
    author: str
    ci_status: str
    ci_summary: str
    merge_state: str
    files: list[str] = field(default_factory=list)
    recommended_action: str = ""


@dataclass
class OpenIssueReport:
    number: int
    title: str
    labels: list[str] = field(default_factory=list)
    created_at: str = ""
    referenced_in_recent_git: bool = False


@dataclass
class MaintenanceReport:
    source: str = "skipped"
    note: str = ""
    dependency_prs: list[DependencyPrReport] = field(default_factory=list)
    open_issues: list[OpenIssueReport] = field(default_factory=list)


@dataclass
class CiRunFailure:
    run_id: int
    workflow: str
    event: str
    branch: str
    sha: str
    conclusion: str
    created_at: str
    is_base_or_scheduled: bool = False
    superseded: bool = False
    failed_jobs: list[str] = field(default_factory=list)


CiEvidenceStatus = Literal["pass", "fail", "unverified"]


@dataclass
class CiEvidenceResult:
    name: str
    branch: str
    sha: str
    workflow: str
    job: str
    step: str
    status: CiEvidenceStatus = "unverified"
    note: str = ""
    url: str = ""


@dataclass
class CiHealthReport:
    source: str = "skipped"
    note: str = ""
    runs_checked: int = 0
    base_branch_latest_status: str = "unknown"
    in_progress_runs: list[str] = field(default_factory=list)
    failed_runs: list[CiRunFailure] = field(default_factory=list)
    recurring_failed_jobs: dict[str, int] = field(default_factory=dict)
    readme_badge_warnings: list[str] = field(default_factory=list)
    required_evidence: list[CiEvidenceResult] = field(default_factory=list)


@dataclass
class DocsAdrReport:
    adr_dir: str = ""
    adr_count: int = 0
    adr_status_counts: dict[str, int] = field(default_factory=dict)
    missing_adr_numbers: list[int] = field(default_factory=list)
    duplicate_adr_numbers: list[str] = field(default_factory=list)
    cross_worktree_adr_collisions: list[str] = field(default_factory=list)
    stale_proposed_adrs: list[str] = field(default_factory=list)
    unindexed_adrs: list[str] = field(default_factory=list)
    broken_adr_index_links: list[str] = field(default_factory=list)
    broken_doc_links: list[str] = field(default_factory=list)
    stale_release_claims: list[str] = field(default_factory=list)
    changelog_issues: list[str] = field(default_factory=list)
    agents_md_commits_stale: int = -1
    agents_md_warnings: list[str] = field(default_factory=list)
    agents_md_path: str | None = None


@dataclass
class StructureReport:
    source_files: int = 0
    source_lines: int = 0
    test_files: int = 0
    test_lines: int = 0
    soft_threshold: int = 1000
    hard_threshold: int = 2000
    large_file_growth_threshold: int = 150
    over_ceiling_files: list[str] = field(default_factory=list)
    watch_band_files: list[str] = field(default_factory=list)
    exempted_large_files: list[str] = field(default_factory=list)
    duplicate_signals: list[str] = field(default_factory=list)


@dataclass
class AuditReport:
    repo: str
    base: str
    config_loaded: bool = False
    worktrees: list[WorktreeReport] = field(default_factory=list)
    overlapping_dirty_files: dict[str, list[str]] = field(default_factory=dict)
    overlapping_branch_files: dict[str, list[str]] = field(default_factory=dict)
    overlapping_any_files: dict[str, list[str]] = field(default_factory=dict)
    git_hygiene: GitHygieneReport = field(default_factory=GitHygieneReport)
    disk_health: DiskHealthReport = field(default_factory=DiskHealthReport)
    resource_budget: ResourceBudget = field(default_factory=ResourceBudget)
    maintenance: MaintenanceReport = field(default_factory=MaintenanceReport)
    ci_health: CiHealthReport = field(default_factory=CiHealthReport)
    docs_adr: DocsAdrReport = field(default_factory=DocsAdrReport)
    structure: StructureReport = field(default_factory=StructureReport)
    conformance: list[ConformanceReport] = field(default_factory=list)
    adr_unverified_files: list[str] = field(default_factory=list)
    extra_checks: list[ExtraCheckResult] = field(default_factory=list)
    tallies: list[TallyReport] = field(default_factory=list)
