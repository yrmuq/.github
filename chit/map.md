# Shared automation

- `.github/workflows/` — reusable GitHub Actions entry points and repository validation.
- `ci/project.py` — project profiles, validation, source filters and build commands.
- `ci/assets.py` — verified draft transfers and conservative cleanup.
- `desktop/` — Linux package checks and native sessions.
- `default.json` — shared Renovate policy.
- `security/` — source evidence, vulnerability coverage, release checks and weekly exceptions.
- `tests/` — release, Renovate and Trivy regression cases.
