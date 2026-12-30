<div align="center">
<h1>Shared GitHub Actions</h1>
</div>

This repository provides reusable GitHub Actions for project validation, dependency updates, development builds and stable releases. Project commands run in build jobs. Separate jobs sign and publish verified outputs.

---

## Features

- Shared Renovate policy and Trivy reporting.
- npm publication after protected version checks, with separate n8n development packages.
- Independent AppImage and Flatpak builds with native display tests.
- Single-channel Flatpak wrappers with signed updates and a vendor-provided RPM version.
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

The `flatpak-wrapper` profile calls `flatpak-wrapper.yml` directly from main. Set `versions: []` and provide local resolve, prepare, check and test commands. The upstream version determines the tag. A wrapper fix can replace the files at that tag. Use `publish: false` for a test run. To rehearse a confirmed withdrawal, pass the SHA256 of the current bundle as `withdraw` and the verified previous tag as `fallback`. Check the rehearsal before enabling publication.

For projects with independent versions, the first release defaults to `v0.1.0`. Select `major` to start at `v1.0.0`.

Ignore commit titles, documentation and CI changes when choosing the version. Scheduled runs check `main` separately for eligible dependency and security patches.

Use [the infrastructure profile](.github/project.yml) for this repository. [Profile validation](ci/project.py) runs before setup. A container profile supplies Dockerfile paths by variant, the SPDX license identifier and a startup test using `$IMAGE`.

</details>

---

## Installation & Usage

Call [shared workflows](.github/workflows) at `yrmuq/.github/.github/workflows/<name>.yml@main`. Extend `github>yrmuq/.github` in `renovate.json`. Use the desktop release workflow for signed Pages distribution and the Docker release workflow for GHCR. Forward only the secrets required by the selected workflow.

Retry failed jobs in the original run to keep the reservation. On a confirmed shared regression, pause affected deployments, restore the last verified revision in a new protected commit, validate callers, then retry affected jobs.

### npm libraries

Call [npm release](.github/workflows/npm-release.yml) from the registered `release.yml` with protected version updates enabled. The workflow verifies the reserved commit, advances `main`, publishes npm and then completes the GitHub release. Retry failed jobs in the original run for incomplete transactions. The original npm package and transaction are retained for 90 days, subject to repository retention limits. For a completed GitHub release with a missing npm package, use `npm_recovery_run` with the original successful run ID.

Use [the n8n packer](ci/n8n/package.sh) after a clean build. Declare `dist`, `assets` and any `examples` in the npm file list. Only the host supplies `n8n-workflow`. Numbered development archives use a separate package name ending in `-dev`. The node and its custom credential must expose matching development IDs ending in `Dev` and display names ending in ` dev`. Keep shared SSH credentials in a separate test instance.

### Protected version updates

Projects opt in with `version_status: true` in `.github/project.yml` and this `.github/workflows/version.yml` caller. Existing projects keep their current verification flow until they opt in.

```yaml
name: Verify reserved version
on:
  workflow_dispatch:
    inputs:
      reservation: {type: string, required: true}
      revision: {type: string, required: true}
permissions: {}
jobs:
  version:
    permissions: {contents: read, statuses: write}
    uses: yrmuq/.github/.github/workflows/version-status.yml@main
    with:
      reservation: ${{ inputs.reservation }}
      revision: ${{ inputs.revision }}
```

The [verifier](ci/version.py) reproduces the version changes with read-only access. A separate job records the required `check` commit status on the reserved commit and confirms its identity. The publisher waits for both jobs in that exact run before advancing `main`. Keep the existing branch rules and check source. On the first release after opting in, verify the rule passed without an exception.

### Friday Ubuntu updates

Set `ubuntu_updates: true` under `with` in the job calling [docker-release.yml](.github/workflows/docker-release.yml). Existing callers can leave this input unset. Configure one option in the `docker` section of `.github/project.yml`.

| Option | Requirement |
| --- | --- |
| `refresh_stage: packages` | Name the stage that upgrades installed packages in every Dockerfile. Existing unconditional refresh behaviour outside the release plan is preserved. |
| `refresh_input: dependencies/os-refresh.txt` | Declare this dedicated file in `inputs` and bind it read-only to the package upgrade step of every variant. The build reuses the last published cache key until packages change. |

Use `apt-get update` and `apt-get upgrade -y --no-install-recommends` in the runtime image. Keep APT and its Ubuntu sources available. Use a separate stage for expensive independent work.

On Fridays, [the read-only check](.github/workflows/ubuntu.yml) simulates upgrades on each published Linux image by digest. An installable upgrade can trigger a patch on its own. Only affected targets request a cache refresh. All targets still pass startup and security checks. A failed check stops the release. Manual releases retain existing cache keys and require the usual program changes.

