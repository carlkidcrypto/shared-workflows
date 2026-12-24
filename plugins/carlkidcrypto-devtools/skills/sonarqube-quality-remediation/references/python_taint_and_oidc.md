# SonarQube Cloud: Secretless OIDC CI & Python Taint Remediation (`S8705` / `S8707`)

Verified patterns from `carlkidcrypto/shared-workflows` PRs `#133`–`#135` that achieved **Quality Gate OK (A / A / A, 0 vulnerabilities, 0 code smells)**.

---

## 1. Secretless OIDC CI (`reusable_sonarqube.yml`)

- Disable **Automatic Analysis** in SonarQube Cloud (*Administration → Analysis Method*) before enabling CI-based analysis.
- Call `carlkidcrypto/shared-workflows/.github/workflows/reusable_sonarqube.yml@<40-char-sha>` with `permissions: { contents: read, id-token: write }` — it authenticates via `SonarSource/sonarqube-auth-action` (OIDC, no long-lived `SONAR_TOKEN` secret) and scans via `SonarSource/sonarqube-scan-action`.
- **Coverage Directory Completeness (`new_coverage >= 80%`)**: Ensure `pre-scan-command` passes `--cov=<dir>` for **every** directory containing production Python scripts (e.g., `--cov=plugins/carlkidcrypto-devtools --cov=scripts --cov=actions`). Omitting a directory (such as `actions/`) causes SonarCloud to report `0%` coverage on modified files in that directory and fail the `new_coverage` gate.
- Use `pytest --import-mode=importlib` when running test suites across multiple packages/skills that may share test basenames.

---

## 2. `pythonsecurity:S8705` (Subprocess Argument Injection)

- **Why negative blocklists fail**: SonarCloud's Python taint analyzer reports `(This condition only validates inputs if evaluated to true)` on negative checks like `if _CONTROL_CHARS_RE.search(arg): raise` or `if flag in _UNSAFE_FLAGS: raise`.
- **Positive allowlist pattern (clears `S8705`)**:
  ```python
  SAFE_ARG_RE = re.compile(r"^[\x20-\x7e\t\n\r]*$")

  def validate_cmd_arg(arg: str, allowed_flags: AbstractSet[str]) -> str:
      if not isinstance(arg, str) or not SAFE_ARG_RE.fullmatch(arg):
          raise ValueError(f"Unsafe subprocess argument: {arg!r}")
      if arg.startswith("-") and arg != "--":
          if arg.split("=", 1)[0] not in allowed_flags:
              raise ValueError(f"Disallowed subprocess flag: {arg!r}")
      return arg
  ```
- **Avoid `new_duplicated_lines_density > 3%`**: Extract shared `validate_cmd_arg` / `validate_executable` helpers into a small shared module (e.g., `_cmd_security.py`) instead of repeating the same 10+ line validator block across sibling scripts.
- **Passing URLs to `curl`**: Pass `-K -` to `curl` and send `input=f'url = "{escaped_url}"\n'` over stdin (escaping `\` and `"`) so no tainted URL string is ever passed as a CLI argument.

---

## 3. `pythonsecurity:S8707` (CLI Path Traversal)

- **Do not validate allowed roots in a `for` loop**: SonarCloud's taint analyzer does **not** unroll `for base_dir in allowed_dirs:` loops and will keep flagging `S8707`.
- **Unrolled dual-root guard (workspace `cwd` + `tempfile.gettempdir()`)**:
  ```python
  def _resolve_within_base(path: Path, base_dir: Path) -> Path:
      resolved = os.path.realpath(path)
      base = os.path.realpath(base_dir)
      tmp_base = os.path.realpath(tempfile.gettempdir())
      if (
          resolved != base
          and not resolved.startswith(base + os.sep)
          and resolved != tmp_base
          and not resolved.startswith(tmp_base + os.sep)
      ):
          raise ValueError(f"Path {path} escapes allowed directories")
      return Path(resolved)
  ```
  This satisfies SonarCloud's `S8707` taint sanitizer while allowing both relative workspace paths and `pytest` `tmp_path` fixtures without breaking CLI tests.
