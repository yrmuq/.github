# Docker report validation errors

| Code | Meaning / Cause |
| --- | --- |
| `CI-DOCKER-001` | The report matrix references a job that does not supply the shared OCI matrix or is missing from the report job’s `needs` list. |
| `CI-DOCKER-002` | The static report matrix must specify both `variant` and `arch`. Use `include` for explicit pairs or the generated OCI matrix. |
| `CI-DOCKER-003` | The scheduled image reports omit, duplicate or add a target compared with the variants and architectures in `.github/project.yml`. Check the artifact names in `.github/workflows/trivy.yml`. |
