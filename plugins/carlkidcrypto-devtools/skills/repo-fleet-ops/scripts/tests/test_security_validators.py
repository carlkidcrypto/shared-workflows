"""Unit tests covering subprocess/path security validators across devtools scripts."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest import mock

import pytest

SKILLS_ROOT = Path(__file__).resolve().parents[3]


def _load_module(rel_path: str, name: str):
    path = SKILLS_ROOT / rel_path
    parent = str(path.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "rel_path,valid_args,bad_flag",
    [
        (
            "ci-cd-workflow-optimization/scripts/_gh_common.py",
            ["pr", "list", "--repo", "carlkidcrypto/ezsnmp", "--json", "number"],
            "--hostname=evil.example",
        ),
        (
            "ci-cd-workflow-optimization/scripts/gh_pr_mail.py",
            ["api", "graphql", "-f", "query=query { viewer { login } }"],
            "--exec=evil",
        ),
        (
            "repo-fleet-ops/scripts/audit_open_prs.py",
            ["repo", "list", "carlkidcrypto", "--limit", "200", "--json", "name"],
            "--hostname=evil.example",
        ),
        (
            "repo-fleet-ops/scripts/audit_release_notes.py",
            ["api", "--paginate", "repos/carlkidcrypto/ezsnmp/releases"],
            "--config=evil",
        ),
        (
            "repo-fleet-ops/scripts/close_aw_rate_limit_issues.py",
            ["issue", "list", "--repo", "carlkidcrypto/ezsnmp", "--state", "open"],
            "--upload-pack=evil",
        ),
        (
            "repo-fleet-ops/scripts/sync_prs_with_main.py",
            ["git", "-C", "/tmp/repo", "merge-base", "--is-ancestor", "a", "b"],
            "--upload-pack=evil",
        ),
        (
            "repo-fleet-ops/scripts/inspect_pr_ci.py",
            [
                "pr",
                "view",
                "1",
                "--repo",
                "carlkidcrypto/ezsnmp",
                "--json",
                "statusCheckRollup",
            ],
            "--hostname=evil.example",
        ),
        (
            "repo-fleet-ops/scripts/retarget_stacked_pr.py",
            ["pr", "edit", "1", "--repo", "carlkidcrypto/ezsnmp", "--base", "main"],
            "--hostname=evil.example",
        ),
    ],
)
def test_validate_cmd_arg_positive_allowlist(
    rel_path: str, valid_args: list[str], bad_flag: str
) -> None:
    mod = _load_module(rel_path, f"mod_{Path(rel_path).stem}")
    for arg in valid_args:
        assert mod._validate_cmd_arg(arg) == arg
    assert mod._validate_cmd_arg("--") == "--"

    with pytest.raises(ValueError, match="Unsafe subprocess argument"):
        mod._validate_cmd_arg("bad\x00arg")

    with pytest.raises(ValueError, match="Disallowed subprocess flag"):
        mod._validate_cmd_arg(bad_flag)


def test_run_gh_rejects_invalid_gh_bin_and_runs_valid() -> None:
    for rel_path in (
        "ci-cd-workflow-optimization/scripts/_gh_common.py",
        "repo-fleet-ops/scripts/audit_open_prs.py",
        "repo-fleet-ops/scripts/audit_release_notes.py",
        "repo-fleet-ops/scripts/close_aw_rate_limit_issues.py",
    ):
        mod = _load_module(rel_path, f"gh_{Path(rel_path).stem}")
        with pytest.raises(ValueError, match="Invalid gh executable path"):
            mod.run_gh("gh\x00bad", ["api", "user"])
        fake = mock.MagicMock(returncode=0, stdout="{}", stderr="")
        with mock.patch.object(mod.subprocess, "run", return_value=fake) as run_mock:
            res = mod.run_gh("/usr/bin/gh", ["api", "user"])
        assert res.returncode == 0
        run_mock.assert_called_once()


def test_upload_issue_screenshot_run_git_validation(tmp_path: Path) -> None:
    mod = _load_module(
        "repo-fleet-ops/scripts/upload_issue_screenshot.py",
        "mod_upload_issue_screenshot",
    )
    with pytest.raises(ValueError, match="Unsafe git argument"):
        mod._run_git(tmp_path, ["status", "bad\x00arg"])
    with pytest.raises(ValueError, match="Disallowed git flag"):
        mod._run_git(tmp_path, ["fetch", "--upload-pack=evil"])
    fake = mock.MagicMock(returncode=0, stdout="", stderr="")
    with mock.patch.object(mod.subprocess, "run", return_value=fake) as run_mock:
        mod._run_git(tmp_path, ["status", "--porcelain", "--", "img.png"])
    run_mock.assert_called_once()


def test_verify_live_snmpd_parity_validation() -> None:
    mod = _load_module(
        "ezsnmp-live-snmpd-validation/scripts/verify_live_snmpd_parity.py",
        "mod_verify_live_snmpd_parity",
    )
    assert mod._validate_target("localhost", 11161) == "localhost:11161"
    with pytest.raises(ValueError, match="Unsafe SNMP host"):
        mod._validate_target("-evil", 11161)
    with pytest.raises(ValueError, match="Invalid SNMP port"):
        mod._validate_target("localhost", 99999)
    with pytest.raises(ValueError, match="Disallowed CLI app"):
        mod._run_cli("rm", "localhost:11161", [], ["sysDescr.0"])
    with pytest.raises(ValueError, match="Unsafe target"):
        mod._run_cli("snmpget", "-evil:11161", [], ["sysDescr.0"])
    fake = mock.MagicMock(returncode=0, stdout="ok", stderr="")
    with mock.patch.object(
        mod.shutil, "which", return_value="/usr/bin/snmpget"
    ), mock.patch.object(mod.subprocess, "run", return_value=fake) as run_mock:
        rc, out, err = mod._run_cli(
            "snmpget", "localhost:11161", ["-On"], ["sysDescr.0"]
        )
    assert (rc, out, err) == (0, "ok", "")
    run_mock.assert_called_once()
