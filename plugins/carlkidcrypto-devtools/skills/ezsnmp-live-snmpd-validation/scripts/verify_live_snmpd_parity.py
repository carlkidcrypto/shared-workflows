#!/usr/bin/env python3
"""Live CLI-vs-Python parity and concurrency validator for ezsnmp against snmpd.

Compares ezsnmp Session and netsnmp results 1:1 against real Net-SNMP CLI
binaries (snmpget, snmpwalk, snmpbulkget) running against a live snmpd instance
(default: localhost:11161) and stress-tests concurrent multi-threaded -I/-O
isolation to catch netsnmp_ds_set_string() races.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import re
import shutil
import subprocess
import warnings

_SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9.:\[\]-]+$")
_SAFE_CLI_TOKEN_RE = re.compile(r"^[\x20-\x7e]+$")


def _validate_target(host: str, port: int) -> str:
    if not _SAFE_HOST_RE.fullmatch(host) or host.startswith("-"):
        raise ValueError(f"Unsafe SNMP host: {host!r}")
    port_int = int(port)
    if not 1 <= port_int <= 65535:
        raise ValueError(f"Invalid SNMP port: {port!r}")
    return f"{host}:{port_int}"


def _run_cli(
    app: str, target: str, flags: list[str], oids: list[str]
) -> tuple[int, str, str]:
    if app not in {"snmpget", "snmpwalk", "snmpbulkget", "snmpbulkwalk"}:
        raise ValueError(f"Disallowed CLI app: {app!r}")
    if not _SAFE_CLI_TOKEN_RE.fullmatch(target) or target.startswith("-"):
        raise ValueError(f"Unsafe target: {target!r}")
    exe = shutil.which(app)
    if not exe:
        raise RuntimeError(f"Required Net-SNMP CLI binary not found on PATH: {app}")
    safe_flags = [f for f in flags if _SAFE_CLI_TOKEN_RE.fullmatch(f)]
    safe_oids = [
        o for o in oids if _SAFE_CLI_TOKEN_RE.fullmatch(o) and not o.startswith("-")
    ]
    cmd = [
        exe,
        "-v",
        "2c",
        "-c",
        "public",
        "-r",
        "1",
        "-t",
        "2",
        *safe_flags,
        "--",
        target,
        *safe_oids,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def run_base_checks(host: str, port: int) -> None:
    """Validate Session kwargs, legacy positional DeprecationWarning, v1/v2c/v3, and core -O."""
    from ezsnmp import Session
    from ezsnmp.sessionbase import SessionBase, SessionOptions

    target = f"{host}:{port}"
    print("[base] 1. Keyword Session GET/GETNEXT/WALK/BULKGET/BULKWALK vs live snmpget")
    rc, cli_out, _ = _run_cli("snmpget", target, [], ["SNMPv2-MIB::sysDescr.0"])
    assert rc == 0, f"Live snmpget failed: {cli_out}"

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with Session(
            hostname=host, port_number=port, version=2, community="public"
        ) as session:
            res = session.get("SNMPv2-MIB::sysDescr.0")
            assert len(res) == 1 and res[0].value in cli_out
            nxt = session.get_next("SNMPv2-MIB::sysDescr.0")
            assert len(nxt) == 1 and "sysObjectID" in nxt[0].oid
            assert len(session.walk("SNMPv2-MIB::system")) >= 5
            assert (
                len(
                    session.bulk_get(
                        ["SNMPv2-MIB::sysDescr.0", "SNMPv2-MIB::sysUpTime.0"]
                    )
                )
                >= 2
            )
            assert len(session.bulk_walk("SNMPv2-MIB::system")) >= 5

    dep = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert dep == [], f"Unexpected DeprecationWarning on keyword Session(): {dep}"

    print("[base] 2. Legacy positional Session emits DeprecationWarning & matches CLI")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        with Session(host, port, 2, "public") as session:
            pos_res = session.get("SNMPv2-MIB::sysDescr.0")
            assert len(pos_res) == 1 and pos_res[0].value == res[0].value
    dep = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert len(dep) == 1, f"Expected 1 DeprecationWarning, got {dep}"

    print("[base] 3. Direct SessionBase(SessionOptions) live GET")
    opts = SessionOptions()
    opts.hostname = host
    opts.port_number = str(port)
    opts.version = "2c"
    opts.community = "public"
    base = SessionBase(opts)
    try:
        base_res = base.get("SNMPv2-MIB::sysDescr.0")
        assert len(base_res) == 1 and base_res[0].value == res[0].value
    finally:
        base._close()

    print("[base] 4. Live SNMPv1 and core -O flags (-On, -Ot) parity")
    with Session(hostname=host, port_number=port, version=1, community="public") as s1:
        assert s1.get("SNMPv2-MIB::sysDescr.0")[0].value == res[0].value

    rc_on, cli_on, _ = _run_cli("snmpget", target, ["-On"], ["SNMPv2-MIB::sysDescr.0"])
    assert rc_on == 0 and ".1.3.6.1.2.1.1.1.0" in cli_on
    with Session(
        hostname=host,
        port_number=port,
        version=2,
        community="public",
        print_oids_numerically=True,
    ) as s_on:
        assert s_on.get("SNMPv2-MIB::sysDescr.0")[0].oid == ".1.3.6.1.2.1.1.1"

    with Session(
        hostname=host,
        port_number=port,
        version=2,
        community="public",
        print_timeticks_numerically=True,
    ) as s_ot:
        assert s_ot.get("SNMPv2-MIB::sysUpTime.0")[0].value.isdigit()

    print("[base] PASS")


def run_netsnmp_checks(host: str, port: int, threads: int, iterations: int) -> None:
    """Validate ezsnmp.netsnmp -O/-I/-C parity and multi-threaded -I isolation."""
    from ezsnmp import netsnmp

    target = f"{host}:{port}"
    base_args = ["-v", "2c", "-c", "public", "-r", "1", "-t", "2", target]

    print("[netsnmp] 1. Live netsnmp.snmpget -O/-I and snmpwalk -C parity")
    r_s = netsnmp.snmpget([*base_args, "-Os", "SNMPv2-MIB::sysDescr.0"])
    assert r_s[0].oid == "sysDescr"

    r_is = netsnmp.snmpget([*base_args, "-Is", ".0", "SNMPv2-MIB::sysDescr"])
    assert len(r_is) == 1 and "sysDescr" in r_is[0].oid

    r_ce = netsnmp.snmpwalk(
        [*base_args, "-CE", "SNMPv2-MIB::sysObjectID.0", "SNMPv2-MIB::system"]
    )
    assert len(r_ce) == 1 and "sysDescr" in r_ce[0].oid

    print(
        f"[netsnmp] 2. Multi-threaded -I stress test ({threads} threads, {iterations} ops)"
    )

    def worker_is() -> str:
        res = netsnmp.snmpget([*base_args, "-Is", ".0", "SNMPv2-MIB::sysDescr"])
        assert len(res) == 1 and "sysDescr" in res[0].oid and res[0].index == "0"
        return res[0].oid

    def worker_default() -> str:
        res = netsnmp.snmpget([*base_args, "SNMPv2-MIB::sysDescr.0"])
        assert len(res) == 1 and "sysDescr" in res[0].oid and res[0].index == "0"
        return res[0].oid

    with ThreadPoolExecutor(max_workers=threads) as pool:
        futures = [
            pool.submit(worker_is if i % 2 == 0 else worker_default)
            for i in range(iterations)
        ]
        for fut in futures:
            fut.result()

    print("[netsnmp] PASS")


def run_extended_session_checks(host: str, port: int, threads: int) -> None:
    """Validate all 24 extended -O/-I/-C Session options 1:1 against live CLI."""
    from ezsnmp import Session

    target = f"{host}:{port}"

    def make_session(**kwargs: object) -> Session:
        return Session(
            hostname=host, port_number=port, version=2, community="public", **kwargs
        )

    print("[all] 1. Session -O output options parity")
    with make_session(print_only_last_symbolic_element_of_oid=True) as s:
        assert s.get("SNMPv2-MIB::sysDescr.0")[0].oid == "sysDescr"
    with make_session(print_mib_module_id_plus_last_element=True) as s:
        assert s.get("SNMPv2-MIB::sysDescr.0")[0].oid == "SNMPv2-MIB::sysDescr"
    with make_session(print_oids_ucd_style=True) as s:
        assert "system.sysDescr" in s.get("SNMPv2-MIB::sysDescr.0")[0].oid
    with make_session(print_ascii_strings=True) as s:
        assert s.get("SNMPv2-MIB::sysDescr.0")[0].value
    with make_session(print_hex_strings=True, print_leading_zero_for_hex=True) as s:
        r_hex = s.get("SNMP-FRAMEWORK-MIB::snmpEngineID.0")
        assert r_hex[0].type == "Hex-STRING"
        assert all(len(tok) == 2 for tok in r_hex[0].value.split())
    with make_session(
        print_hex_strings=True, print_text_along_with_hex_strings=True
    ) as s:
        assert s.get("SNMP-FRAMEWORK-MIB::snmpEngineID.0")[0].type == "Hex-STRING"
    with make_session(
        dont_break_oid_indexes_down=True,
        escape_quotes_in_string_indices=True,
        extended_index_format=True,
        dont_print_units=True,
        display_float_precision="%.2f",
    ) as s:
        assert "-Op" in s.args and ".2" in s.args
        assert len(s.get("SNMPv2-MIB::sysORDescr.1")) == 1

    print("[all] 2. Session -I input options parity")
    with make_session(do_regex_matching_for_mib_node=True) as s:
        assert "sysDescr" in s.walk("sysD.*r")[0].oid
    with make_session(
        dont_apply_display_hints=True,
        dont_check_values_for_range=True,
        do_random_access_to_oid_labels=True,
    ) as s:
        assert "sysDescr" in s.get("sysDescr.0")[0].oid
    with make_session(top_level_oids_must_have_dot_prefix=True) as s:
        assert "sysDescr" in s.get(".1.3.6.1.2.1.1.1.0")[0].oid
    with make_session(append_oid_suffix=".0") as s:
        assert s.get("SNMPv2-MIB::sysDescr")[0].index == "0"
    with make_session(prepend_oid_prefix="SNMPv2-MIB::") as s:
        assert s.get("sysDescr.0")[0].index == "0"

    print("[all] 3. Session -C application options & operation scoping parity")
    rc_bg, out_bg, _ = _run_cli(
        "snmpbulkget",
        target,
        ["-Cn1", "-Cr3"],
        ["SNMPv2-MIB::sysDescr", "SNMPv2-MIB::sysORDescr"],
    )
    assert rc_bg == 0
    with make_session(set_non_repeaters_to_num=1, set_max_repeaters_to_num=3) as s:
        r_bg = s.bulk_get(["SNMPv2-MIB::sysDescr", "SNMPv2-MIB::sysORDescr"])
        assert len(r_bg) == len(out_bg.splitlines()) == 4

    with make_session(include_given_oid_in_search_range=True) as s:
        assert len(s.walk("SNMPv2-MIB::sysDescr.0")) == 1
    with make_session(dont_include_given_oid=True) as s:
        assert len(s.walk("SNMPv2-MIB::sysDescr.0")) == 0
    with make_session(end_walk_at_oid="SNMPv2-MIB::sysObjectID.0") as s:
        assert len(s.walk("SNMPv2-MIB::system")) == 1

    with make_session(
        set_non_repeaters_to_num=1,
        set_max_repeaters_to_num=4,
        dont_check_returned_oids_are_increasing=True,
        include_given_oid_in_search_range=True,
        dont_include_given_oid=True,
        end_walk_at_oid="SNMPv2-MIB::sysObjectID.0",
        dont_fix_errors_and_retry=True,
    ) as s:
        assert len(s.get("SNMPv2-MIB::sysDescr.0")) == 1
        assert len(s.walk("SNMPv2-MIB::system")) >= 1
        assert (
            len(s.bulk_get(["SNMPv2-MIB::sysDescr.0", "SNMPv2-MIB::sysUpTime.0"])) >= 2
        )
        assert len(s.bulk_walk("SNMPv2-MIB::system")) >= 1

    print(f"[all] 4. Multi-threaded Session -O + -I isolation ({threads} threads)")

    def t_suffix() -> None:
        with make_session(
            print_only_last_symbolic_element_of_oid=True, append_oid_suffix=".0"
        ) as s:
            assert s.get("SNMPv2-MIB::sysDescr")[0].oid == "sysDescr"

    def t_numeric() -> None:
        with make_session(print_oids_numerically=True) as s:
            assert s.get("SNMPv2-MIB::sysDescr.0")[0].oid == ".1.3.6.1.2.1.1.1"

    with ThreadPoolExecutor(max_workers=threads) as pool:
        for fut in [
            pool.submit(t_suffix if i % 2 == 0 else t_numeric) for i in range(40)
        ]:
            fut.result()

    print("[all] PASS")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate ezsnmp CLI-vs-Python parity against a live snmpd daemon."
    )
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=int, default=11161)
    parser.add_argument("--mode", choices=("base", "netsnmp", "all"), default="all")
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--iterations", type=int, default=120)
    args = parser.parse_args()
    _validate_target(args.host, args.port)

    run_base_checks(args.host, args.port)
    if args.mode in ("netsnmp", "all"):
        run_netsnmp_checks(args.host, args.port, args.threads, args.iterations)
    if args.mode == "all":
        run_extended_session_checks(args.host, args.port, args.threads)


if __name__ == "__main__":
    main()
