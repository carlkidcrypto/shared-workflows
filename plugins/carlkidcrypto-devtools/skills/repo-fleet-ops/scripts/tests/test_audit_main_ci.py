"""Unit tests for audit_main_ci.py."""

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import audit_main_ci as mod


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(
        args=["gh"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def test_select_target_runs_only_latest_per_workflow():
    runs = [
        {"id": 10, "workflow_id": 1, "status": "completed", "conclusion": "success"},
        {"id": 9, "workflow_id": 1, "status": "completed", "conclusion": "failure"},
        {"id": 8, "workflow_id": 2, "status": "completed", "conclusion": "failure"},
        {"id": 7, "workflow_id": 3, "status": "in_progress", "conclusion": None},
    ]
    latest_failed = mod.select_target_runs(runs, all_runs=False)
    assert [r["id"] for r in latest_failed] == [8]

    all_failed = mod.select_target_runs(runs, all_runs=True)
    assert [r["id"] for r in all_failed] == [9, 8]


def test_strip_post_job_noise_removes_ansi_and_cleanup():
    raw = (
        "\x1b[31mFAILED tests/test_foo.py::test_bar\x1b[0m\n"
        "AssertionError: expected 1 == 2\n"
        "##[group]Post Checkout\n"
        "git config cleanup noise\n"
    )
    cleaned = mod.strip_post_job_noise(raw, max_lines=10)
    assert cleaned == [
        "FAILED tests/test_foo.py::test_bar",
        "AssertionError: expected 1 == 2",
    ]


def test_classify_run_copilot_429_infra_and_real_failure():
    def fake_run_gh(_gh_bin, args):
        endpoint = args[-1]
        if endpoint.endswith("/runs/100/jobs?per_page=100"):
            return _completed(
                stdout=json.dumps(
                    {
                        "jobs": [
                            {
                                "id": 1001,
                                "name": "agent",
                                "conclusion": "failure",
                                "runner_id": 42,
                                "steps": [
                                    {"name": "Run Copilot", "conclusion": "failure"}
                                ],
                            }
                        ]
                    }
                )
            )
        if endpoint.endswith("/jobs/1001/logs"):
            assert "--allow-escape-sequences" in args
            return _completed(stdout="Error: ai_credits_rate_limit_error HTTP 429\n")
        if endpoint.endswith("/runs/200/jobs?per_page=100"):
            return _completed(
                stdout=json.dumps(
                    {
                        "jobs": [
                            {
                                "id": 2001,
                                "name": "win-arm64",
                                "conclusion": "cancelled",
                                "runner_id": 0,
                                "steps": [],
                            }
                        ]
                    }
                )
            )
        if endpoint.endswith("/runs/300/jobs?per_page=100"):
            return _completed(
                stdout=json.dumps(
                    {
                        "jobs": [
                            {
                                "id": 3001,
                                "name": "pytest",
                                "conclusion": "failure",
                                "runner_id": 99,
                                "steps": [
                                    {"name": "Run pytest", "conclusion": "failure"}
                                ],
                            }
                        ]
                    }
                )
            )
        if endpoint.endswith("/jobs/3001/logs"):
            return _completed(stdout="E   AssertionError: boom\nPost job cleanup\n")
        if endpoint.endswith("/rerun-failed-jobs"):
            return _completed(stdout="")
        raise AssertionError(f"Unexpected args: {args}")

    with mock.patch.object(mod, "run_gh", side_effect=fake_run_gh):
        r429 = mod.classify_run(
            "gh",
            "carlkidcrypto/ezsnmp",
            {
                "id": 100,
                "name": "AW Agent",
                "conclusion": "failure",
                "event": "schedule",
            },
        )
        r_infra = mod.classify_run(
            "gh",
            "carlkidcrypto/ezsnmp",
            {"id": 200, "name": "CI", "conclusion": "cancelled", "event": "push"},
            rerun_infra=True,
            dry_run=True,
        )
        r_real = mod.classify_run(
            "gh",
            "carlkidcrypto/ezsnmp",
            {"id": 300, "name": "Tests", "conclusion": "failure", "event": "push"},
        )

    assert r429["category"] == "COPILOT_429"
    assert r_infra["category"] == "INFRA_CANCELLED"
    assert r_infra["rerun_status"] == "dry_run"
    assert r_real["category"] == "REAL_FAILURE"
    assert r_real["failed_jobs"][0]["failed_steps"] == ["Run pytest"]
    assert r_real["log_tail"] == ["E   AssertionError: boom"]
