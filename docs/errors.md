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
