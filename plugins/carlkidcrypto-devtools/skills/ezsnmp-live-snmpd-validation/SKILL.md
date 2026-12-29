---
name: ezsnmp-live-snmpd-validation
description: >-
  Validate ezsnmp C++, SWIG, and Python changes against a live Net-SNMP daemon
  (WSL2/Linux snmpd on localhost:11161 and Windows CI snmpd.exe). Enforces 1:1
  CLI-vs-Python parity with snmpget/snmpwalk/snmpbulkget/snmpbulkwalk, multi-threaded
  -I/-O isolation stress testing (catching netsnmp_ds_set_string races), live FD leak
  checks, and Net-SNMP --help option naming & Sphinx mapping table conventions.
---

# EzSnmp Live Net-SNMP Daemon Validation

Use this skill whenever validating `ezsnmp` C++, SWIG, or Python changes (new CLI options, `SessionOptions`/`SessionBase`/`Session` refactors, Net-SNMP 5.10 patches, or thread-safety fixes) against a live `snmpd` instance.

The goal of `ezsnmp` is to map Net-SNMP CLI app behavior (`snmpget`, `snmpgetnext`, `snmpwalk`, `snmpbulkget`, `snmpbulkwalk`, `snmpset`, etc.) faithfully into Python — always validate live behavior 1:1 against the real Net-SNMP CLI binaries rather than relying only on mocked or unit-only tests.

---

## 1. Live `snmpd` Preflight (Linux / WSL2)

Confirm the local Net-SNMP daemon is running on `127.0.0.1:11161` and responds to real CLI queries:

```bash
ss -ulnp | grep 11161
snmpget -v 2c -c public -r 1 -t 2 localhost:11161 SNMPv2-MIB::sysDescr.0
```

---

## 2. Live CLI-vs-Python Parity & Concurrency Validation

Inside an isolated sibling worktree (`wt-ezsnmp-<task>`), build the SWIG extension in-place and run the bundled [verify_live_snmpd_parity.py](scripts/verify_live_snmpd_parity.py) script:

```bash
python3 setup.py build_ext --inplace
PYTHONPATH=. python3 plugins/carlkidcrypto-devtools/skills/ezsnmp-live-snmpd-validation/scripts/verify_live_snmpd_parity.py \
  --host localhost --port 11161 --mode all --threads 8 --iterations 120
```

Supported `--mode` values:
- `base`: Validates keyword `Session(...)`, legacy positional `Session(...)` (`DeprecationWarning`), direct `SessionBase(SessionOptions)`, SNMPv1/v2c/v3 (`authPriv`), and core `-O` flags (`-On`, `-Of`, `-Ot`) against live `snmpget`.
- `netsnmp`: Adds `ezsnmp.netsnmp` CLI parity checks (`-O`, `-I`, `-C`) plus a multi-threaded `-I` (`-Is .0` vs default) stress test to catch `netsnmp_ds_set_string()` double-free races.
- `all`: Runs `base` + `netsnmp` + 1:1 live CLI parity for all 24 extended `-O`/`-I`/`-C` `Session(...)` options, operation-scoped `-C` flags on a single `Session`, and multi-threaded `-O` + `-I` `Session` isolation.

---

## 3. Live FD Leak & Full Pytest Suite

After CLI parity passes, run the live FD leak harness and full Python test suite before cleaning up temporary build artifacts:

```bash
PYTHONPATH=. python3 integration_tests/test_file_descriptors.py
pytest -q python_tests/
```

---

## 4. Net-SNMP `--help` Naming & Documentation Rules

- **Derive names from `--help`**: New `Session` / `SessionOptions` / `SessionFormattingOptions` / `SessionInputOptions` identifiers must closely match the descriptions in `snmpget --help`, `snmpwalk --help`, `snmpbulkget --help`, and `snmpbulkwalk --help` (mirroring existing conventions like `print_oids_numerically`, `print_hex_strings`, `set_max_repeaters_to_num`).
- **Use `dont_` consistently**: Match the existing codebase convention (`dont_fix_pdus`, `dont_print_units`, `dont_check_values_for_range`); never mix `do_not_` and `dont_`.
- **Never rename shipped options**: Only rename option names that have **not** shipped in a release yet.
- **Keep the Sphinx CLI mapping table in sync**: Document all `-O`, `-I`, and `-C` CLI flags alongside their `--help` descriptions and `Session` / `SessionOptions` parameter names in `sphinx_docs_build/source/session_python.rst`, and verify `sphinx-build -W` produces zero warnings.

---

## 5. Windows `snmpd.exe` Validation

- If MSVC (`cl.exe`), `swig.exe`, and a local `snmpd.exe` are not installed on the Windows host, verify Windows live `snmpd.exe` parity via the `build-and-integration-test (windows-latest, 3.14)` GitHub Actions job (`integration_tests.yml`).
- Never bypass Windows 11 Smart App Control when testing Windows binaries locally.

