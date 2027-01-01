---
name: local-validation-and-dev
description: >-
  Local development environment preflight, git worktree isolation, and full
  validation sequence for carlkidcrypto repositories (ezsnmp, ezsnmp_data_logger,
  purpleair_api, purpleair_data_logger, shared-workflows, etc.). Covers macOS/Linux
  PATH, PKG_CONFIG_PATH, and DYLD_LIBRARY_PATH setup, sibling worktree isolation,
  formatting/linting (black, clang-format, yamllint, actionlint), native C++/Python
  builds and tests (setup.py build_ext, pytest, meson), Doxygen + Sphinx doc builds,
  and temporary build artifact cleanup.
---

# Local Validation & Development Preflight

Use this skill before running local builds, linters, tests, or documentation builds in any `carlkidcrypto` repository.

---

## 1. Environment Preflight (`PATH`, `PKG_CONFIG_PATH`, `DYLD_LIBRARY_PATH`)

Non-interactive agent shells often miss Homebrew, Framework Python, and native library pkg-config paths. Run or source [env_preflight.sh](scripts/env_preflight.sh) before invoking compilers, linters, or test runners:

```bash
# Source into current shell
source plugins/carlkidcrypto-devtools/skills/local-validation-and-dev/scripts/env_preflight.sh

# Or inspect / eval printed exports
eval "$(plugins/carlkidcrypto-devtools/skills/local-validation-and-dev/scripts/env_preflight.sh --print)"
```

What `env_preflight.sh` configures (only adding directories that exist on disk):
- **macOS `PATH`**:
  - `/Library/Frameworks/Python.framework/Versions/3.14/bin`
  - `/Library/Frameworks/Python.framework/Versions/3.13/bin`
  - `/opt/homebrew/bin` and `/opt/homebrew/sbin`
  - `/opt/homebrew/opt/openssl@3/bin`, `/opt/homebrew/opt/net-snmp/bin`, `/opt/homebrew/opt/libpq/bin` (plus `/usr/local/opt/...` fallbacks)
- **macOS `PKG_CONFIG_PATH`**:
  - `/opt/homebrew/opt/openssl@3/lib/pkgconfig`
  - `/opt/homebrew/opt/net-snmp/lib/pkgconfig`
  - `/opt/homebrew/opt/libpq/lib/pkgconfig`
  - `/opt/homebrew/lib/pkgconfig` and `/usr/local/lib/pkgconfig`
- **macOS `DYLD_LIBRARY_PATH`**:
  - `/opt/homebrew/opt/openssl@3/lib`, `/opt/homebrew/opt/net-snmp/lib`, `/opt/homebrew/opt/libpq/lib`
- **Linux `PATH` & `PKG_CONFIG_PATH`**:
  - `/usr/local/bin`, `/usr/local/sbin`, `~/.local/bin`
  - `/usr/lib/pkgconfig`, `/usr/lib/x86_64-linux-gnu/pkgconfig`, `/usr/lib/aarch64-linux-gnu/pkgconfig`, `/usr/local/lib/pkgconfig`
- **Windows 11 + WSL2 (`Ubuntu-24.04`)**:
  - Run all POSIX `.sh` scripts (`env_preflight.sh`, `lint_ci.sh`, `wt_preflight.sh`, `update_local_desktop.sh`) and `validate_local.py` inside WSL2 (`Ubuntu-24.04`) where Git repositories and native C/C++/Python/Node toolchains live.
  - Refresh the local Windows `carlkidcrypto-devtools` mirror in one command via [sync_plugin_windows.ps1](scripts/sync_plugin_windows.ps1) (pulls `shared-workflows` `main` in WSL2 and runs `robocopy /MIR`).
  - Pass `--python <venv-python>` to `update_local_desktop.sh` when not on macOS Framework Python.
  - Set `WORKSPACE_ROOT` (e.g. `WORKSPACE_ROOT=$HOME/Github`) or pass `--root` explicitly when repository roots differ from `~/Documents/GitHub`.

---

## 2. Git Worktree Isolation

