"""Unit and integration tests for the 7-gate Multi-Agent Governor."""

from __future__ import annotations

from dataclasses import asdict
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "skills" / "multi-agent-governor" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(REPO_ROOT))

import audit_governance  # noqa: E402
import build_cache  # noqa: E402
from governor.cache_pool import footprint, pool_path  # noqa: E402
from governor.ci_evidence import audit_ci_evidence  # noqa: E402
from governor.cycle_report import cycle_report  # noqa: E402
from governor.docs_adr import audit_docs_and_adrs, audit_readme_badges  # noqa: E402
from governor.forge import audit_ci_health, audit_maintenance, classify_dependency_pr  # noqa: E402
from governor.git_ops import check_base_ref, detect_remote_host, parse_ado_repo, parse_github_repo  # noqa: E402
from governor.models import WorktreeReport  # noqa: E402
from governor.safety_structure import audit_disk_health, scan_diff_safety  # noqa: E402
import install as installer  # noqa: E402
from scripts.verify_dist import verify  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout.strip()


def setUpModule() -> None:
    # A Git hook exports its own index and repo paths. Fixture worktrees need their own.
    for key in _git(REPO_ROOT, "rev-parse", "--local-env-vars").splitlines():
        value = os.environ.pop(key, None)
        if value is not None:
            unittest.addModuleCleanup(os.environ.__setitem__, key, value)


def _init_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "Test User")
    (root / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "initial")
    return root


def _commit_ci_evidence_policy(repo: Path) -> None:
    _git(repo, "remote", "add", "origin", "https://github.com/octo/demo.git")
    (repo / ".github").mkdir()
    (repo / ".github" / "governor.json").write_text(
        json.dumps({"required_ci_evidence": [{
            "name": "arty-runtime",
            "workflow": "runtime-evidence.yml",
            "job": "Runtime conformance",
            "step": "Verify runtime execution",
        }]}),
        encoding="utf-8",
    )
    _git(repo, "add", ".github/governor.json")
    _git(repo, "commit", "-m", "require runtime CI evidence")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")


def _workflow_run(sha: str) -> dict[str, object]:
    return {
        "id": 50, "run_attempt": 2, "head_sha": sha, "event": "push",
        "status": "completed", "conclusion": "success",
    }


def _runtime_job(steps: list[dict[str, str]]) -> dict[str, object]:
    return {"name": "Runtime conformance", "status": "completed", "conclusion": "success", "steps": steps}


