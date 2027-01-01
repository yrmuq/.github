# Shared distribution errors

| Code | Meaning / Cause |
| --- | --- |
| `CI-DOCKER-001` | The report matrix references a job that does not supply the shared OCI matrix or is missing from the report job’s `needs` list. |
| `CI-DOCKER-002` | The static report matrix must specify both `variant` and `arch`. Use `include` for explicit pairs or the generated OCI matrix. |
| `CI-DOCKER-003` | The scheduled image reports omit, duplicate or add a target compared with the variants and architectures in `.github/project.yml`. Check the artifact names in `.github/workflows/trivy.yml`. |
| `CI-DOCKER-004` | A version or commit tag is still available, or the registry could not confirm its absence. Check publication before releasing the reservation. |
| `CI-RELEASE-001` | The cancellation request does not match the completed release run on main. |
| `CI-RELEASE-002` | npm already lists the reserved version. Reconcile the published package before cancellation. |
| `CI-RELEASE-003` | The draft, stable tag or reservation changed during the cancellation checks. |
| `CI-RELEASE-004` | A published Docker release no longer has the exact files from the original build. |
| `CI-RELEASE-005` | Staging already completed. Retry only the unfinished publication step. |
| `CI-DEV-001` | The container build number does not match the expected development version format. |
| `CI-ANDROID-001` | The stable base must have three numeric components. |
| `CI-ANDROID-002` | A dev release is public or more than one exists. |
| `CI-ANDROID-003` | The draft source or build number is invalid. |
| `CI-ANDROID-004` | APK planning requires an Android project on dev. |
| `CI-ANDROID-005` | The previous APK differs from the draft record. |
| `CI-ANDROID-006` | The downloaded previous APK failed its digest check. |
| `CI-ANDROID-007` | The expected development number changed before upload. |
| `CI-ANDROID-008` | The signed APK differs from the package tested on the emulator. |
| `CI-ANDROID-009` | The saved draft has an unexpected source, visibility or file digest. |
| `CI-ANDROID-010` | The application process was missing after the Android launch test. |
| `CI-ANDROID-011` | Select Full and FOSS together or omit the flavors field for a single Android package. |
| `CI-ANDROID-012` | A required Android runtime or test classpath resolved no dependencies. |
| `CI-ANDROID-013` | A requested APK is missing, unexpected or has an invalid digest. |
| `CI-ANDROID-014` | The installed application label does not match the selected release channel. |
| `CI-ASSETS-001` | The dev tag is public or appears in multiple releases. |
| `CI-ASSETS-002` | A required asset is empty, missing or a symbolic link. |
| `CI-ASSETS-003` | The development archive number is invalid. |
| `CI-ASSETS-004` | The desktop format must be AppImage or Flatpak. |
| `CI-ASSETS-005` | The desktop build number is invalid. |
| `CI-ASSETS-006` | APK drafts must use the Android publisher. |
| `CI-ASSETS-007` | The list of filenames is empty or contains an unsafe path. |
| `CI-ASSETS-008` | The target draft or its tag changed before upload. |
| `CI-ASSETS-009` | The uploaded files differ from the expected set or digests. |
| `CI-COMPANION-001` | The stable base changed during a client build. |
| `CI-COMPANION-002` | A verified client or container is missing. |
| `CI-COMPANION-003` | The client filename differs from the expected version or format. |
| `CI-COMPANION-004` | A component source is invalid or absent from the current history. |
| `CI-COMPANION-005` | The dev image no longer contains the verified manifests. |
| `CI-COMPANION-006` | A newer dev commit superseded the client build. |
| `CI-BUILD-001` | The desktop project has not enabled numbered builds. |
| `CI-BUILD-002` | Development version injection requires an x86_64 test build. |
| `CI-BUILD-003` | The requested desktop development step is unknown. |
| `CI-OCI-001` | The built image has the wrong architecture or provenance labels. |
| `CI-OCI-002` | The dev image source is no longer the branch head. |
| `CI-OCI-003` | The publisher requires stable mode and a valid stable tag. |
| `CI-OCI-004` | The archive digest, source, variant or architecture differs from the build record. |
| `CI-OCI-005` | A published image tag points to unexpected manifests. |
| `CI-OCI-006` | Another release became Latest before image promotion. |
| `CI-OCI-007` | The latest image differs from the verified release. |
| `CI-IMAGE-001` | The draft does not cover exactly the configured image variants. |
| `CI-IMAGE-002` | The dev tag no longer identifies the expected single architecture. |
| `CI-IMAGE-003` | The stable version changed before recording the container draft. |
| `CI-IMAGE-004` | The container source no longer matches dev. |
| `CI-IMAGE-005` | The saved container draft differs from the publication request. |
| `CI-LIBRARY-001` | Development archive preparation requires an npm library. |
| `CI-LIBRARY-002` | The requested library preparation step is unknown. |
| `CI-NPM-001` | Registry recovery requires an npm library. |
| `CI-NPM-002` | The original release run identifier or transaction schema is invalid. |
| `CI-NPM-003` | The selected run is not a successful release of the recorded main commit. |
| `CI-NPM-004` | The GitHub release or its file digests differ from the transaction. |
| `CI-NPM-005` | The version tag, source history or current program differs from the release. |
| `CI-NPM-006` | The original npm package is missing, expired or lacks verified provenance. |
| `CI-PROFILE-001` | A workflow output contains a newline. |
| `CI-PROFILE-002` | The input is missing, outside the project or a symbolic link. |
| `CI-PROFILE-003` | The project declares an unsupported setting. |
| `CI-PROFILE-004` | The project profile is unknown. |
| `CI-PROFILE-005` | The named identity field contains unsupported characters. |
| `CI-PROFILE-006` | The named setting must be a list of distinct entries. |
| `CI-PROFILE-007` | The Android profile requires Gradle, universal APKs and VERSION. |
| `CI-PROFILE-008` | An unsupported CPU architecture was declared. |
| `CI-PROFILE-009` | Build commands are empty or the check command is missing. |
| `CI-PROFILE-010` | An infrastructure or documentation project declared distributable packages. |
| `CI-PROFILE-011` | The Android application ID, activity or test commands are invalid. |
| `CI-PROFILE-012` | The Android certificate fingerprint or alias has an invalid format. |
| `CI-PROFILE-013` | Development and production Android certificates must differ. |
| `CI-PROFILE-014` | The project lacks an x86_64 target, package format or version file. |
| `CI-PROFILE-015` | Both AppImage and Flatpak must be configured. |
| `CI-PROFILE-016` | The numbered build setting must be boolean. |
| `CI-PROFILE-017` | Numbered desktop builds require a Cargo manifest and lockfile. |
| `CI-PROFILE-018` | The Flatpak app ID differs from the project ID. |
| `CI-PROFILE-019` | The declared Freedesktop runtime differs from the shared pin. |
| `CI-PROFILE-020` | The named desktop field is missing or unsafe. |
| `CI-PROFILE-021` | The Flatpak URL or key fingerprint has an invalid format. |
| `CI-PROFILE-022` | The key transition has inconsistent versions, digest or options. |
| `CI-PROFILE-023` | The preferences path must remain inside the configuration directory. |
| `CI-PROFILE-024` | The native launch or upgrade command is missing. |
| `CI-PROFILE-025` | The project has no usable output filenames. |
| `CI-PROFILE-026` | The Docker profile requires the Docker distribution format. |
| `CI-PROFILE-027` | The image license identifier contains unsupported characters. |
| `CI-PROFILE-028` | The Node.js version must contain three pinned numeric components. |
| `CI-PROFILE-029` | The companion name, directory, format or build command is invalid. |
| `CI-PROFILE-030` | The client APK signing certificate fingerprint is missing or invalid. |
| `CI-PROFILE-031` | The container variant name contains unsupported characters. |
| `CI-PROFILE-032` | A Docker base stage does not pin Ubuntu 26.04 by digest or an empty stage appears before the final stage. |
| `CI-PROFILE-048` | The final scratch stage must start by copying the full root filesystem of a named Ubuntu stage. |
| `CI-PROFILE-033` | The requested refresh stage does not exist in the Dockerfile. |
| `CI-PROFILE-034` | The project lacks image variants or a startup test. |
| `CI-PROFILE-035` | A declared distribution format lacks a build command. |
| `CI-PROFILE-036` | Development path exclusions differ from the shared program filters. |
| `CI-PROFILE-037` | The release schedule differs from Friday at 17:00 UTC. |
| `CI-PROFILE-038` | Container, library and desktop development builds must target dev. |
| `CI-PROFILE-039` | The security schedule differs from Friday at 09:00 UTC. |
| `CI-PROFILE-040` | The version status option must be a boolean. |
| `CI-PROFILE-041` | The version verification caller does not match the shared status workflow. |
| `CI-RECOVERY-001` | Cancellation does not identify the expected private release. |
| `CI-RECOVERY-002` | The reservation tag or its commit differs from the transaction. |
| `CI-RECOVERY-003` | The stable tag exists, deployment started or main moved. |
| `CI-RECOVERY-004` | The assets on the draft differ from the recorded uploads. |
| `CI-RECOVERY-005` | The selected release is unpublished, preliminary or incorrectly tagged. |
| `CI-RECOVERY-006` | The recovery tag is not a stable version. |
| `CI-RECOVERY-007` | The requested version is no longer Latest. |
| `CI-RECOVERY-008` | The verified release lacks the named file. |
| `CI-RECOVERY-009` | The downloaded release file differs from its published digest. |
| `CI-RECOVERY-010` | The requested image is absent from the project release. |
| `CI-RECOVERY-011` | The image index differs from the release record. |
| `CI-RECOVERY-012` | The Android process or crash log does not establish a clean startup. |
| `CI-RECOVERY-013` | The previous release also failed its startup check. |
| `CI-RECOVERY-014` | The crash could not be reproduced on the selected release. |
| `CI-RECOVERY-015` | The two independent crash reports disagree. |
| `CI-RECOVERY-016` | The evidence identifies an unsupported package type. |
| `CI-RECOVERY-017` | The exit status is not a confirmed crash signal. |
| `CI-RECOVERY-018` | Release identity or files changed after the crash checks. |
| `CI-RECOVERY-019` | The previous version did not become Latest. |
| `CI-RECOVERY-020` | The release changed immediately before withdrawal. |
| `CI-RECOVERY-021` | The withdrawn release is still visible. |
| `CI-RECOVERY-022` | The retained stable tag no longer points to its original commit. |
| `CI-REGISTRY-001` | The OCI archive or its metadata is missing or linked. |
| `CI-REGISTRY-002` | The anonymous pull target lacks a valid GHCR digest. |
| `CI-REGISTRY-003` | The published container release does not match the recorded version and files. |
| `CI-REGISTRY-004` | The recorded container variants differ from the project. |
| `CI-REGISTRY-005` | The version and commit tags do not share the verified manifests. |
| `CI-REGISTRY-006` | The replacement image set is incomplete or ambiguous. |
| `CI-REGISTRY-007` | The registry package is outside the expected repository. |
| `CI-REGISTRY-008` | The failing image has changed since publication. |
| `CI-REGISTRY-009` | The fallback manifests do not match the verified previous release. |
| `CI-REGISTRY-010` | A newer or unexpected latest tag must be preserved. |
| `CI-REGISTRY-011` | The failing index is shared with another tag or cannot be identified uniquely. |
| `CI-REGISTRY-012` | The registry tag set changed immediately before retirement. |
| `CI-PUBLISH-001` | The latest stable release has an invalid version. |
| `CI-PUBLISH-002` | There are no new program commits to number. |
| `CI-PUBLISH-003` | Existing version tags conflict with a first release. |
| `CI-PUBLISH-004` | The requested version increment is unsupported. |
| `CI-PUBLISH-005` | The next major or minor version is already allocated. |
| `CI-PUBLISH-006` | The application metadata refers to another Flatpak ID. |
| `CI-PUBLISH-007` | The metadata needs exactly one release history. |
| `CI-PUBLISH-008` | The application version has an invalid format. |
| `CI-PUBLISH-009` | The version already exists in the Flatpak history. |
| `CI-PUBLISH-010` | The version field in the named file is missing or ambiguous. |
| `CI-PUBLISH-011` | No version writer exists for the named file. |
| `CI-PUBLISH-012` | GitHub did not preserve the saved reservation identity or content. |
| `CI-PUBLISH-013` | The draft tag, commit or visibility changed before saving. |
| `CI-PUBLISH-014` | A placeholder draft cannot be tied to the original unused reservation. |
| `CI-PUBLISH-015` | The release mode does not match the workflow event. |
| `CI-PUBLISH-016` | Multiple unfinished reservations exist. |
| `CI-PUBLISH-017` | Only the matching original release run may resume this reservation. |
| `CI-PUBLISH-018` | The requested source is no longer the head of main. |
| `CI-PUBLISH-019` | The merge result does not match the reviewed dev tree. |
| `CI-PUBLISH-020` | The first release source differs from dev. |
| `CI-PUBLISH-021` | A manual patch requires confirmation that it contains only fixes. |
| `CI-PUBLISH-022` | The selected draft does not belong to this release run and source. |
| `CI-PUBLISH-023` | The existing public release does not match the version commit. |
| `CI-PUBLISH-024` | The release APK differs from the signed package tested on the emulator. |
| `CI-PUBLISH-025` | A retry produced different bytes after deployment started. |
| `CI-PUBLISH-026` | No successful check was found for the exact reserved version tag. |
| `CI-PUBLISH-027` | The published tag or release identity changed before cleanup. |
| `CI-PUBLISH-028` | The signed Flatpak repository has not passed deployment verification. |
| `CI-PUBLISH-029` | The draft files or digests differ from the staged set. |
| `CI-PUBLISH-030` | The main branch advanced during publication. |
| `CI-PUBLISH-031` | The verified version commit cannot be pushed without the designated credential. |
| `CI-PUBLISH-032` | The remote main branch did not receive the verified version commit. |
| `CI-PUBLISH-033` | Latest, the published files or the version tag differ from the transaction. |
| `CI-PUBLISH-034` | GitHub did not identify the new version verification run. |
| `CI-PUBLISH-035` | The version verification run has an unexpected identity, actor, tag or commit. |
| `CI-PUBLISH-036` | The current version verification run did not succeed. |
| `CI-PUBLISH-037` | The version verification or status reporting job lacks a successful result. |
| `CI-VERSION-001` | Only the release publisher may request a version check. |
| `CI-VERSION-002` | The reservation tag does not encode a valid mode, source and version. |
| `CI-VERSION-003` | The requested reservation does not match the checked out commit. |
| `CI-VERSION-004` | The version commit must be a direct child of the reviewed main commit. |
| `CI-VERSION-005` | The independently generated version tree differs from the reserved commit. |
| `CI-VERSION-006` | The verification request lacks the publisher identity, reserved tag or shared revision. |
| `CI-VERSION-007` | GitHub did not confirm the expected status for this commit and attempt. |
| `CI-SCAN-001` | The pre-merge source is not a full commit identifier. |
| `CI-SCAN-002` | No successful security scan was found for the reviewed dev commit. |
| `CI-SCAN-003` | The security report covers another source or lies outside the freshness window. |
| `CI-SCAN-004` | The vulnerability database was expired, stale or not verifiable. |
| `CI-SCAN-005` | The scan lacks the required package or lockfile coverage. |
| `CI-SCAN-006` | A finding is missing its advisory, package, installed version or severity. |
| `CI-SCAN-007` | The waiver check returned no package coverage. |
| `CI-SCAN-008` | A waiver could not be identified by a unique advisory statement. |
| `CI-SCAN-009` | A suppressed finding is missing from the full scan. |
| `CI-SCAN-010` | The waiver list has an invalid format. |
| `CI-SCAN-011` | A waiver lacks required information, expired or exceeds the allowed duration. |
| `CI-SCAN-012` | The published fix could not be verified using a supported registry. |
| `CI-SCAN-013` | The reported fixed version has an unsupported format. |
| `CI-SCAN-014` | The npm registry request for the affected package failed. |
| `CI-SCAN-015` | The crates.io release lookup failed. |
| `CI-SCAN-016` | A high or critical finding lacks a conclusive fix check. |
| `CI-SCAN-017` | An applicable released fix blocks publication for an unwaived high or critical finding. |
| `CI-DESKTOP-001` | The test compositor exited or did not open a Wayland socket in time. |
| `CI-DESKTOP-002` | The application did not show a window on the requested display server. |
| `CI-DESKTOP-003` | The native launch did not reach a visible surface. Inspect the application log and exit status. |
| `CI-DESKTOP-004` | An AppImage contains a library that must come from the host. |
| `CI-DESKTOP-005` | No verified AppImage tool is available for this CPU architecture. |
| `CI-DESKTOP-006` | The downloaded artifacts must contain exactly one AppImage for the test host. |
| `CI-DESKTOP-007` | The native launch test requires a supported Ubuntu or Fedora host. |
| `CI-NPM-007` | The npm registry did not return a package or a confirmed missing version. |
| `CI-NPM-008` | The npm Latest tag or archive integrity failed to match the published package in time. |
| `CI-COMPANION-007` | The client build received an invalid release or development version. |
| `CI-APT-001` | APT returned an incomplete simulation or proposed removing packages. |
| `CI-APT-002` | A package index, image pull or upgrade simulation failed or timed out. |
| `CI-APT-003` | The published manifest has no unique verified image for the selected architecture. |
| `CI-APT-004` | The image does not match the published architecture, version, revision or cache key format. |
| `CI-APT-005` | Ubuntu checks require an explicit refresh stage or a dedicated cache input. |
| `CI-APT-006` | The latest release lacks a stable version or full source revision. |
| `CI-APT-007` | A package report is stale or covers another release. |
| `CI-APT-008` | The package check selected an unknown target or an invalid refresh mode or key. |
| `CI-APT-009` | The package checks did not cover all configured images and architectures. |
| `CI-APT-010` | The package cache key must be a SHA-256 digest. |
| `CI-APT-011` | The dedicated cache input must be a declared text input mounted by each Dockerfile, separate from version files and stage refresh. |
| `CI-APT-012` | A rebuilt image still has pending package upgrades. Check the package step and mirror freshness. |
| `CI-APT-013` | The package inventory exceeds the total OCI label budget. |
| `CI-APT-014` | Published OCI inventory chunks are missing, malformed or oversized. |
| `CI-APT-015` | A package record is incomplete or contains an invalid package name, version or stage key. |
| `CI-APT-016` | The local Debian version comparator failed. |
| `CI-APT-017` | A refreshed Ubuntu index returned no reliable candidate for an intermediate package. |
| `CI-APT-018` | The stage layout no longer matches the recorded upgrade plan. |
| `CI-APT-019` | Stage refresh decisions conflict with the release mode or target. |
| `CI-APT-020` | A BuildKit stage produced a missing, linked or oversized package database. |
| `CI-APT-021` | A stage contains a duplicate package or a package outside the target architecture. |
| `CI-APT-022` | A rebuilt stage did not reach a required package version. |
| `CI-APT-023` | The final image inventory differs from the checked stage records. |
| `CI-APT-024` | The Dockerfile changed before BuildKit could export stage data. |
| `CI-APT-025` | The proposed runtime update does not advance the installed version. |
| `CI-RECOVERY-026` | No unique, verified container image exists for the selected recovery architecture. |
| `CI-RECOVERY-027` | Service withdrawal requires a confirmed startup failure and a prior working image on the same architecture. |
| `CI-DOCKER-005` | Image verification switches must be boolean and single-stage inventory requires a named refresh stage. |
| `CI-DOCKER-006` | The recovery script must be a declared shell script input. |
| `CI-SCAN-018` | The retained image report does not match the pre-merge source, variant, digest format or architecture. |
| `CI-SCAN-019` | No verified copy of a required Trivy database is available within seven days. |
| `CI-SCAN-020` | A database receipt, source, file, inventory or version could not be verified. |
| `CI-SCAN-021` | A deferred release scan still needs a fresh database. |
| `CI-SCAN-022` | Could not inspect the scan target for Java archives. |
| `CI-SCAN-040` | A required Trivy evidence file is missing, unreadable or invalid. |
| `CI-SCAN-041` | Scan timestamps or the scanned source do not match the release. |
| `CI-SCAN-042` | Trivy database timestamps are invalid or newer than the scan. |
| `CI-SCAN-043` | A scanned database exceeds 168 hours of age at publication. |
| `CI-SCAN-044` | Scanned Docker metadata or target digests differ from the release. |
| `CI-SCAN-045` | Invalid pre-merge fallback record. |
| `CI-SCAN-046` | The published release is missing its Trivy fallback marker. |
| `CI-SCAN-050` | The published release contains an invalid or duplicate Trivy fallback marker. |
| `CI-SCAN-051` | The published fallback release, source or tag changed before verification. |
| `CI-SCAN-052` | The fallback image references differ from the published image manifest or its checksum. |
| `CI-SCAN-053` | Required source or image rescan evidence is incomplete or covers a different release. |
| `CI-SCAN-054` | A fallback rescan still needs a fresh vulnerability database. |
| `CI-SCAN-055` | Only a scheduled or manual report on main can confirm a fallback rescan. |
| `CI-APT-027` | Single-stage package tracking requires exactly one Ubuntu stage. |
| `CI-APT-026` | The fixture builder lacks its test tool or the tool leaked into the runtime image. |
| `CI-PROFILE-042` | Development desktop packages need numbering, a stable title and a separate application ID. |
| `CI-DESKTOP-008` | The packaged desktop launcher has the wrong channel name. |
| `CI-WRAP-001` | An externally versioned wrapper must declare only x86_64 Flatpak and vendor commands. |
| `CI-WRAP-002` | Manifest, runtime, update URL, libraries or pinned key differ from the profile. |
| `CI-WRAP-003` | The update URL does not belong to this repository. |
| `CI-WRAP-004` | The vendor package or wrapper fingerprint is invalid. |
| `CI-WRAP-005` | The vendor version does not have four numeric parts. |
| `CI-WRAP-006` | The requested withdrawal does not identify a current bundle and distinct fallback. |
| `CI-WRAP-007` | The daily build encountered a withdrawn version. Verify a fix before manual publication. |
| `CI-WRAP-008` | The fallback changed after verification. |
| `CI-WRAP-009` | The latest bundle changed before withdrawal. |
| `CI-WRAP-010` | The verified fallback is not the latest public release. |
| `CI-WRAP-011` | The release selected for removal changed during recovery. |
| `CI-WRAP-012` | The named Flatpak operation failed at the reported command. |
| `CI-PROFILE-043` | Desktop settings checks require an isolated development ID and a supported settings area. |
| `CI-PROFILE-044` | The development settings path must be relative and separate from stable settings. |
| `CI-PROFILE-045` | Settings probes require different values for the same nonempty keys in both channels. |
| `CI-PROFILE-046` | The verification caller uses a different desktop package name or application ID. |
| `CI-PROFILE-047` | The first parent of the tested merge differs from the pull request base. |
| `CI-PUBLISH-038` | The reservation stored in the version commit is invalid. |
| `CI-PUBLISH-039` | The incomplete release draft could not be matched to the original reservation. |
| `CI-DESKTOP-009` | The process exited early or its main window disappeared. |
| `CI-DESKTOP-010` | The application log reported a loader, graphics, font or display failure. |
| `CI-DESKTOP-011` | The test could not request or complete a clean window close. |
| `CI-DESKTOP-012` | The application settings were missing or changed unexpectedly after restart. |
| `CI-DESKTOP-013` | The installed Flatpak commit differs from the expected build. |
| `CI-RECOVERY-023` | The original workflow run did not identify a failed native launch. |
| `CI-RECOVERY-024` | The crash evidence lacks a matching desktop session. |
| `CI-ASSETS-010` | The prior development package differs from the original Actions artifact digest. |
| `CI-RECOVERY-025` | The run history cannot prove that the interrupted reservation stopped before a successful preparation. |
| `CI-PROFILE-049` | The profile does not specify supported settings files and a display name for resize checks. |
| `CI-PUBLISH-040` | Android recovery does not match the failed dispatch, original merge or exact caller-only replacement. |
| `CI-PUBLISH-041` | The Android workflow was called for a non-Android project. |
| `CI-WRAP-013` | A durable withdrawal reference is malformed. |
| `CI-WRAP-014` | The resolved vendor version is older than the current release. |
| `CI-WRAP-015` | Replacement requires the exact manually approved latest release ID. |
| `CI-WRAP-016` | The deployed app and both signed catalogs could not be verified together. |
| `CI-WRAP-017` | The previous signing key is valid only for the pinned history checkpoint. |
| `CI-NODE-001` | Invalid npm package identity or node manifest. |
| `CI-NODE-002` | Missing or invalid packaged file. |
| `CI-NODE-003` | Package includes a forbidden file or bundled n8n-workflow. |
| `CI-NODE-004` | Dependency resolved outside its installed package. |
| `CI-NODE-005` | The package did not load the host n8n-workflow. |
| `CI-NODE-006` | An expected package export or icon is missing. |
| `CI-NPM-009` | Library workflows are missing the protected npm publisher or blocking pull request scan. |
| `CI-NPM-010` | Promotion requires an npm library with protected version verification enabled. |
