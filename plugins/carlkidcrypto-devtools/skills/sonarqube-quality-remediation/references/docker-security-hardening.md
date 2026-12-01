# SonarCloud Docker Security Hardening Playbook

Reference remediation patterns for SonarCloud `docker:S*` supply-chain security vulnerabilities (validated on `carlkidcrypto/purpleair-matterbridge#209`, raising Security Rating from **E** (`5.0`) to **A** (`1.0`) with 0 vulnerabilities).

| Rule | Severity | Anti-Pattern | Verified Remediation |
| :--- | :--- | :--- | :--- |
| `docker:S8482` | BLOCKER | `curl https://deb.nodesource.com/setup_26.x \| bash -` | Use an official verified base image (e.g., `FROM node:26-slim`) instead of piping remote scripts into `bash`. |
| `docker:S8543` | MAJOR | `npm install --global npm@latest` | Remove floating `@latest` installs; use the bundled `npm` shipped in `node:<major>-slim` or pin exact versions with a lockfile. |
| `docker:S6505` | MAJOR | `npm install ...` without `--ignore-scripts` | Pass `--ignore-scripts` to `npm ci` and `npm install` commands inside Dockerfiles. |
| `docker:S6506` | MAJOR | `curl --location https://.../uv.tar.gz \| tar ...` | Replace `curl \| tar` with a pinned multi-stage copy from the official image: `COPY --from=ghcr.io/astral-sh/uv:<version> /uv /usr/local/bin/uv` (also fixes multi-arch amd64/arm64 portability). |
| `docker:S8541` | MAJOR | `uv pip install -r requirements.txt` (allows sdist setup scripts) | Add `--no-build` (or `--only-binary :all:`) to `uv pip install` / `pip install`. |
| `docker:S8544` | MAJOR | Unhashed `requirements.txt` (transitive versions unlocked) | Compile universal SHA-256 hashes into `docker/requirements.txt` and install with `--require-hashes`. |

## Generating Multi-Arch Hashed `docker/requirements.txt`

```bash
uv pip compile docker/requirements.txt \
  --generate-hashes \
  --universal \
  --python-version 3.14 \
  --no-header \
  -o docker/requirements.txt
```

Then install inside `docker/Dockerfile`:

```dockerfile
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
...
RUN uv venv --python 3.14 /opt/logger-venv \
    && uv pip install --python /opt/logger-venv/bin/python \
       --no-cache --no-build --require-hashes \
       --requirement /opt/logger-requirements.txt
```

## Local Verification Before Opening PR

1. Build the image locally and smoke-test all expected runtimes and entrypoints (`node --version`, `npm --version`, `python3 --version`, key imports, CLI `--version`), then remove the temporary test image (`docker rmi`).
2. Confirm SonarCloud PR Quality Gate returns `status: "OK"`, `new_security_rating: "1"` (**A**), and `0` open issues.
