# Shared automation

- `.github/workflows/` — reusable GitHub Actions entry points and repository validation.
- `ci/project.py` — project profiles, validation, source filters and build commands.
- `ci/assets.py` — verified draft transfers and conservative cleanup.
- `desktop/` — Linux package checks, native sessions and pinned Flatpak signing key transitions.
- `default.json` — shared Renovate policy.
- `security/` — source evidence, vulnerability coverage, release checks and weekly exceptions.
- `tests/` — release, Renovate and Trivy regression cases.
- `ci/release.py` — source eligibility, versions, reservations, staging, publication and recovery.
- `ci/npm-publish.sh` — idempotent npm Trusted Publisher upload and integrity verification.
- `ci/version.py` — independently reproduce the version-only tree before protected promotion.
- `ci/sync.py` — skip builds after idle or version-only sync.
- `ci/docker.py` — Buildx OCI archives, startup tests and digest-preserving GHCR uploads.
- `ci/recovery.py` — reservation cancellation and independent published crash checks before rollback.
- `ci/registry.py` — anonymous pulls, post-publication Latest verification, OCI index checks and recovery without deleting shared healthy manifests.
- `docs/verified-revision` — verified infrastructure revision for protected rollbacks.
- `ci/companion.py` and the companion workflow select independent Docker and client builds, verify retained artifacts and isolate APK signing.
- `ci/android.py` and the Android workflows plan universal dev APKs, sign in a clean job, check the exact signed package on an emulator and publish verified files.
- `ci/android-dependencies.gradle` resolves the runtime and unit-test dependency graph for isolated Trivy scans. Android recovery checks published APKs on two fresh devices.