---

## 6. Backwards Compatibility, `-P` Reloads & Property Regression Checklist

- **Python-Only Shipped-API Backwards Compatibility**: Preserve backwards compatibility **only in the Python layer** (`ezsnmp/session.py`) and **only for APIs/options that have already shipped in a stable release** (e.g., legacy 24 positional parameters with `DeprecationWarning` and `Session(**kwargs)`). Do **not** carry legacy backwards-compat shims in C++ (`SessionBase(SessionOptions const&)` + `SessionBase::from_options()`) or for unshipped Python options.
- **Update `SESSION_PROPERTIES` on Every New Property**: Whenever adding a new `SessionBase` / `Session` property, update `SESSION_PROPERTIES` in `python_tests/test_perf_regressions.py` (`test_1581_native_sessionbase_descriptors_and_special_methods` asserts `len(s.to_dict()) == len(SESSION_PROPERTIES)` and native C `tp_getset` descriptors) in the same commit.
- **`-P` MIB Parser Reloads (`shutdown_mib()` + `netsnmp_init_mib()`)**: Serialize reloads under `g_netsnmp_lifecycle_mutex` → `g_netsnmp_mib_mutex`, reload only when `SessionMibParserOptions` differs from `g_active_mib_parser_options`, clear `NETSNMP_DS_LIB_MIB_*` flags in `clear_net_snmp_library_data()`, and verify 0 definite leaks under `valgrind --leak-check=full --errors-for-leak-kinds=definite --error-exitcode=1`.
- **Fast Stacked-Worktree Builds**: When validating stacked `ezsnmp` PRs locally, symlink `third_party/net-snmp-install` from a sibling worktree to skip rebuilding Net-SNMP 5.10 from source (~2 min saved per worktree), and remove the symlink before committing.

---

## 7. One-Shot Net-SNMP App Port Validation & Reusable Fleet Scripts

- **Single-Command App Validation**: When porting or updating a Net-SNMP app (`encode_keychange`, `snmpvacm`, `snmpping`, `snmpps`, `snmpdelta`, etc.), run [validate_ezsnmp_app.py](scripts/validate_ezsnmp_app.py) instead of writing one-off validation bash scripts:
  ```bash
  python3 plugins/carlkidcrypto-devtools/skills/ezsnmp-live-snmpd-validation/scripts/validate_ezsnmp_app.py \
    --worktree /home/carlkidcrypto/Github/wt-ezsnmp-tier2-<app> \
    --app <app> \
    --prebuilt-netsnmp /path/to/third_party/net-snmp-install \
    --show-uncovered
  ```
  This formats C++/Python, regenerates and `clang-format-20`s the 5.10 patch, builds & runs `test_<app>` (+ `test_<app>_shim`) under `-Dwarning_level=3 -Dwerror=true -Db_coverage=true`, prints `gcov` coverage, runs Valgrind, runs live `pytest`, validates `software_requirements.rst`, and cleans temporary artifacts.
- **Reuse Existing Fleet Scripts**: Use `ci-cd-workflow-optimization/scripts/check_open_prs.py` and `repo-fleet-ops/scripts/sync_pr_stack.py` for PR/CI audits and stacked branch merge-ups rather than writing ad-hoc `gh pr checks` / `git merge` scratch scripts.
- **macOS Non-Root `snmpd` & Shim Coverage (`95%+` `codecov/patch`)**:
  - On `macos-latest` CI, non-root Homebrew `snmpd` omits kernel-restricted MIBs (`TCP-MIB::tcp.*`, `tcpConnTable`, `udpTable`). Assert header presence (`>= 1`) rather than populated rows (`>= 2`) in cross-platform live tests, and add a `test_<app>_shim.cpp` target (using Net-SNMP 5.10 `struct session_list *` signatures, a shimmed `snmp_sess_error`, and `link_args: host_machine.system() == 'linux' ? ['-Wl,--allow-multiple-definition'] : []`) to cover all table states and error paths.
  - Avoid per-call temporary `std::initializer_list` vectors (use `static const` vectors) and redundant `switch (arg)` blocks after `ezsnmp_parse_args()` (which already throws `ParseErrorBase`) to eliminate unreachable `gcov` lines.
  - When porting directory-layout Net-SNMP apps (`apps/<tool>/main.c`), `make_patches.sh` / `apply_patches.sh` support both `apps/<tool>.c` and `apps/<tool>/main.c`.
  - Sync `sphinx_docs_build/source/<tool>_interface.rst`, `swig_interface_files.rst`, `netsnmp_python.rst`, and `software_requirements.rst` in the same PR.
