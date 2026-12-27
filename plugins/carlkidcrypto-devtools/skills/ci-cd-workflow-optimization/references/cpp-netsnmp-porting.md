# C++ Net-SNMP Porting & Patch Pipeline Standards

This guide documents the patch generation pipeline, C++17 `getopt()` porting invariants, and local macOS Net-SNMP 5.10 development environment setup used in `ezsnmp` and related native C++/SWIG repositories.

---

## 1. Net-SNMP Patch Pipeline (`patches/master_src/`)

> [!CAUTION]
> **Never hand-edit `net-snmp-*-final-patched/*.cpp` or `*.h` directly.**
> Any direct edits to the patched output directory will be overwritten on the next patch regeneration or fail the CI byte-for-byte parity check.

### Source-of-Truth Workflow

1. **Edit Upstream-Derived Sources**: Make all C++ porting changes inside `patches/master_src/` (and patch scripts if adding new files).
2. **Regenerate Patches**: Run `./ezsnmp/patches/do_all_that_stuff.sh 5.10` (or `./patches/make_patches.sh` + `./patches/apply_patches.sh`) to diff `patches/master_src/` against the upstream Net-SNMP tarball sources, emit unified `.patch` files under `ezsnmp/patches/net-snmp-5.10-patches/`, regenerate `net-snmp-*-final-patched/`, and apply `clang-format`.
3. **Byte-for-Byte Parity Invariant**: Verify that re-running the patch pipeline produces zero diff against the committed `net-snmp-*-final-patched/` files (`git diff --exit-code`).

---

## 2. `getopt()` / `optind` / `optreset` C++17 Porting Pitfalls

Upstream Net-SNMP CLI tools (`snmpget`, `snmpwalk`, `snmpbulkwalk`, `snmptrap`, `snmpdf`, `snmpstatus`, `snmptable`, `snmptranslate`, `snmpusm`, etc.) rely on global `getopt()` state and `setjmp`/`longjmp`-style exits that behave unsafely when called repeatedly inside a C++ library:

### 1. Reset `getopt()` Global State Before Every Loop
Because `ezsnmp` invokes argument-parsing routines multiple times within a single process, `getopt()`'s global cursor must be reset before **every** `getopt()` / `snmp_parse_args()` loop:

```cpp
// Cross-platform getopt() state reset before every parsing call:
#if defined(__APPLE__) || defined(__FreeBSD__) || defined(__NetBSD__) || defined(__OpenBSD__)
optind = 1;
optreset = 1;
#elif defined(_WIN32)
// Windows Net-SNMP getopt shim: reset optind to 1 before re-parsing argv.
optind = 1;
#else
// GNU/Linux glibc: optind = 0 forces full internal state re-initialization
// (needed when switching argv arrays or re-parsing with optstring changes).
optind = 0;
#endif
```

- **BSD / macOS**: Requires both `optind = 1;` and `optreset = 1;`. Resetting only `optind = 1` leaves internal `place` pointer state stale across calls.
- **Windows (`_WIN32`)**: Reset `optind = 1;` in Net-SNMP CLI wrappers (e.g., `snmptranslate.cpp`) and keep `patches/master_src/*.patch` synchronized.
- **GNU / Linux (glibc)**: Does not define `optreset`; setting `optind = 0;` forces glibc's `getopt()` to re-initialize internal state.

### 2. Never Throw C++ Exceptions Inside `getopt()` / `snmp_parse_args()` Callbacks
- `snmp_parse_args()` invokes an `optProc` callback from C linkage (`libnetsnmp`).
- **Never throw a C++ exception directly from inside `optProc` or any `getopt()` callback**—unwinding C++ exceptions across C frames (`libnetsnmp`) causes undefined behavior or `std::terminate()` on macOS/Linux ABI boundaries.
- Instead, **record the error state** (e.g., store the error message/code in a thread-local or context struct) and return an error code from the callback; **throw the C++ exception only after `snmp_parse_args()` returns** to C++.

---

## 3. Generic macOS Net-SNMP 5.10 Development Environment

When building or running native C++ / Python tests locally on macOS against Net-SNMP 5.10:

```bash
# 1. Source the local Net-SNMP 5.10 toolchain environment (CFLAGS, LDFLAGS, PKG_CONFIG_PATH, PATH)
source "$HOME/.local/net-snmp-5.10/env.sh"

# 2. Use the repository's virtual environment Python (from inside your isolated worktree)
<repo>/.venv/bin/python -m pytest python_tests/
```

