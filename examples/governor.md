# Project Governor Rules (Optional)

Drop a `.github/governor.md` file into your repository to give the Multi-Agent
Governor project-specific qualitative invariants alongside `.github/governor.json`.

## Domain Boundaries

- Shared primitives (auth, error envelopes, persistence helpers, clock/retry
  utilities) live in the core module; never duplicate them across feature
  packages.
- Every architectural decision requires a numbered ADR under `docs/adr.d/`
  updated to `Accepted` in the same PR that ships it.

## Merge Order Rules

1. Shared schema/migration PRs merge before downstream feature PRs.
2. Consolidation / net-negative-LOC PRs merge when no feature PR touches the
   same directory.
3. Dependency lockstep PRs (e.g., `Dockerfile` toolchain images) must match the
   repository toolchain pin before merge.
