# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Install the Copilot skill and agent directly from a checkout."""

from multi_agent_governor.installer import install, main, uninstall

__all__ = ["install", "main", "uninstall"]

if __name__ == "__main__":
    raise SystemExit(main())
