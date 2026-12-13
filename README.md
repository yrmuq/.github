<div align="center">
<h1>Shared GitHub Actions</h1>
</div>

This repository provides reusable GitHub Actions for project validation, dependency updates, development builds and stable releases. Project commands run in build jobs. Separate jobs sign and publish verified outputs.

---

## Features

- Shared Renovate policy and Trivy reporting.
- Independent AppImage and Flatpak builds with native display tests.
- Docker Buildx builds and GHCR publication from scanned OCI archives.

---

<details>
<summary><h2>Configuration</h2></summary>

| Input | Action |
| --- | --- |
| `.github/project.yml` | Select a profile and declare the identity, inputs, commands, formats, architectures and version files. |
| `include_flatpak` | Include the test bundle in one desktop draft. |
| `bump` | Select the highest applicable change since the last stable release. Use `major` for breaking changes, `minor` for compatible features and `patch` for fixes alone. |
| `fixes_only` | Set to `true` for a manual patch after reviewing the program diff for features and breaking changes. |

Ignore commit titles, documentation and CI changes when choosing the version. Scheduled runs check main separately for eligible dependency and security patches.

Use [the infrastructure profile](.github/project.yml) for this repository. [Profile validation](ci/project.py) runs before setup. A container profile supplies Dockerfile paths by variant, the SPDX license identifier and a startup test using `$IMAGE`.

</details>

---

## Installation & Usage

Call [shared workflows](.github/workflows) at `yrmuq/.github/.github/workflows/<name>.yml@main`. Extend `github>yrmuq/.github` in `renovate.json`. Use the desktop release workflow for signed Pages distribution and the Docker release workflow for GHCR. Forward only the secrets required by the selected workflow.

Retry failed jobs in the original run to keep the reservation. On a confirmed shared regression, pause affected deployments, restore the last verified revision in a new protected commit, validate callers, then retry affected jobs.

For Docker projects call `docker.yml` for dev, `docker-release.yml` for stable releases and `docker-recover.yml` for confirmed crash investigations. Use [the container fixture](tests/container/project.yml) as the profile reference. The test command receives the local image name via `IMAGE`. GHCR publication requires the repository to have write access and the resulting package to permit anonymous pulls.

[Recovery](.github/workflows/recover.yml) requires the exact unpublished draft ID and version commit for cancellation. Automatic withdrawal requires two independent crash reproductions against the same published digest. Ambiguous failures and unavailable baselines require investigation. Preserve the Git tag of a withdrawn version.
