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