> [!IMPORTANT]
> **Never build, test, or switch branches in `<workspace_root>/<repo>`.**
> Multiple agents and background workflows operate concurrently. Keep the primary checkout clean on `main` and isolate all edits and builds in a sibling worktree.

1. **Discover active worktrees** first to avoid branch or directory collisions:
   ```bash
   git worktree list
   ```
2. **Create a sibling worktree** under `<workspace_root>` (never hardcode user-specific home paths):
   ```bash
   git fetch origin
   git worktree add -b <branch-name> <workspace_root>/wt-<repo>-<task-name> origin/main
   cd <workspace_root>/wt-<repo>-<task-name>
   ```
   - **Detached Worktree Pattern for Colliding Branches**: If another active worktree already has `<branch-name>` checked out (`fatal: '<branch>' is already used by worktree at ...`), **never** touch or delete that worktree. Instead, create a disposable detached worktree and push via refspec:
     ```bash
     git worktree add --detach <workspace_root>/wt-<repo>-pr-<num> origin/<branch-name>
     cd <workspace_root>/wt-<repo>-pr-<num>
     # merge / fix / test, then push:
     git push origin HEAD:refs/heads/<branch-name>
     ```
3. **Initialize tracked submodules (when present)**:
   If the repository tracks git submodules (e.g., `third_party/ezsnmp`), initialize them inside the worktree before building:
   ```bash
   git submodule update --init --depth 1 third_party/ezsnmp
   ```
