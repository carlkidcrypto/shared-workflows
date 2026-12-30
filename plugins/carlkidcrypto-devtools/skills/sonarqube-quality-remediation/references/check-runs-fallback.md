# SonarCloud Check-Runs Fallback (When `sonarcloud.io` Egress Is Blocked)

When running inside a sandbox or network environment where direct HTTPS requests to `https://sonarcloud.io/api/...` fail (`Failed to connect to sonarcloud.io port 443`), fetch the exact per-line SonarCloud findings directly from GitHub's Check Runs Annotations API using `gh`:

```bash
HEAD_SHA=$(gh pr view <PR_NUM> --repo <owner>/<repo> --json headRefOid --jq '.headRefOid')
CHECK_ID=$(gh api --paginate "repos/<owner>/<repo>/commits/${HEAD_SHA}/check-runs?per_page=100" \
  --jq '.check_runs[] | select(.name | test("Sonar"; "i")) | .id' | head -n 1)
gh api "repos/<owner>/<repo>/check-runs/${CHECK_ID}/annotations"
```

## Key Detail
- Always pass `--paginate` and `?per_page=100`: repositories with large CI matrices (e.g. `ezsnmp`) exceed GitHub's default 30 check-runs per page, so an unpaginated query silently misses `SonarCloud Code Analysis`.
- Each annotation includes `path`, `start_line`, `end_line`, `title` (exact rule message), and the direct SonarCloud issue link.