class MultiAgentGovernorTests(unittest.TestCase):
    def test_gate1_worktree_overlap_and_clean_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = _init_repo(base / "repo")
            (repo / "src").mkdir()
            (repo / "src" / "a.rs").write_text("pub fn a() -> i32 { 1 }\n", encoding="utf-8")
            (repo / "src" / "b.rs").write_text("pub fn b() -> i32 { 2 }\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "add src")

            wt1 = base / "wt1"
            wt2 = base / "wt2"
            _git(repo, "worktree", "add", "-b", "feat/one", str(wt1))
            _git(repo, "worktree", "add", "-b", "feat/two", str(wt2))

            (wt1 / "src" / "a.rs").write_text("pub fn a() -> i32 { 10 }\n", encoding="utf-8")
            _git(wt1, "add", ".")
            _git(wt1, "commit", "-m", "change a")

            (wt2 / "src" / "a.rs").write_text("pub fn a() -> i32 { 20 }\n", encoding="utf-8")
            (wt2 / "src" / "b.rs").write_text("pub fn b() -> i32 { 20 }\n", encoding="utf-8")

            report = audit_governance.run_audit(repo, base="main", skip_forge=True)
            self.assertIn("src/a.rs", report.overlapping_any_files)
            self.assertEqual(sorted(report.overlapping_any_files["src/a.rs"]), ["feat/one", "feat/two"])
            wt1_rep = next(w for w in report.worktrees if w.branch == "feat/one")
            self.assertTrue(wt1_rep.merge_clean)

    def test_gate1_reports_stale_base_then_worker_drift_after_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            upstream = _init_repo(root / "upstream")
            repo = root / "repo"
            _git(root, "clone", str(upstream), str(repo))
            _git(repo, "worktree", "add", "--no-track", "-b", "feat/idle", str(root / "idle"), "origin/main")
            _git(repo, "worktree", "add", "--no-track", "-b", "feat/dirty", str(root / "dirty"), "origin/main")
            (root / "dirty" / "wip.txt").write_text("wip\n", encoding="utf-8")

            status = lambda base="main", offline=False: check_base_ref(repo, base, f"origin/{base}", offline)[1]
            self.assertEqual(status(), "current")
            self.assertEqual(status(offline=True), "unverified")
            self.assertEqual(status("missing-branch"), "missing")

            (upstream / "README.md").write_text("# Moved on\n", encoding="utf-8")
            _git(upstream, "commit", "-am", "advance main")
            stale = audit_governance.run_audit(repo)
            self.assertEqual(stale.git_hygiene.base_ref_status, "stale")
            self.assertEqual({w.behind_base for w in stale.worktrees}, {0})
            self.assertNotIn("Up to date", cycle_report(stale))

            _git(repo, "fetch", "origin")
            report = cycle_report(audit_governance.run_audit(repo))
            self.assertIn("| 1 behind, sync first |", report)
            self.assertIn("| 1 behind, commit then sync |", report)
            self.assertIn("2 worker branches behind; local main 1 behind", report)

    def test_cycle_report_layout_is_fixed_and_matches_the_skill(self) -> None:
        def layout(text: str) -> list[str]:
            lines = text.splitlines()
            kept = [ln for i, ln in enumerate(lines) if ln.startswith("### ") or lines[i + 1:i + 2] == ["| --- | --- | --- |"]
                    or ln.startswith("| Agent |")]
            kept += [ln.split("|")[1].strip() for ln in lines if ln.startswith("|") and "{{Pass, Watch or Fail}}" in ln]
            return kept + [ln.split(":**")[0] for ln in lines if ":**" in ln]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = _init_repo(root / "repo")
            quiet = cycle_report(audit_governance.run_audit(repo, skip_forge=True))
            self.assertIn("| None | - | - | - | - | - |", quiet)
            _git(repo, "worktree", "add", "--detach", str(root / "loose"))
            for name in ("one", "two"):
                wt = root / name
                _git(repo, "worktree", "add", "-b", f"feat/{name}", str(wt))
                (wt / "README.md").write_text(f"# {name}\n", encoding="utf-8")
            (repo / "README.md").write_text("# Edited on main\n", encoding="utf-8")
            busy = cycle_report(audit_governance.run_audit(repo, skip_forge=True))
            self.assertIn("1 overlapping file;", busy)
            self.assertIn("in loose |", busy)
            self.assertIn("| {{agent}} | main |", busy)
            self.assertIn("Up to date (last fetch)", busy)

        skill = (SCRIPTS_DIR.parent / "SKILL.md").read_text(encoding="utf-8")
        template = skill.split("```markdown\n")[-1].split("```")[0]
        self.assertEqual(len(layout(quiet)), 21)
        self.assertEqual(layout(quiet), layout(busy))
        self.assertEqual(layout(quiet), layout(template))

    def test_gate4_multilang_safety_scans(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / "src").mkdir()
            (repo / "tests").mkdir()
            _git(repo, "checkout", "-b", "feat/safety")

            (repo / "src" / "rust.rs").write_text("pub fn f(x: Option<i32>) -> i32 { x.unwrap() }\n", encoding="utf-8")
            (repo / "src" / "py.py").write_text("def f():\n    try:\n        return 1\n    except:\n        return 0\n", encoding="utf-8")
            (repo / "src" / "ts.ts").write_text("// @ts-ignore\nexport const x = (1 as any);\n", encoding="utf-8")
            (repo / "src" / "cs.cs").write_text("public class C { int F(Task<int> t) => t.Result; }\n", encoding="utf-8")
            (repo / "src" / "go.go").write_text("package p\nfunc F() { panic(\"boom\") }\n", encoding="utf-8")
            # Tests should be excluded from safety hits.
            (repo / "tests" / "ok_test.rs").write_text("fn t() { Some(1).unwrap(); }\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "add samples")

            hits = scan_diff_safety(repo, "main")
            joined = "\n".join(hits)
            self.assertIn("src/rust.rs:", joined)
            self.assertIn("src/py.py:", joined)
            self.assertIn("src/ts.ts: // @ts-ignore", joined)
            self.assertIn("src/ts.ts: export const x = (1 as any);", joined)
            self.assertIn("src/cs.cs:", joined)
            self.assertIn("src/go.go:", joined)
            self.assertNotIn("ok_test.rs", joined)

    def test_gate4_soft_hard_band_growth_exemptions_and_duplication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = _init_repo(base / "repo")
            (repo / "src").mkdir()
            (repo / "src" / "generated").mkdir()
            (repo / "tests").mkdir()
            (repo / ".github").mkdir()
            # 1 file in informational soft watch band (110 lines for soft=100, hard=200)
            (repo / "src" / "cohesive.rs").write_text("// line\n" * 110, encoding="utf-8")
            # 1 file over hard ceiling (210 lines >= 200)
            (repo / "src" / "giant.rs").write_text("// line\n" * 210, encoding="utf-8")
            # 1 exempted generated file over hard ceiling (220 lines)
            (repo / "src" / "generated" / "table.rs").write_text("// line\n" * 220, encoding="utf-8")
            # 4 test files sharing exact helper signature (triggers >=4 tests rule + >=3 custom probe)
            for idx in range(4):
                (repo / "tests" / f"suite_{idx}.rs").write_text(
                    "async fn start_harness() -> i32 {\n    42\n}\n", encoding="utf-8"
                )
            (repo / ".github" / "governor.json").write_text(
                json.dumps(
                    {
                        "soft_lines": 100,
                        "hard_lines": 200,
                        "large_file_growth_lines": 20,
                        "large_file_exemptions": ["src/generated/*"],
                        "duplication_probes": [
                            {
                                "name": "harness probe",
                                "pattern": r"async\s+fn\s+start_harness\s*\(",
                                "scope": "tests",
                                "min_files": 3,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "structure test")

            # Small fix (+2 net lines) in watch-band file stays quiet; growing branch (+25 net) alerts.
            wt_small = base / "wt-small"
            wt_grow = base / "wt-grow"
            _git(repo, "worktree", "add", "-b", "fix/small-edit", str(wt_small))
            _git(repo, "worktree", "add", "-b", "feat/grow-big", str(wt_grow))

            (wt_small / "src" / "cohesive.rs").write_text("// line\n" * 112, encoding="utf-8")
            _git(wt_small, "mv", "src/cohesive.rs", "src/renamed.rs")
            (wt_small / "src" / "generated" / "table.rs").write_text("// line\n" * 260, encoding="utf-8")
            (wt_grow / "src" / "cohesive.rs").write_text("// line\n" * 135, encoding="utf-8")
            (wt_grow / "src" / "giant.rs").write_text("// line\n" * 215, encoding="utf-8")
            (wt_grow / "new package").mkdir()
            (wt_grow / "new package" / "module.rs").write_text("// line\n" * 100, encoding="utf-8")

            report = audit_governance.run_audit(repo, base="main", skip_forge=True)
            st = report.structure
            self.assertEqual(st.soft_threshold, 100)
            self.assertEqual(st.hard_threshold, 200)
            self.assertEqual(st.large_file_growth_threshold, 20)
            self.assertEqual(st.watch_band_files, ["src/cohesive.rs (110 lines)"])
            self.assertEqual(st.over_ceiling_files, ["src/giant.rs (210 lines)"])
            self.assertEqual(st.exempted_large_files, ["src/generated/table.rs (220 lines)"])
            self.assertTrue(any("harness probe" in s for s in st.duplicate_signals))
            self.assertTrue(any("`start_harness()`" in s for s in st.duplicate_signals))

            small_wt = next(w for w in report.worktrees if w.branch == "fix/small-edit")
            self.assertEqual(small_wt.hotspots, [])

            grow_wt = next(w for w in report.worktrees if w.branch == "feat/grow-big")
            joined = "\n".join(grow_wt.hotspots)
            self.assertIn("src/cohesive.rs (135 lines, +25 net; growing in 100-199 watch band)", joined)
            self.assertIn("src/giant.rs (215 lines, +5 net; >= 200 ceiling)", joined)
            self.assertIn("new package/module.rs (100 lines, +100 net; growing in 100-199 watch band)", joined)

    def test_gate4_legacy_hotspot_lines_alias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / "src").mkdir()
            (repo / ".github").mkdir()
            (repo / "src" / "medium.rs").write_text("// line\n" * 90, encoding="utf-8")
            (repo / ".github" / "governor.json").write_text(
                json.dumps({"hotspot_lines": 80}), encoding="utf-8"
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "legacy alias test")

            report = audit_governance.run_audit(repo, base="main", skip_forge=True)
            self.assertEqual(report.structure.soft_threshold, 80)
            self.assertEqual(report.structure.hard_threshold, 2000)
            self.assertEqual(report.structure.watch_band_files, ["src/medium.rs (90 lines)"])
            self.assertEqual(report.structure.over_ceiling_files, [])

            positional = audit_governance.run_audit(repo, "main", 1200, True)
            self.assertEqual(positional.structure.soft_threshold, 1200)
            self.assertEqual(positional.structure.hard_threshold, 2000)
            self.assertIn("--skip-forge", positional.maintenance.note)
            with self.assertRaisesRegex(ValueError, "hard_lines"):
                audit_governance.run_audit(repo, skip_forge=True, soft_lines=200, hard_lines=100)

    def test_gate6_adrs_links_and_readme_badges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / "docs" / "adr.d").mkdir(parents=True)
            (repo / "docs" / "adr.d" / "README.md").write_text(
                "# ADRs\n- [0001](0001-first.md)\n- [missing](0099-missing.md)\n",
                encoding="utf-8",
            )
            (repo / "docs" / "adr.d" / "0001-first.md").write_text(
                "# ADR-0001\nStatus: Accepted\n", encoding="utf-8"
            )
            (repo / "docs" / "adr.d" / "0003-gap.md").write_text(
                "# ADR-0003\nStatus: Proposed\nSee [broken](./nope.md).\n", encoding="utf-8"
            )
            (repo / "README.md").write_text(
                "[![CI](https://github.com/org/repo/actions/workflows/ci.yml/badge.svg)](x)\n"
                "[![Release](https://github.com/org/repo/actions/workflows/release.yml/badge.svg?event=push)](y)\n"
                "No v* release tags have been published yet.\n",
                encoding="utf-8",
            )
            (repo / "CHANGELOG.md").write_text("## [0.1.0] - Unreleased\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "docs")
            _git(repo, "tag", "v0.1.0")

            report = audit_governance.run_audit(repo, base="main", skip_forge=True)
            da = report.docs_adr
            self.assertEqual(da.missing_adr_numbers, [2])
            self.assertEqual(len(da.stale_proposed_adrs), 1)
            self.assertEqual(len(da.unindexed_adrs), 1)
            self.assertEqual(len(da.broken_adr_index_links), 1)
            self.assertEqual(len(da.broken_doc_links), 2)
            self.assertEqual(len(da.stale_release_claims), 1)
            self.assertEqual(len(da.changelog_issues), 1)

            badges = audit_readme_badges(repo, "main", "main")
            self.assertEqual(len(badges), 1)
            self.assertIn("ci.yml", badges[0])
            self.assertEqual(report.ci_health.readme_badge_warnings, badges)

    def test_gate5_and_gate7_github_and_ado_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "1.95.0"\n', encoding="utf-8")
            self.assertEqual(
                classify_dependency_pr(repo, "green", "CLEAN", "MERGEABLE", ["Dockerfile"]),
                "LOCKSTEP_CHECK(Dockerfile vs rust-toolchain.toml)",
            )
            self.assertEqual(
                classify_dependency_pr(repo, "green", "CLEAN", "MERGEABLE", ["Cargo.lock"]),
                "READY_TO_MERGE",
            )

            _git(repo, "remote", "add", "origin", "https://dev.azure.com/myorg/MyProj/_git/MyRepo")
            self.assertEqual(detect_remote_host(repo), "azure-devops")
            self.assertEqual(
                parse_ado_repo(repo),
                ("https://dev.azure.com/myorg", "MyProj", "MyRepo"),
            )

            _git(repo, "remote", "set-url", "origin", "https://github.com/octo/demo.git")
            self.assertEqual(detect_remote_host(repo), "github")
            self.assertEqual(parse_github_repo(repo), "octo/demo")

            mock_runs = json.dumps(
                [
                    {
                        "databaseId": 102,
                        "workflowName": "CI",
                        "event": "push",
                        "headBranch": "main",
                        "headSha": "aaaa111",
                        "status": "completed",
                        "conclusion": "success",
                        "createdAt": "2026-04-01T12:00:00Z",
                    },
                    {
                        "databaseId": 101,
                        "workflowName": "Nightly",
                        "event": "schedule",
                        "headBranch": "main",
                        "headSha": "bbbb222",
                        "status": "completed",
                        "conclusion": "failure",
                        "createdAt": "2026-04-01T02:00:00Z",
                    },
                ]
            )
            mock_jobs = json.dumps(
                {
                    "jobs": [
                        {
                            "name": "fuzz",
                            "conclusion": "failure",
                            "steps": [{"name": "Run corpus", "conclusion": "failure"}],
                        }
                    ]
                }
            )

            real_run = subprocess.run

            def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
                if cmd and cmd[0] == "git":
                    return real_run(cmd, **kwargs)  # type: ignore[arg-type]
                if cmd[:3] == ["gh", "run", "list"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=mock_runs, stderr="")
                if cmd[:3] == ["gh", "run", "view"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=mock_jobs, stderr="")
                if cmd[:3] == ["gh", "pr", "list"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")
                if cmd[:3] == ["gh", "issue", "list"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="unexpected")

            with patch("governor.forge.subprocess.run", side_effect=fake_run):
                ci = audit_ci_health(repo, "github", "main", "main", skip_forge=False, limit=10)
                self.assertTrue(ci.base_branch_latest_status.startswith("success"))
                self.assertEqual(len(ci.failed_runs), 1)
                self.assertTrue(ci.failed_runs[0].is_base_or_scheduled)
                self.assertEqual(ci.recurring_failed_jobs, {"fuzz": 1})
                maint = audit_maintenance(repo, "github", "main", skip_forge=False)
                self.assertEqual(maint.source, "github:octo/demo")

    def test_required_ci_evidence_uses_comparison_policy_and_exact_worktree_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            _commit_ci_evidence_policy(repo)
            wt = Path(tmp) / "worker"
            _git(repo, "worktree", "add", "-b", "feat/runtime", str(wt))
            (wt / ".github" / "governor.json").write_text("{}", encoding="utf-8")
            _git(wt, "commit", "-am", "drop policy on feature branch")
            sha = _git(wt, "rev-parse", "HEAD")
            (repo / "README.md").write_text("# Uncommitted edit\n", encoding="utf-8")

            proof_step = {"name": "Verify runtime execution", "status": "completed", "conclusion": "success"}
            run_endpoint = f"repos/octo/demo/actions/workflows/runtime-evidence.yml/runs?head_sha={sha}&event=push&per_page=1"
            job_endpoint = "repos/octo/demo/actions/runs/50/attempts/2/jobs?per_page=100"
            responses = {
                run_endpoint: {"workflow_runs": [_workflow_run(sha)]},
                job_endpoint: [{"jobs": []}, {"jobs": [_runtime_job([proof_step])]}],
            }
            reads: list[str] = []
            real_run = subprocess.run

            def fake_run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
                if "ls-remote" in cmd:
                    return subprocess.CompletedProcess(cmd, 128, stdout="", stderr="offline fixture")
                if cmd[0] == "git":
                    return real_run(cmd, **kwargs)
                if cmd[:3] in (["gh", "pr", "list"], ["gh", "issue", "list"], ["gh", "run", "list"]):
                    return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")
                if cmd[:2] == ["gh", "api"]:
                    self.assertIn("GET", cmd)
                    endpoint = cmd[-1]
                    reads.append(endpoint)
                    if endpoint == job_endpoint:
                        self.assertIn("--paginate", cmd)
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(responses[endpoint]), stderr="")
                self.fail(f"Unexpected command: {cmd}")

            with patch("governor.ci_evidence.subprocess.run", side_effect=fake_run):
                report = audit_governance.run_audit(wt)
            self.assertEqual(reads, [run_endpoint, job_endpoint])

            evidence = {entry["branch"]: entry for entry in asdict(report)["ci_health"]["required_evidence"]}
            self.assertEqual(evidence["feat/runtime"]["sha"], sha)
            self.assertEqual(evidence["feat/runtime"]["status"], "pass")
            self.assertEqual(evidence["feat/runtime"]["url"], "https://github.com/octo/demo/actions/runs/50/attempts/2")
            self.assertEqual(evidence["main"]["status"], "unverified")
            self.assertIn("uncommitted", evidence["main"]["note"])
            with patch("sys.stdout", new_callable=StringIO) as output:
                audit_governance.print_text(report)
            self.assertIn(f"[PASS] arty-runtime | feat/runtime@{sha[:12]}", output.getvalue())

    def test_required_ci_evidence_does_not_inherit_missing_stale_or_skipped_proof(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            _commit_ci_evidence_policy(repo)
            sha = _git(repo, "rev-parse", "HEAD")
            wt = WorktreeReport(str(repo), "main", sha[:12], 0, 0, head_sha=sha)
            run = _workflow_run(sha)
            stale_sha = sha[:-1] + ("0" if sha[-1] != "0" else "1")
            step = {"name": "Verify runtime execution", "status": "completed"}
            cases = [
                ([], [], "unverified", "no push workflow run"),
                ([{**run, "head_sha": stale_sha}], [], "unverified", "exact commit"),
                ([{**run, "status": "in_progress"}], [], "unverified", "in_progress"),
                ([run], [], "unverified", "job 'Runtime conformance' is missing"),
                ([run], [_runtime_job([])], "unverified", "step 'Verify runtime execution' is missing"),
                ([run], [_runtime_job([{**step, "conclusion": "skipped"}])], "unverified", "skipped"),
                ([run], [_runtime_job([{**step, "conclusion": "failure"}])], "fail", "failure"),
            ]
            for runs, jobs, status, note in cases:
                with self.subTest(note=note), patch(
                    "governor.ci_evidence._github_json",
                    side_effect=[{"workflow_runs": runs}, [{"jobs": jobs}]],
                ):
                    [proof] = audit_ci_evidence(repo, "origin/main", "github", [wt], skip_forge=False)
                    self.assertEqual(proof.status, status)
                    self.assertIn(note, proof.note)

            with patch("governor.ci_evidence._github_json") as lookup:
                [offline] = audit_ci_evidence(repo, "origin/main", "github", [wt], skip_forge=True)
                [unsupported] = audit_ci_evidence(repo, "origin/main", "azure-devops", [wt], skip_forge=False)
            lookup.assert_not_called()
            self.assertEqual(offline.status, "unverified")
            self.assertIn("--skip-forge", offline.note)
            self.assertEqual(unsupported.status, "unverified")
            self.assertIn("azure-devops", unsupported.note)

    def test_external_cache_ownership_survives_worktree_removal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = _init_repo(root / "repo")
            worker = root / "worker"
            _git(repo, "worktree", "add", "-b", "worker", str(worker))
            (repo / ".github").mkdir()
            (repo / ".github" / "governor.json").write_text(
                '{"min_free_gb":0,"resource_budget":{"max_heavy":1}}', encoding="utf-8"
            )
            audit = lambda: audit_governance.run_audit(repo, skip_forge=True, cache_root=root)
            self.assertEqual(audit().disk_health.cache_slots[0].state, "available")
            self.assertFalse(pool_path(repo, root).exists())
            owner = build_cache.claim(repo, root, worker, "alpha")
            cached = Path(owner["path"]) / "artifact"
            cached.write_bytes(b"build")
            self.assertEqual(pool_path(worker, root), pool_path(repo, root))
            with self.assertRaisesRegex(ValueError, "already has"):
                build_cache.claim(repo, root, worker, "beta")
            _git(repo, "worktree", "remove", str(worker))
            report = audit()
            slot = asdict(report)["disk_health"]["cache_slots"][0]
            self.assertEqual((slot["state"], slot["bytes"], slot["branch"]), ("orphaned", 5, "worker"))
            self.assertEqual(report.resource_budget.new_heavy, 0)
            with patch("sys.stdout", new_callable=StringIO) as text:
                audit_governance.print_text(report)
                self.assertIn("orphaned", text.getvalue())
            with self.assertRaisesRegex(ValueError, "No available"):
                build_cache.claim(repo, root, repo, "beta")
            build_cache.release(repo, root, owner["slot"], owner["lease"])
            replacement = build_cache.claim(repo, root, repo, "beta")
            self.assertEqual(owner["path"], replacement["path"])
            with self.assertRaisesRegex(ValueError, "Lease changed"):
                build_cache.release(repo, root, owner["slot"], owner["lease"])
            self.assertEqual(cached.read_bytes(), b"build")
            self.assertEqual(audit().disk_health.cache_slots[0].lease, replacement["lease"])

    def test_incomplete_cache_lease_blocks_admission_and_scan_reports_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = _init_repo(root / "repo")
            lease = pool_path(repo, root) / "slot-1" / "lease"
            lease.mkdir(parents=True)
            report = audit_governance.run_audit(repo, cache_root=root, skip_forge=True)
            self.assertIn("Incomplete cache lease", report.disk_health.errors[0])
            self.assertEqual(report.resource_budget.new_heavy, 0)
            with self.assertRaisesRegex(ValueError, "Incomplete cache lease"):
                build_cache.claim(repo, root, repo, "beta")
            self.assertTrue(lease.is_dir())
            self.assertEqual(footprint(root, max_entries=0), (0, True))
            with self.assertRaisesRegex(ValueError, "Invalid cache slot"):
                build_cache.release(repo, root, "../repo", "invalid")

    def test_cache_claim_contention_and_low_external_volume(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = _init_repo(root / "repo")
            lock = pool_path(repo, root) / "claiming"
            lock.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "Concurrent"):
                build_cache.claim(repo, root, repo, "beta")
            lock.rmdir()
            with patch("governor.cache_pool.shutil.disk_usage") as usage:
                usage.return_value.free = 1024**3
                with self.assertRaisesRegex(ValueError, "free-space threshold"):
                    build_cache.claim(repo, root, repo, "beta")
            self.assertEqual(list(lock.parent.iterdir()), [])

    def test_cache_scan_does_not_follow_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            repo = _init_repo(root / "repo")
            pool = pool_path(repo, root)
            pool.mkdir()
            try:
                (pool / "slot-1").symlink_to(repo, target_is_directory=True)
            except OSError as exc:
                self.skipTest(str(exc))
            self.assertEqual(footprint(pool), (0, True))
            with self.assertRaisesRegex(ValueError, "Not a private cache"):
                build_cache.claim(repo, root, repo, "beta")
            self.assertFalse((repo / "lease").exists())

    def test_disk_health_and_installer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dh = audit_disk_health(base, [base], min_free_gb=999_999.0)
            self.assertTrue(dh.low_space)
            self.assertGreater(dh.free_gb, 0.0)

            target = base / "copilot-home"
            self.assertEqual(installer.install(target, use_symlink=False), 0)
            self.assertTrue((target / "agents" / "multi-agent-governor.agent.md").is_file())
            self.assertTrue(
                (target / "skills" / "multi-agent-governor" / "scripts" / "audit_governance.py").is_file()
            )
            notice = target / "licenses" / "multi-agent-governor-LICENSE"
            self.assertEqual(notice.read_bytes(), (REPO_ROOT / "LICENSE").read_bytes())
            other_notice = notice.with_name("another-project-LICENSE")
            other_notice.write_text("keep me", encoding="utf-8")
            self.assertEqual(installer.uninstall(target), 0)
            self.assertFalse((target / "agents" / "multi-agent-governor.agent.md").exists())
            self.assertFalse(notice.exists())
            self.assertTrue(other_notice.exists())

    def test_release_ref_must_match_package_version(self) -> None:
        with tempfile.TemporaryDirectory() as dist:
            with self.assertRaisesRegex(ValueError, "does not match package version v1.2.3"):
                verify(Path(dist), "1.2.3", "v1.2.4")

    def test_gate6_agents_md_freshness_and_governor_pointer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / ".github").mkdir()
            (repo / ".github" / "governor.json").write_text(
                json.dumps({"agents_md_max_stale_commits": 2}), encoding="utf-8"
            )
            (repo / "AGENTS.md").write_text("# Agents\nFollow repo conventions.\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "add agents and governor config")

            for i in range(2):
                (repo / f"file_{i}.txt").write_text(f"change {i}\n", encoding="utf-8")
                _git(repo, "add", ".")
                _git(repo, "commit", "-m", f"change {i}")

            report = audit_governance.run_audit(repo, base="main", skip_forge=True)
            da = report.docs_adr
            self.assertEqual(da.agents_md_commits_stale, 2)
            joined = "\n".join(da.agents_md_warnings)
            self.assertIn("not been updated in 2 commits", joined)
            self.assertIn("does not reference .github/governor.json", joined)
            self.assertEqual(_git(repo, "status", "--porcelain"), "")

    def test_gate6_instruction_fallback_and_release_drift_use_the_comparison_ref(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            gh = repo / ".github"
            gh.mkdir()
            (gh / "copilot-instructions.md").write_text("Run the tests.\n", encoding="utf-8")
            (gh / "governor.md").write_text("Review the docs.\n", encoding="utf-8")
            _git(repo, "add", ".github")
            _git(repo, "commit", "-m", "add fallback instructions")
            _git(repo, "tag", "v0.9.0")
            _git(repo, "switch", "-c", "other-release")
            _git(repo, "commit", "--allow-empty", "-m", "unmerged release")
            _git(repo, "tag", "v9.0.0")
            _git(repo, "switch", "main")
            for i in range(10):
                _git(repo, "commit", "--allow-empty", "-m", f"work {i}")

            (gh / "governor.md").unlink()
            (repo / "AGENTS.md").write_text("See the GoVeRnOr.\n", encoding="utf-8")
            report = audit_docs_and_adrs(repo, "main", {}, [])
            self.assertEqual(report.agents_md_commits_stale, 10)
            self.assertEqual(len(report.agents_md_warnings), 1)
            self.assertIn(".github/copilot-instructions.md", report.agents_md_warnings[0])
            self.assertIn(".github/governor.md", report.agents_md_warnings[0])

            _git(repo, "tag", "-a", "v0.10.0", "main~1", "-m", "release")
            at_nine = audit_docs_and_adrs(repo, "main~1", {}, [])
            self.assertEqual(at_nine.agents_md_commits_stale, 9)
            self.assertEqual(at_nine.agents_md_warnings, report.agents_md_warnings)
            full = audit_governance.run_audit(repo, base="main", skip_forge=True)
            self.assertTrue(any("v0.10.0" in w for w in full.docs_adr.agents_md_warnings))
            with patch("sys.stdout", new_callable=StringIO) as output:
                audit_governance.print_text(full)
            self.assertIn(".github/copilot-instructions.md freshness: 10", output.getvalue())

            _git(repo, "add", "AGENTS.md")
            _git(repo, "commit", "-m", "add root instructions")
            refreshed = audit_docs_and_adrs(repo, "main", {}, [])
            self.assertEqual(refreshed.agents_md_commits_stale, 0)
            self.assertEqual(refreshed.agents_md_warnings, [])

    def test_gate6_catches_stale_older_version_pins_after_new_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            _git(repo, "tag", "v0.1.0")
            (repo / "README.md").write_text(
                "Current release is currently `v0.2.0`.\n"
                "```yaml\n"
                "image: ghcr.io/org/app:0.2.0\n"
                "uses: org/app/.github/actions/setup@v0.2.0\n"
                "version: 'v0.2.0'\n"
                "```\n"
                "Get it at /releases/tag/v0.2.0 or /releases/download/v0.2.0/app.zip.\n"
                "This is not a published `v0.3.0` release.\n"
                "Upgrade rehearsal: pull ghcr.io/org/app:0.2.0.\n"
                "Fixture version: v0.2.0\n"
                "This predates /releases/tag/v0.2.0.\n"
                "Historical example: org/app/setup@v0.2.0\n"
                "See CHANGELOG for /releases/tag/v0.2.0.\n"
                "Baseline image: ghcr.io/org/app:0.1.0\n"
                "version: v0.2.0-rc.5\n"
                "version: v0.2.01\n"
                "version: v0.3.0\n"
                "## Upgrade rehearsal\n"
                "~~~sh\n"
                "docker pull ghcr.io/org/app:0.1.0\n"
                "~~~\n"
                "### Retrying the rehearsal\n"
                "Use org/app/setup@v0.2.0\n"
                "## Current install\n"
                "```sh\n"
                "# Historical fixture mentioned in a shell comment\n"
                "docker pull ghcr.io/org/app:0.1.0\n"
                "```\n",
                encoding="utf-8",
            )
            extra = {
                "docs/integrations.md": "```sh\ndocker pull ghcr.io/org/app:0.2.0\n```\n",
                "docs/migrating-from-azurite.md": (
                    "Pull ghcr.io/org/app:0.2.0. The fixture uses the old image.\n"
                ),
                "docs/releases.md": "/releases/download/v0.2.0/app.tgz\n",
                "docs/testcontainers.md": 'new Container("ghcr.io/org/app:0.2.0")\n',
                ".github/workflows/release-smoke.yml": '    default: "v0.2.0"\n',
                ".github/actions/setup/action.yml": "    description: Release tag, for example v0.2.0\n",
            }
            for path, content in extra.items():
                file = repo / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content, encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "v0.2.0 readme")
            _git(repo, "tag", "v0.2.0")
            (repo / "CHANGELOG.md").write_text("## [0.3.0] - 2026-12-02\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "v0.3.0")
            _git(repo, "tag", "v0.3.0")

            claims = audit_docs_and_adrs(repo, "main", {}, []).stale_release_claims
            self.assertCountEqual(
                [item.split(" ", 1)[0] for item in claims],
                [f"README.md:{n}" for n in (1, 3, 4, 5, 7, 8, 27)]
                + [f"{path}:{2 if path == 'docs/integrations.md' else 1}" for path in extra],
            )
            self.assertTrue(all("v0.3.0" in item for item in claims))

    def test_gate6_configured_pin_docs_semver_and_complete_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(Path(tmp) / "repo")
            (repo / ".github").mkdir()
            (repo / ".github/governor.json").write_text(
                json.dumps({"version_pin_docs": ["guides/install.md"]}), encoding="utf-8"
            )
            (repo / "guides").mkdir()
            (repo / "guides/install.md").write_text(
                "```\n" + "version: v0.9.0\n" * 27 + "version: v0.10.0-rc.10\n```\n",
                encoding="utf-8",
            )
            (repo / "README.md").write_text("currently v0.9.0\n", encoding="utf-8")
            for tag in ("v0.9.0", "v0.10.0-rc.10", "v0.10.0-rc.2"):
                _git(repo, "tag", tag)
            config = {"version_pin_docs": ["guides/install.md"]}
            pre = audit_docs_and_adrs(repo, "main", config, []).stale_release_claims
            self.assertEqual(len(pre), 27)
            self.assertTrue(all("latest tag is v0.10.0-rc.10" in hit for hit in pre))
            _git(repo, "tag", "v0.10.0")
            report = audit_governance.run_audit(repo, base="main", skip_forge=True)
            hits = report.docs_adr.stale_release_claims
            self.assertEqual(len(hits), 28)
            self.assertTrue(all(hit.startswith("guides/install.md:") for hit in hits))
            self.assertIn("guides/install.md:29 ", hits[-1])
            with patch("sys.stdout", new_callable=StringIO) as output:
                audit_governance.print_text(report)
            self.assertIn(hits[-1], output.getvalue())
            with self.assertRaisesRegex(ValueError, "version_pin_docs"):
                audit_docs_and_adrs(repo, "main", {"version_pin_docs": ["../outside.md"]}, [])

if __name__ == "__main__":
    unittest.main()
