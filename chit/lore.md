## Required Behavior

- Keep shared workflow entry points compatible during rollout because callers follow main immediately.
- Do not use project commands in privileged jobs. Project code and build outputs cross a trust boundary before signing.
- Verify Android signing against the existing public certificate because changing keys prevents in-place upgrades.
