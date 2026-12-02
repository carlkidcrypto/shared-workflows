"""Unit tests for sweep_aw_429.py and legacy agent_failure handling."""

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import audit_aw_tracking_issues as audit_mod
import sweep_aw_429 as sweep_mod


def test_build_commands_defaults_and_apply():
    cmds = sweep_mod.build_commands(repos=None, apply=False, json_output=False)
    assert "--all-repos" in cmds["direct"]
    assert "--verify-logs" in cmds["direct"]
    assert "--apply" not in cmds["direct"]
    assert "--inspect-runs" in cmds["tracking"]
    assert "--apply" not in cmds["tracking"]

    cmds_apply = sweep_mod.build_commands(
        repos=["ezsnmp", "purpleair_api"], apply=True, json_output=True
    )
    assert cmds_apply["direct"].count("--repo") == 2
    assert "--apply" in cmds_apply["direct"]
    assert "--json" in cmds_apply["direct"]
    assert "--repos" in cmds_apply["tracking"]
    assert "--apply" in cmds_apply["tracking"]
    assert "--json" in cmds_apply["tracking"]


def test_legacy_agent_failure_warning_recovered_when_later_run_succeeded():
    fake_run_list = subprocess.CompletedProcess(
        args=["gh"],
        returncode=0,
        stdout=json.dumps([{"databaseId": 99999, "conclusion": "success"}]),
        stderr="",
    )
    with mock.patch.object(audit_mod, "run_gh", return_value=fake_run_list):
        verdict, detail = audit_mod.inspect_run_classification(
            gh_bin="gh",
            full_repo="carlkidcrypto/purpleair_api",
            kind="detection",
            latest_outcome="threat_warning",
            run_id="36666225151",
            latest_reason="agent_failure",
            workflow="Update Changelog",
        )
    assert verdict == "LEGACY_AGENT_FAILURE_RECOVERED"
    assert "99999" in detail

    eligible, reason, _ = audit_mod.evaluate_issue_closure(
        {
            "kind": "detection",
            "workflows": [
                {
                    "workflow": "Update Changelog",
                    "comment_count": 1,
                    "latest_run_id": "36666225151",
                    "verdict": verdict,
                }
            ],
        }
    )
    assert eligible is True
    assert reason == "completed"


def test_legacy_agent_failure_warning_recovered_when_workflow_retired():
    fake_404 = subprocess.CompletedProcess(
        args=["gh"],
        returncode=1,
        stdout="",
        stderr="could not find workflow",
    )
    with mock.patch.object(audit_mod, "run_gh", return_value=fake_404):
        verdict, detail = audit_mod.inspect_run_classification(
            gh_bin="gh",
            full_repo="carlkidcrypto/purpleair_data_logger",
            kind="detection",
            latest_outcome="threat_warning",
            run_id="37553778947",
            latest_reason="agent_failure",
            workflow="Docs Continuous Improvement Every 3 Days",
        )
    assert verdict == "LEGACY_AGENT_FAILURE_RECOVERED"
    assert "retired/renamed" in detail
