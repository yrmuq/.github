## Required Behavior

- Use fresh Trivy data first. A verified fallback must retain its upstream timestamp and stay within 168 hours at scan and release time. Preserve the hidden fallback marker when editing release notes so fresh checks can revisit the exact published revision and images.

- Keep shared workflow entry points compatible during rollout because callers follow main immediately.
- Do not use project commands in privileged jobs. Project code and build outputs cross a trust boundary before signing.
- Verify Android signing against the existing public certificate because changing keys prevents in-place upgrades.
- Keep the default single Android package for unflavored apps. Projects opting into Full and FOSS publish both stable packages and add FOSS to drafts only on request. Accept a verified legacy ARM64 draft for the first upgrade.
- Keep version verification read-only. The publisher checks the private draft before dispatch because the verifier cannot read draft releases with its token.
- Keep version status reporting opt-in. A dispatched job alone may leave the required check pending. Only the isolated reporter can write statuses, after read-only verification succeeds.
- Enable numbered desktop drafts only for migrated callers. Older update checks reject development suffixes.
- Reuse desktop packages from successful Actions runs. Read-only build jobs cannot see the private draft.
- Reuse each companion package only for an identical source and version because the client and image embed the same build number.
- Confirm that published channels are clear before freeing a reservation. Images and npm packages may be visible before the GitHub release.

- Preserve each Ubuntu refresh decision in the reservation so a retry uses the original package plan even after a mirror changes.
- Inherit the published package cache key on later builds to avoid selecting a layer from before the refresh.
- Recover an incomplete draft only from the same run and the matching reservation in the version commit. Retain the original date so a retry after midnight reproduces the same tree.
- Match both the package and display server in crash confirmations. A successful X11 launch cannot verify a Wayland failure.
- Keep separate package cache keys for stages that share a refresh input. An upgrade to the compiler alone must preserve unrelated runtime layers.
- Allow an empty final Docker stage only when it first imports a complete named Ubuntu stage. Keep the original pin and package refresh checks on the source stages.

## Compatibility Workarounds

- Rebuild AppStream from the verified stable apps. Unchanged catalog commits can retain an obsolete signature after a key rotation. Keep this until Flatpak refreshes signatures for unchanged catalog data.

- Include the reserved tag and target commit on every release draft update. GitHub has returned an `untagged-*` placeholder after a body-only update. Keep the explicit fields until GitHub reliably preserves both.

## External Compatibility Constraints

- A vendor-versioned Flatpak can have multiple wrapper builds at one tag. Match the package and wrapper fingerprints before skipping a scheduled build. Keep the existing download names and signed update origin.
- Use the Cargo desktop layout only when `desktop.package_layout: cargo` is explicit. Other Rust applications keep their existing package and test commands.

- Vendor withdrawals need an independent hold ref because publishing another build under a fallback tag replaces its notes. Never remove an existing release before verifying the new live installation and checking the approved release ID.

- Keep the npm publisher tied to the caller’s release workflow. Moving the caller breaks its registry identity. Promote the verified version before npm so rejected updates cannot reach users.
- Keep the stable n8n package name unchanged. Stage numbered development archives with separate package, node and credential IDs.
- The shared mirror covers every supported profile. Track n8n library checks in the caller mirrors. The host renders the node settings and owns language and theme selection.