For a multi-stage Ubuntu image, use the same Ubuntu repositories in each stage and mount the same `refresh_input` at each package upgrade step. Use the final Ubuntu stage as the runtime or copy it intact into the compact `scratch` layout below. Stable builds store the installed package names and versions in the image’s OCI labels for each stage and architecture. The weekly check consults the verified runtime’s fresh indexes for build tools as well. A compiler update can trigger a patch independently of runtime updates.

Each stage retains its own cache key. The build checks that upgraded stages reach the planned versions and verifies the final runtime inventory before scanning. Older images without intermediate inventories still receive runtime checks. The next eligible release establishes the missing baseline. Single-stage builds and projects using `refresh_stage` retain their existing runtime checks.

### Docker development builds

For a standalone Docker project, use [docker-dev.yml](.github/workflows/docker-dev.yml) in the caller's `.github/workflows/dev.yml`. Keep the existing `dev` push filters and manual trigger. Replace the old `docker.yml` job and remove its `with` block. Allow the following permissions at the caller level so the shared jobs can read previous runs, update the draft and publish the images.

```yaml
permissions:
  actions: read
  contents: write
  packages: write

jobs:
  dev:
    uses: yrmuq/.github/.github/workflows/docker-dev.yml@main
```

All variants and any companion client share one GitHub draft and a version such as `1.2.3-dev.1`. The base is the latest stable version or `0.0.0` before the first release. Only new program commits advance the number. Rebuilding the same commit keeps its number. The workflow builds for `linux/amd64` and updates only the `:dev` image tag. Companion builds receive `VERSION_NAME` and the same version in the declared version files. Stable filenames and signing settings stay unchanged.

### Docker checks and publication

To omit old copies of upgraded Ubuntu packages, name the pinned Ubuntu stage (for example `AS packages`) and start the final stage with the two lines below. The first instruction must copy the complete root filesystem from a named stage in the same Dockerfile. Put the application layers and runtime settings after this copy. Existing Dockerfiles that use pinned Ubuntu throughout need no changes.

```dockerfile
FROM scratch
COPY --from=packages / /
```

Declare image variants and architectures in `.github/project.yml`. The [container fixture](tests/container/project.yml) shows how the startup test receives the local image name in `IMAGE`. Use the `companion` settings only for projects that also distribute a client.

Every scheduled scan must publish one report for each variant and architecture. Use the matrix returned by the [OCI workflow](.github/workflows/oci.yml) to pick up new targets automatically. Add this job under `jobs` in `.github/workflows/trivy.yml` if the scan job is named `images`.

```yaml
image-reports:
  if: github.event_name == 'schedule' && always() && needs.images.outputs.matrix != ''
  needs: images
  strategy:
    matrix:
      include: ${{ fromJSON(needs.images.outputs.matrix) }}
  permissions:
    contents: read
    actions: read
    security-events: write
  uses: yrmuq/.github/.github/workflows/sarif.yml@main
  with:
    artifact: trivy-${{ matrix.variant }}-${{ matrix.arch }}
    category: trivy-${{ matrix.variant }}-${{ matrix.arch }}
```

Existing separate report jobs and explicit variant and architecture lists are also checked against the project settings. See [report validation errors](docs/errors.md).

Use [docker-release.yml](.github/workflows/docker-release.yml) for stable releases and [docker-recover.yml](.github/workflows/docker-recover.yml) for crash investigations. GHCR publication requires the repository to have write access and the resulting package to permit anonymous pulls.

### Desktop settings checks

For applications that save settings on normal exit, add `desktop.settings` alongside the existing stable `desktop.config` path. Set `area` to `data` or `config` and `dev_config` to the separate development path. Give `stable` and `dev` the same string keys with different values. The test reads a JSON string map or a compatible RON string map after closing the application. When a previous package is available, the test also checks replacement of that build.

### Weekly security fixes

A scheduled release checks each program change since the last stable version. For a manually reviewed security fix, the repository owner can approve the exact final commit on GitHub with a commit comment in the form `Approve security patch <full-commit-SHA> <advisory-ID>`. Use a CVE or GHSA identifier. Direct commits must have one parent. For merged pull requests the final tree must match the reviewed head in the same repository. All release scans still apply.

### Recovery

[Recovery](.github/workflows/recover.yml) requires the exact unpublished draft ID and version commit for cancellation. If only the reservation tag exists, use ID `0` with that exact version commit. Cancellation checks the original run before freeing an incomplete reservation. Retrying the original run restores the saved version and date. Automatic withdrawal requires two independent crash reproductions against the same published digest and, on desktop, the original display server. Ambiguous failures and unavailable baselines require investigation. Preserve the Git tag of a withdrawn version.

---

## License & Attribution

This repository has no separate license file. The reusable workflows reference third-party actions by their upstream names and exact revisions. See the upstream repositories for [actions/checkout](https://github.com/actions/checkout), [actions/setup-node](https://github.com/actions/setup-node) and [aquasecurity/trivy-action](https://github.com/aquasecurity/trivy-action) for their respective licenses.
