"""Portable installer for the multi-agent-governor skill and custom agent.

Installs into `~/.copilot/` (or `--target <dir>`) using copy mode by default,
or `--symlink` for live development against a persistent checkout.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys

_PACKAGE = Path(__file__).resolve().parent
# Wheels carry the Copilot layout inside the package; source checkouts keep it at the root.
_ROOT = _PACKAGE if (_PACKAGE / "skills").is_dir() else _PACKAGE.parent
SKILL = Path("skills", "multi-agent-governor")
AGENT = Path("agents", "multi-agent-governor.agent.md")
NOTICE = Path("licenses", "multi-agent-governor-LICENSE")


def _remove_existing(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _install_link_or_copy(src: Path, dst: Path, use_symlink: bool) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    _remove_existing(dst)
    if use_symlink:
        try:
            os.symlink(src, dst, target_is_directory=src.is_dir())
            return f"symlinked {dst} -> {src}"
        except OSError as exc:
            print(
                f"warning: symlink failed ({exc}); falling back to copy for {dst}",
                file=sys.stderr,
            )
    if src.is_dir():
        shutil.copytree(
            src,
            dst,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
        )
        return f"copied directory {src} -> {dst}"
    shutil.copy2(src, dst)
    return f"copied file {src} -> {dst}"


def install(target: Path, use_symlink: bool) -> int:
    if not (_ROOT / SKILL).is_dir() or not all((_ROOT / p).is_file() for p in (AGENT, "LICENSE")):
        print(f"error: incomplete multi-agent-governor bundle at {_ROOT}", file=sys.stderr)
        return 1

    for src, dst in ((SKILL, SKILL), (AGENT, AGENT), (Path("LICENSE"), NOTICE)):
        print(_install_link_or_copy(_ROOT / src, target / dst, use_symlink))
    print("\nInstalled multi-agent-governor! Verify with:")
    print(f'  uv run "{target / SKILL / "scripts" / "audit_governance.py"}" --repo . --skip-forge')
    return 0


def uninstall(target: Path) -> int:
    removed = False
    for path in (target / SKILL, target / AGENT, target / NOTICE):
        if path.exists() or path.is_symlink():
            _remove_existing(path)
            print(f"removed {path}")
            removed = True
    if not removed:
        print(f"nothing installed under {target}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target",
        default=str(Path.home() / ".copilot"),
        help="Destination Copilot config directory (default: ~/.copilot)",
    )
    parser.add_argument(
        "--symlink",
        action="store_true",
        help="Symlink into target for live local edits (falls back to copy if OS denies symlinks)",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove installed skill and custom agent from target",
    )
    args = parser.parse_args()
    target = Path(args.target).expanduser().resolve()
    if args.uninstall:
        return uninstall(target)
    return install(target, use_symlink=args.symlink)


if __name__ == "__main__":
    sys.exit(main())
