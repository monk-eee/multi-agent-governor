"""Verify the release archives and install the wheel without access to PyPI or the checkout."""

import argparse
from email.parser import BytesParser
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import venv
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]


def verify(dist: Path, version: str, tag: str | None) -> None:
    if not re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", version):
        raise ValueError(f"expected a stable MAJOR.MINOR.PATCH version, got {version!r}")
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"tag {tag!r} does not match package version v{version}")

    stem = f"multi_agent_governor-{version}"
    wheel = dist / f"{stem}-py3-none-any.whl"
    source = dist / f"{stem}.tar.gz"
    if set(dist.glob("*.whl")) | set(dist.glob("*.tar.gz")) != {wheel, source}:
        raise ValueError(f"expected only the {version} wheel and sdist in {dist}")

    agent = Path("agents/multi-agent-governor.agent.md")
    skill = Path("skills/multi-agent-governor")
    with tarfile.open(source) as archive:
        for path in (agent, skill / "SKILL.md", Path("install.py"), Path("LICENSE")):
            archive.getmember(f"{stem}/{path.as_posix()}")
    with ZipFile(wheel) as archive:
        meta = BytesParser().parsebytes(archive.read(f"{stem}.dist-info/METADATA"))
        if (meta["Version"], meta["License-Expression"], meta.get_all("Requires-Dist", [])) != (
            version, "MIT", [],
        ):
            raise ValueError("unexpected wheel version, license or runtime dependencies")
        if archive.read(f"{stem}.dist-info/licenses/LICENSE") != (ROOT / "LICENSE").read_bytes():
            raise ValueError("wheel license differs from the repository license")

    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = work / "venv"
        venv.create(env, with_pip=True)
        bin_dir = env / ("Scripts" if sys.platform == "win32" else "bin")
        python = bin_dir / "python"
        installer = bin_dir / "multi-agent-governor-install"
        if sys.platform == "win32":
            python, installer = python.with_suffix(".exe"), installer.with_suffix(".exe")
        subprocess.run([python, "-I", "-m", "pip", "--disable-pip-version-check", "install",
                        "--no-index", "--no-deps", wheel.resolve()], cwd=work, check=True)
        target = work / "copilot"
        subprocess.run([installer, "--target", target], cwd=work, check=True)
        notice = Path("licenses/multi-agent-governor-LICENSE")
        for origin, installed in ((agent, agent), (skill / "SKILL.md", skill / "SKILL.md"),
                                  (Path("LICENSE"), notice)):
            if (target / installed).read_bytes() != (ROOT / origin).read_bytes():
                raise ValueError(f"installed {installed} differs from source")
        audit = [python, "-I", target / skill / "scripts/audit_governance.py",
                 "--repo", ROOT, "--skip-forge"]
        pool = work.resolve()
        helper = [python, "-I", target / skill / "scripts/build_cache.py",
                  "--repo", ROOT, "--cache-root", pool]
        subprocess.run([*helper, "claim", "--help"], cwd=work, check=True)
        audit.extend(["--cache-root", pool])
        subprocess.run(audit, cwd=work, check=True)
        # Full reservations must prevent another build even on an idle CI runner.
        output = subprocess.check_output(
            [*audit, "--active-heavy", "2", "--json"], cwd=work, text=True
        )
        budget = json.loads(output)["resource_budget"]
        if (budget["active_heavy"], budget["new_heavy"], budget["jobs_per_build"]) != (2, 0, 0):
            raise ValueError("installed governor allowed work beyond the two reserved slots")
        # Exercise the low-space cache scan without filling the runner's disk.
        output = subprocess.check_output(
            [*audit, "--min-free-gb", "1000000", "--json"], cwd=work, text=True
        )
        report = json.loads(output)
        if len(report["disk_health"]["cache_slots"]) != 2:
            raise ValueError("installed auditor did not inventory the two external slots")
        if not report["disk_health"]["low_space"] or report["resource_budget"]["new_heavy"]:
            raise ValueError("installed governor did not defer builds on low disk")
        subprocess.run([installer, "--target", target, "--uninstall"], cwd=work, check=True)
        if any((target / path).exists() for path in (agent, skill, notice)):
            raise ValueError("uninstall left part of the distribution behind")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="version from uv version --short or poetry version -s")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--tag", help="Git tag to compare to the package version")
    args = parser.parse_args()
    try:
        verify(args.dist, args.version, args.tag)
    except ValueError as exc:
        parser.exit(1, f"error: {exc}\n")