4. **Run all commands inside `<workspace_root>/wt-<repo>-<task-name>`** (dependency installs, `build_ext`, `meson`, `pytest`, formatters, `gh pr create`).
5. **Prune cleanly** after the PR is merged or closed (never touch another agent's active worktree):
   ```bash
   git worktree remove <workspace_root>/wt-<repo>-<task-name>
   git worktree prune
   git worktree list
   ```
   *(Note: If the worktree contains an initialized submodule, `git worktree remove` fails with `fatal: working trees containing submodules cannot be moved or removed`. After confirming the worktree is yours and cleanly merged/submitted, remove it with `rm -rf <workspace_root>/wt-<repo>-<task-name> && git worktree prune`.)*

---

## 3. Full Local Validation Order

Run checks in this order (fast static checks first, then native builds/tests, then documentation), or use [validate_local.py](scripts/validate_local.py) to auto-detect and run applicable steps:

```bash
python3 plugins/carlkidcrypto-devtools/skills/local-validation-and-dev/scripts/validate_local.py \
  --repo <workspace_root>/wt-<repo>-<task-name>
```

Available flags for `validate_local.py`:
- `--repo <path>`: Repository or worktree path (default: `.`).
- `--skip-python`: Skip `black --check`, `setup.py build_ext --inplace`, and `pytest`.
- `--skip-cpp`: Skip `clang-format` and `meson` setup/compile/test.
- `--skip-docs`: Skip `doxygen` and `sphinx-build`.
- `--skip-workflows`: Skip `yamllint` and `actionlint`.
- `--no-werror`: Disable `--werror` during Meson C++ setup (enabled by default to match CI).
- `--keep-artifacts`: Keep temporary build/doc directories after validation.

Manual equivalent sequence:

1. **Python formatting**:
   ```bash
   black --check .
   ```
   - **Default Line Length (`88`)**: Always run `black` with its default line length (`88`, matching `reusable_python_black.yml`'s `black --check .`) unless a repository's `pyproject.toml` explicitly overrides `line-length`. Passing `--line-length 100` locally causes CI `black` failures.
   - **WSL2 Non-Interactive `git push` with `~/.local/bin/gh`**: When `GIT_TERMINAL_PROMPT=0` triggers `fatal: could not read Username for 'https://github.com': terminal prompts disabled` after installing or upgrading `gh` in `~/.local/bin/gh`, pass `-c "credential.helper=!$HOME/.local/bin/gh auth git-credential"` to `git push` (or re-run `gh auth setup-git`).
2. **C/C++ formatting**:
   ```bash
   clang-format -n -Werror <cpp-and-header-files>
   ```
   - **Versioned `clang-format` on Ubuntu/WSL2**: Check `clang-format-20`, `clang-format-19`, `clang-format-18`, and `clang-format` (preferring the version matching CI, currently `clang-format-20`) rather than skipping formatting when unversioned `clang-format` is absent, so CI never has to open `auto-clangformat-*` PRs.
3. **TypeScript / JavaScript / C# formatting & linting** (when applicable):
   - TypeScript / Matterbridge (`purpleair-matterbridge`): `npm run lint` (`oxlint`), `npm run format:check` / `npm run format` (`oxfmt`), `npm run typecheck` (`tsc`), `npm test` (`vitest run`), `npm run build` (`tsc`).
     - **In-Container Full Peer-Dep Validation (WSL2 + Docker Desktop)**: Docker Desktop on Windows 11 is directly callable from WSL2 (`Ubuntu-24.04`). For plugins whose peer dependency (`matterbridge`) is installed globally in the container rather than in `devDependencies`, build the image locally and run `npm run typecheck` + `npx vitest run` inside it by copying the worktree to `/tmp/test-work` (preventing container non-root `EACCES` on bind-mounted host files) and symlinking `/opt/matterbridge/lib/node_modules/matterbridge`.
   - JavaScript / JSON (SWIG bindings): `npx prettier --check "javascript/**/*.{js,json}"` (format with `--write`).
   - C# (SWIG bindings): `csharpier check csharp/` (format with `csharpier format csharp/`).
4. **GitHub Actions workflows**:
   ```bash
   yamllint .github/workflows
   actionlint
   ```
5. **Python native extension build & test suite**:
   ```bash
   python3 setup.py build_ext --inplace && pytest
   ```
   *(For unittest-based suites: `cd tests && python3 -m unittest`. Target ~500 lines per test module and split thematic suites before reaching 1,000 lines.)*
6. **C++ Meson build & test suite** (pass `cpp_tests` when `meson.build` lives under `cpp_tests/`):
   ```bash
   meson setup .meson_build_validate cpp_tests --werror
   meson compile -C .meson_build_validate
   meson test -C .meson_build_validate --print-errorlogs
   ```
7. **Documentation (Doxygen + Sphinx)**:
   Always create `doxygen_docs_build/doxygen` before running `doxygen .doxygen`, and run Sphinx **while the in-place compiled extension (`_*.so` / `_*.pyd`) is still present** (before artifact cleanup) so `autodoc` does not fail `-W` with `autodoc.import_object` warnings:
   ```bash
   mkdir -p doxygen_docs_build/doxygen && doxygen .doxygen && sphinx-build -b html -W sphinx_docs_build sphinx_docs_build/_build/html
   ```

---

## 4. Temporary Build Artifact Cleanup

Always leave the worktree clean before staging (`git add <file1> <file2>`) and pushing:

- `validate_local.py` automatically removes temporary artifacts it created (`build/`, `*.egg-info`, `.meson_build_validate/`, `.pytest_cache/`, `doxygen_docs_build/doxygen/`, `sphinx_docs_build/_build/`, and newly generated untracked `*_wrap.*` / `*.so` / `*.pyd` files) unless `--keep-artifacts` is passed.
- If running commands manually, remove temporary outputs and verify with `git status`:
  ```bash
  rm -rf build *.egg-info .meson_build_validate doxygen_docs_build/doxygen sphinx_docs_build/_build .pytest_cache
  git status
  ```

---

## 5. Cross-Platform C++ & Python Testing Pitfalls

- **Net-SNMP `snmp_parse_args()` `getopt()` Reset & Thread Safety (C++)**:
  - Reset glibc `getopt()` state with `optind = 0;` before `snmp_parse_args()` on Linux (and `optind = 1; optreset = 1;` on BSD/macOS) so repeated in-process calls re-initialize internal parser state cleanly.
  - Guard `snmp_parse_args()` calls with `std::scoped_lock(g_netsnmp_setup_mutex, g_netsnmp_mib_mutex)` to prevent concurrent threads from racing on global Net-SNMP `getopt()` and MIB initialization state.
  - Any RAII guard that calls `netsnmp_ds_set_string()` (such as `InputOptionsResetGuard` clearing `OIDSUFFIX`/`OIDPREFIX` under `g_netsnmp_setup_mutex`) must also hold `g_netsnmp_mib_mutex` (respecting the canonical `g_netsnmp_setup_mutex -> g_netsnmp_mib_mutex` lock order) to prevent double-free heap corruption against concurrent `ScopedInputOptions` / `parse_result` calls.
- **Net-SNMP `<net-snmp/types.h>` Macro Collisions**:
  - Avoid C++ struct field names that collide with unprefixed Net-SNMP C macros (for example `#define non_repeaters errstat`); prefer Net-SNMP `--help`-derived names such as `set_non_repeaters_to_num`.
- **Full-Repo Caller Audit on C++/SWIG Signature Changes**:
  - When changing C++ constructor or SWIG binding signatures (e.g., `SessionBase(SessionOptions)`), grep `integration_tests/` in addition to `cpp_tests/` and `python_tests/` and run `integration_tests/test_file_descriptors.py` live before pushing.
- **Windows MSVC `<windows.h>` `min`/`max` Macro Collision**:
  - Net-SNMP headers on Windows pull in `<windows.h>`, which defines `min`/`max` macros and breaks `std::min(...)` / `std::max(...)` with `error C2589: '(': illegal token on right side of '::'`.
  - Always parenthesize `(std::min)(a, b)` and `(std::max)(a, b)` in C++ sources compiled on Windows.
- **`-Werror` Scope Policy**:
  - Enforce `--werror` locally and in CI for **hand-authored C++ sources and `cpp_tests/`**.
  - **Never** enable `-Werror` by default in `setup.py` / user sdist builds, on SWIG-generated `*_wrap.cxx`, or on patched upstream Net-SNMP C sources (`net-snmp-*-final-patched/`), where newer compilers or third-party headers cause false-positive build breaks.
- **Semantic Merge-Up Verification**:
  - After merging `main` into a long-lived feature branch, compile all `cpp_tests` targets with `--werror` and check newly added tests from `main` for deprecated API calls or hardcoded attribute/property counts (e.g., `SESSION_PROPERTIES`).
- **Windows `pytest` `os.name` Monkeypatching (`NotImplementedError`)**:
  - Never use `monkeypatch.setattr(os, "name", "posix")` in tests that run on Windows: `pathlib.Path()` checks `os.name`, and mutating `os.name` globally causes `pathlib.Path(...)` calls on Windows to fail with `NotImplementedError: cannot instantiate 'PosixPath'`.
  - Instead, patch an `os` module proxy onto the target module under test (e.g., `monkeypatch.setattr(target_module, "os", _OsProxy(os, name="posix"))`) so `pathlib` and the test runner continue to see the real `os.name`.
- **Net-SNMP Patch Parity (`ezsnmp`)**:
  - Whenever `ezsnmp/src/net-snmp-5.10-final-patched/*.cpp` is modified, mirror the edits in `ezsnmp/patches/master_src/*.cpp` and run `./ezsnmp/patches/do_all_that_stuff.sh 5.10` before pushing so `ezsnmp/patches/net-snmp-5.10-patches/*.patch` stays in sync with the patched C++ sources.
- **Integration Test Harness Flavor (`ezsnmp`)**:
  - New `integration_tests/` scripts should import shared session definitions from `globals.py`, accept an optional positional `[LOG_PATH_OR_DIR]` destination (matching `test_file_descriptors.py`), emit a standard `Total execution time: ... seconds` line, wire into `run_integration_tests.sh` and `summarize_logs.py`, and aggregate into the maintained PR summary comments in both `integration_tests.yml` and `integration_tests_docker.yml`.
- **Linux Local Toolchain Hygiene**:
  - Set `git config --global init.defaultBranch main` so bare-repo unit tests (e.g., `test_bump_shared_workflows_sha.py`) clone `main` cleanly.
  - Watch for stale `$HOME/.local/bin/{black,pytest}` shims left behind after system Python minor upgrades (`ModuleNotFoundError`), which shadow `/usr/bin` binaries on `PATH`.
- **Windows 11 + WSL2 (`Ubuntu-24.04`) Execution Pitfalls**:
  - **Non-Interactive `git push` & `gh`**: Native Windows `git push` can hang on an interactive Credential Manager prompt. Run `git push` and `gh` via WSL2 with `GIT_TERMINAL_PROMPT=0` (`wsl -d Ubuntu-24.04 -- bash -lc "cd ... && GIT_TERMINAL_PROMPT=0 git push ..."`).
  - **WSL2 `$HOME/.local/bin/gh` Priority**: Always export `PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"` before invoking `gh` in WSL2. Older `/usr/bin/gh` builds fail with `401 Unauthorized` on auto-refreshing `gho_*` OAuth tokens, whereas `$HOME/.local/bin/gh` (v2.108+) refreshes cleanly from `~/.config/gh/hosts.yml`.
  - **PowerShell 5.1 → `wsl.exe` Quoting**: PowerShell strips unescaped inner double quotes and expands `$(...)` when passing arguments to `wsl.exe -- bash -lc '...'`. For any multi-statement WSL command containing nested quotes, `jq`, or `python3 -c`, write a small `.sh` or `.py` helper in the conversation `scratch/` directory and invoke it via `wsl.exe -d Ubuntu-24.04 -- bash /mnt/c/.../scratch/<script>.sh`.
  - **Microsoft Store Python `%LOCALAPPDATA%` Redirection**: Store Python (`py -3.13`) virtualizes `%LOCALAPPDATA%` into `Packages\...\LocalCache\Local\...`. Create native Windows venvs outside `%LOCALAPPDATA%` (e.g., `$env:USERPROFILE\.<app>-venv` or repo-local `.venv-win`).
  - **Wheel Launch Working Directory**: When launching installed native-extension wheels (`ezsnmp-data-logger-gui`, etc.), set `WorkingDirectory` outside the uncompiled source repo (e.g., `%APPDATA%\EzSnmpDataLogger`) so Python imports the compiled wheel from `site-packages` rather than shadowing it with the source tree.
  - **WSL2 Idle Auto-Suspend with Docker & `/tmp`**: WSL2 suspends shortly after the last WSL process exits, stopping Docker Compose containers and clearing `/tmp`. Persist reusable test fixtures/screenshots under the Windows workspace (e.g. `test_data/`), and keep WSL2 awake during Windows-side browser/HTTP verification by chaining `/mnt/c/Windows/System32/cmd.exe /c ...` (with forward-slash Windows paths so bash does not strip `\`) inside the same `wsl` invocation after `docker compose ... up -d --wait`.
  - **Headless Screenshots Without Chrome (Brave/Edge Stdlib CDP)**: On Windows hosts with Brave (`C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe`) or Edge instead of Chrome, the `browser` subagent fails with `DevToolsActivePort (ENOENT)`. Drive Brave via Python 3 stdlib WebSocket CDP (`brave.exe --headless=new --remote-debugging-port=9229 --window-size=1440,900 --user-data-dir=<temp>`) in an isolated temp profile (zero extra pip/npm installs, never touches personal browser profiles); use native CDP `Input.insertText` + `Input.dispatchMouseEvent` (`mousePressed`/`mouseReleased` at button center) for React/Mantine controlled login forms.
  - **Docker Desktop vs. WSL2 `wslrelay` Port Collisions**: When Docker Desktop starts while an earlier WSL2 session holds `127.0.0.1:<port>` via `wslrelay.exe` (more specific than Docker Desktop's `0.0.0.0:<port>`), Windows browsers on `localhost:<port>` hit the stale listener (`netstat -ano | findstr :<port>` + `Get-Process` reveals both `com.docker.backend` and `wslrelay`). Clear the stale relay (`wsl --shutdown` or restart the proxy) or bind a temporary collision-free proxy port — remembering to mount required read-only media volumes (e.g. `protected_media:ro` for Nginx `X-Accel-Redirect` thumbnails).
  - **GitHub Issue Screenshot Attachments**: `gh` CLI cannot upload binary image attachments to issue comments. Stage numbered walkthrough PNGs (`1_...png` .. `N_...png`) directly in `C:\Users\carlo\Downloads\` (clearing superseded numbered PNGs) while keeping an archival copy under `test_data\`, post the issue update with a `### Screenshots` placeholder, and provide a concise drag-and-drop To-Do linking to the exact comment URL and local PNG paths.
  - **Single-Quoted Heredocs for `gh` Markdown Bodies**: Always use single-quoted `cat <<'EOF'` (never unquoted `cat <<EOF`) when building `gh issue comment` or `gh pr create` bodies containing markdown backticks, otherwise bash executes backticked identifiers as command substitution.
  - **Containerized Django Tests Without `coverage` & DRF `DELETE` Query Params**: When a container's `manage.py test` imports an optional `coverage` package that is absent in production images, run `DJANGO_SETTINGS_MODULE=<settings> python -m django test <dotted.path> --keepdb -v 2` directly. In DRF `APIRequestFactory().delete(url, data)`, `data` populates the request body rather than `query_params`, so pass query parameters inline in the URL (`?filename=...`).
  - **Iterative UI Draft Screenshots**: When iterating through multiple UI drafts (`Draft 1`, `Draft 2`, `Draft 3`), prefix staged screenshots in `Downloads` (`draft1_1_...`, `draft2_1_...`, `draft3_1_...`) and dismiss one-time welcome modals before capturing so each draft's screenshots stay cleanly separated and unobstructed.
- **Docker Static Vendored & Custom-Prefix Net-SNMP Verification (`ezsnmp`)**:
  - Run [verify_docker_netsnmp_build.py](scripts/verify_docker_netsnmp_build.py) to test multi-stage static vendored builds (`ldd` / `readelf -d` zero `libnetsnmp` + zero `RPATH` + live `snmpd`), wheel-cache portability, and non-vendored `EZSNMP_NETSNMP_CONFIG` off `PATH` on Debian trixie:
    ```bash
    python3 plugins/carlkidcrypto-devtools/skills/local-validation-and-dev/scripts/verify_docker_netsnmp_build.py \
      --repo <workspace_root>/wt-ezsnmp-<task> --cases a,b,c
    ```

---

## 6. Consolidated Agent Personas & Repository Skills

- [repo-skills-and-personas.md](references/repo-skills-and-personas.md) — Canonical rules for `the_scribe.md` (`../../agents/the_scribe.md`), `pull-request-guide`, `sphinx-docs`, `python-testing`, and `cpp-testing` shared across all `carlkidcrypto` repositories.
- **Subagent Tool Capabilities**: `The Scribe` is read-only (no shell or file-write tools) — use it for doc audits and drafting, and invoke a write-enabled `self` subagent when a documentation or blog workflow requires `git worktree`, `sphinx-build -W`, `git push`, and `gh pr create`.

---

## Windows 11 + WSL2 `gh` Expiring Tokens & Job Log Inspection

- **Always Use a Login Shell (`bash -l` / `bash -lc`) for `gh` in WSL2**: When `gh` uses an expiring refreshable OAuth token stored in `~/.config/gh/hosts.yml`, non-login `wsl -d Ubuntu-24.04 -- gh ...` can fail with `The token in default is invalid`. Always invoke `gh` and git-push helper scripts via `wsl -d Ubuntu-24.04 -- bash -l <script>`.
- **Clean Token Scope Refresh & Git Credential Helper**: When switching from a non-expiring token to an expiring token or adding scopes (e.g. `-s project`), log out first so `gh` does not leave a stale default entry, then re-register the git credential helper:
  ```bash
  gh auth logout -h github.com -u <user>
  gh auth login -h github.com -s project
  gh auth setup-git
  ```
- **Inspecting Finished Job Logs on In-Progress Runs (`gh` v2.102+)**: `gh run view --job <id> --log` returns empty while sibling matrix jobs are still running. Fetch finished job logs immediately with:
  ```bash
  gh api --allow-escape-sequences repos/<owner>/<repo>/actions/jobs/<job_id>/logs
  ```
  (`--allow-escape-sequences` is required on `gh` v2.102+ because raw Actions logs contain ANSI escape codes.)