- Keep all Net-SNMP prefixes referenced via `$HOME/.local/net-snmp-5.10/` (never hardcode user-specific home paths).
- Run builds and test suites inside your dedicated git worktree (`<workspace_root>/wt-<repo>-<task-name>`), never in the primary checkout root.
- **Homebrew-Only on `macos-latest`**: MacPorts (`port install`, `/opt/local`) is removed across CI, `cibuildwheel`, and `prepare_macos_netsnmp.sh`; rely exclusively on Homebrew (`brew`) and `$HOME/.local/net-snmp-5.10/`.

---

## 4. Docker `snmpd` & Valgrind Python 3.12+ Pitfalls

- **Debian 13 `libnl-route-3-dev` Requirement for `snmpd`**: Debian splits `libnl-route-3-dev` from `libnl-3-dev`. Without `libnl-route-3-dev` installed during Net-SNMP source builds, `./configure` detects `netlink/netlink.h` without `rtnl_link_alloc_cache` and silently drops `mibII`, `if-mib`, `ip-mib`, `tcp-mib`, and `udp-mib` from `snmpd` (causing `IF-MIB::ifAdminStatus.1` and interface queries to return `No Such Object`). Always include `libnl-route-3-dev` in Debian Net-SNMP Docker images.
- **macOS Homebrew `snmpd 5.9.5.2` `HOST-RESOURCES-MIB` Full-Walk Hang**: On `macos-latest` (`macos-26-arm64`), walking `.` (`test_session_walk_all`) traverses ~6,625 `HOST-RESOURCES-MIB` OIDs (`hrSWRunTable`/`KERN_PROCARGS2`, `hrSWInstalledTable`, `hrStorageTable`/`getfsstat`) and intermittently freezes `snmpd` while leaving the process alive, causing every subsequent SNMP test to time out until the 15-minute job cap. Pass `-I -hrSWRunTable,hrSWRunPerfTable,hrSWInstalledTable,hrh_storage,hrh_filesys,hr_storage,hr_filesys,hr_device,hr_disk,hr_network,hr_other,hr_partition,hr_print,hr_proc,hr_system,hr_swinst,hr_swrun` (note Net-SNMP's **single** leading `-` applies to the entire comma-separated exclusion list) when starting `snmpd` on macOS in CI.
- **Valgrind PEP 489 Multi-Phase Init (`SWIG_mod_exec`)**: On Python 3.12+, SWIG extension module initialization runs inside `SWIG_mod_exec(_object*)` (`PyModule_ExecDef`) rather than `PyInit_*`. Native Valgrind leak checkers must exclude both `PyInit_` and `SWIG_mod_exec` one-time module-load allocations to avoid false positives on Python 3.12+.

---

## 5. Static PIC Vendored Net-SNMP & Custom `EZSNMP_NETSNMP_CONFIG` Prefixes

- **Static PIC Vendored Auto-Builds (`EZSNMP_NETSNMP_STATIC=1`)**:
  - Automatic vendored Net-SNMP 5.10 builds on distros shipping 5.9 (e.g., Debian trixie) must compile with `--disable-shared --enable-static --with-pic` and `CFLAGS="${CFLAGS:--O2} -fPIC"`, omit `-Wl,-rpath` from `netsnmp.pc`, skip `ldconfig`, and link `libnetsnmp.a` via `Extension(..., extra_objects=...)` (placing `libnetsnmp.a` before transitive `-lcrypto -lm` for GNU `ld`). This eliminates build-tree `RPATH`/`RUNPATH` entries so compiled wheels and venvs survive multi-stage Docker builds and wheel caches.
  - Keep `EZSNMP_NETSNMP_STATIC=0` as the shared default for `cibuildwheel` / `auditwheel` / `delocate` workflows, and ensure the shared-mode skip check in `prepare_{linux,macos}_netsnmp.sh` verifies `libnetsnmp.so` / `libnetsnmp.dylib` exists so a cached static-only install is never reused in shared mode.
- **Non-Vendored `EZSNMP_NETSNMP_CONFIG` Prefix Resolution**:
  - When `EZSNMP_NETSNMP_CONFIG` points at a custom prefix (e.g., `/opt/net-snmp/bin/net-snmp-config`) that is not on `PATH`, add `<prefix>/include` to `incdirs` while explicitly guarding against `/usr/include` (passing `-I/usr/include` breaks GCC/Clang `#include_next <stdlib.h>`).
  - When a prefix contains both `lib/` and `lib64/`, prefer the directory that actually contains `libnetsnmp.a`, `libnetsnmp.so`, or `libnetsnmp.dylib` before falling back to directory existence.

---

## 6. macOS Apple Clang `b_coverage=true` Parallel Meson `.gcda` Corruption

- On macOS (`darwin`), running multiple parallel Meson GTest binaries that link shared coverage-instrumented object libraries (`b_coverage=true`) causes concurrent `.gcda` writes, triggering `corrupt arc tag (0x00000000)` and `SIGSEGV` during process exit even after every assertion passes.
- Fix in `cpp_tests/meson.build`: disable parallel test execution specifically when macOS coverage is enabled:
  ```meson
  is_parallel: not (host_machine.system() == 'darwin' and get_option('b_coverage'))
  ```

---

## 7. Net-SNMP Process-Global State & `optProc` Safety Checklist

- **No Process-Wide `dup2()` or Undrained Pipes**: Never redirect process-wide `stderr` with `dup2()` or drain a pipe only after `snmp_parse_args()` returns (deadlocks under `g_netsnmp_setup_mutex` when diagnostics exceed pipe capacity). Use CLI pre-validation plus a scoped `NETSNMP_LOGHANDLER_CALLBACK`.
- **Arm Cleanup Guards Before Parsing**: Arm `SnmpSessionCleanupGuard` *before* calling `snmp_parse_args()`, record `optProc` callback errors in a `thread_local` or context struct, and throw only after `snmp_parse_args()` returns so v3 credentials are always wiped.
- **Scope All Process-Global Net-SNMP Flags with RAII Guards**: Save, reset, and restore `NETSNMP_DS_APP_DONT_FIX_PDUS`, `QUICK_PRINT`, `dump_packet`, `-I` input options, `-P` MIB parser options, and `NETSNMP_DS_LIB_MIBDIRS` under the appropriate setup/MIB mutex. Enable `NETSNMP_DS_LIB_SAVE_MIB_DESCRS` *before* `init_snmp()` so `-Td` descriptions are retained even when another session initializes Net-SNMP first.

---

## 8. Strict CI Parity (`-Werror`, Post-Patch `clang-format`, `gcov`, & Linker Shims)

- **Post-Patch `clang-format-20` Invariant**: Because `make_patches.sh` invokes `diff -aurw` (ignoring whitespace), `apply_patches.sh` preserves upstream 4-space indentation on unchanged lines. Always run `clang-format-20 -i --style=file:.clang-format` on `ezsnmp/src/net-snmp-5.10-final-patched/<app>.cpp` after patch generation so the auto-clang-format bot never opens follow-up PRs.
- **Local `-Wall -Wextra -Wpedantic -Werror` Gate**: Always configure local Meson validation builds with `-Dwarning_level=3 -Dwerror=true` to match Docker C++ CI and catch `-Werror=unused-parameter` and `-Werror=format-truncation=` before pushing.
- **Static + Shared Net-SNMP Linker Shims**: For C++ linker-interposition shim tests (`test_*_shim.cpp` overriding `snmp_sess_synch_response` or `snmp_parse_oid`), pass `link_args: host_machine.system() == 'linux' ? ['-Wl,--allow-multiple-definition'] : []` in `cpp_tests/meson.build` so linking succeeds against both static vendored `libnetsnmp.a` and shared Docker `libnetsnmp.so`.
- **Meson `gcov` Working Directory**: Run `gcov -r` from inside `cpp_tests/<build-dir>` on `libezsnmp_shared_objs.a.p/.._ezsnmp_src_net-snmp-5.10-final-patched_<app>.cpp.gcno` so relative `../../ezsnmp/src/...` paths resolve cleanly.
- **Windows MSVC `<windows.h>` `min`/`max` Macro Collisions**: Always parenthesize `(std::min)(a, b)` and `(std::max)(a, b)` in C++ Net-SNMP wrappers (`windows.h` defines `min`/`max` macros that trigger MSVC `error C2589: '(': illegal token on right side of '::'`).
- **macOS Explicit `<unistd.h>` for `optarg`/`optind`**: Always guard `#ifdef HAVE_UNISTD_H` / `#include <unistd.h>` in Net-SNMP app ports that use `optarg`/`optind` inside `*_optProc` (Linux glibc pulls it transitively via `net-snmp-includes.h`, while macOS BSD does not).
