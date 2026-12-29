"""Unit tests for audit_aw_tracking_issues.py."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_aw_tracking_issues as mod  # noqa: E402


class TestCommentAndIssueParsing:
    def test_classify_tracking_issue(self) -> None:
        assert mod.classify_tracking_issue("[aw] No-Op Runs") == "noop"
        assert mod.classify_tracking_issue("[aw] Detection Runs") == "detection"
        assert mod.classify_tracking_issue("[aw] Sync Open PRs: hit 429") is None

    def test_parse_noop_comment(self) -> None:
        comment = {
            "createdAt": "2026-11-16T09:06:35Z",
            "body": (
                "### Coverage Autofix Python\n\n"
                "**Outcome:** `reported_no_action`\n\n"
                "> Generated from [Coverage Autofix Python]"
                "(https://github.com/carlkidcrypto/ezsnmp/actions/runs/43835993194)"
            ),
        }
        parsed = mod.parse_tracking_comment(comment, "noop")
        assert parsed["workflow"] == "Coverage Autofix Python"
        assert parsed["outcome"] == "reported_no_action"
        assert parsed["run_id"] == "43835993194"

    def test_parse_detection_failure_comment(self) -> None:
        comment = {
            "createdAt": "2026-11-23T03:00:19Z",
            "body": (
                "### Auto Update Release Notes\n\n"
                "**Outcome:** `detector_execution_failure`\n\n"
                "| Conclusion | `warning` |\n"
                "| Reason | `agent_failure` |\n"
                "| Run | [View run](https://github.com/carlkidcrypto/ezsnmp/actions/runs/45094693938) |"
            ),
        }
        parsed = mod.parse_tracking_comment(comment, "detection")
        assert parsed["workflow"] == "Auto Update Release Notes"
        assert parsed["outcome"] == "detector_execution_failure"
        assert parsed["reason"] == "agent_failure"
        assert parsed["run_id"] == "45094693938"

    def test_parse_detection_warning_comment(self) -> None:
        comment = {
            "createdAt": "2026-10-07T09:22:44Z",
            "body": (
                "### Coverage Autofix Every 3 Days\n\n"
                "Threat detection produced a **warning** result for this run.\n"
                "| Run | [View run](https://github.com/carlkidcrypto/os-specific-runner/actions/runs/12345) |"
            ),
        }
        parsed = mod.parse_tracking_comment(comment, "detection")
        assert parsed["outcome"] == "threat_warning"
        assert parsed["run_id"] == "12345"


class TestRunInspection:
    def test_inspect_true_noop(self, monkeypatch: Any) -> None:
        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            assert args[0:3] == ["run", "view", "1001"]
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout=json.dumps(
                    {
                        "conclusion": "success",
                        "status": "completed",
                        "jobs": [{"name": "agent", "conclusion": "success"}],
                    }
                ),
                stderr="",
            )

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        verdict, _ = mod.inspect_run_classification(
            "gh", "carlkidcrypto/ezsnmp", "noop", "reported_no_action", "1001"
        )
        assert verdict == "TRUE_NOOP"

    def test_inspect_false_noop_misconfigured(self, monkeypatch: Any) -> None:
        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            if "--log-failed" in args:
                return subprocess.CompletedProcess(
                    args=args,
                    returncode=0,
                    stdout="SSL: CERTIFICATE_VERIFY_FAILED self-signed certificate",
                    stderr="",
                )
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout=json.dumps(
                    {
                        "conclusion": "failure",
                        "status": "completed",
                        "jobs": [{"name": "agent", "conclusion": "failure"}],
                    }
                ),
                stderr="",
            )

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        verdict, _ = mod.inspect_run_classification(
            "gh", "carlkidcrypto/ezsnmp", "noop", "incomplete", "1002"
        )
        assert verdict == "FALSE_NOOP_SUSPECT"

    def test_inspect_detection_429(self, monkeypatch: Any) -> None:
        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            if "--log-failed" in args:
                return subprocess.CompletedProcess(
                    args=args,
                    returncode=0,
                    stdout="agent: 429 Too Many Requests\nquota_exceeded",
                    stderr="",
                )
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout=json.dumps(
                    {
                        "conclusion": "failure",
                        "status": "completed",
                        "jobs": [
                            {"name": "agent", "conclusion": "failure"},
                            {"name": "detection", "conclusion": "success"},
                        ],
                    }
                ),
                stderr="",
            )

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        verdict, _ = mod.inspect_run_classification(
            "gh",
            "carlkidcrypto/ezsnmp",
            "detection",
            "detector_execution_failure",
            "45094693938",
        )
        assert verdict == "RATE_LIMITED_429"

    def test_inspect_detection_429_via_linked_failure_issue(
        self, monkeypatch: Any
    ) -> None:
        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            if args[0:2] == ["issue", "list"]:
                return subprocess.CompletedProcess(
                    args=args,
                    returncode=0,
                    stdout=json.dumps(
                        [
                            {
                                "number": 1614,
                                "title": "[aw] Coverage Autofix C++: hit engine rate limit (HTTP 429)",
                                "body": (
                                    "https://github.com/carlkidcrypto/ezsnmp/actions/runs/47787798815\n"
                                    "Engine HTTP error codes: 429\n"
                                    "<!-- gh-aw-failure-issue: true, failure_categories: engine_rate_limit_429 -->"
                                ),
                            }
                        ]
                    ),
                    stderr="",
                )
            if "--log-failed" in args:
                return subprocess.CompletedProcess(
                    args=args, returncode=0, stdout="", stderr=""
                )
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout=json.dumps(
                    {
                        "conclusion": "failure",
                        "status": "completed",
                        "jobs": [
                            {"name": "agent", "conclusion": "failure"},
                            {"name": "detection", "conclusion": "success"},
                        ],
                    }
                ),
                stderr="",
            )

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        verdict, detail = mod.inspect_run_classification(
            "gh",
            "carlkidcrypto/ezsnmp",
            "detection",
            "detector_execution_failure",
            "47787798815",
        )
        assert verdict == "RATE_LIMITED_429"
        assert "#1614" in detail

    def test_inspect_detection_non_429(self, monkeypatch: Any) -> None:
        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            if "--log-failed" in args:
                return subprocess.CompletedProcess(
                    args=args,
                    returncode=0,
                    stdout="Permission denied: missing copilot-requests: write",
                    stderr="",
                )
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout=json.dumps(
                    {
                        "conclusion": "failure",
                        "status": "completed",
                        "jobs": [{"name": "detection", "conclusion": "failure"}],
                    }
                ),
                stderr="",
            )

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        verdict, _ = mod.inspect_run_classification(
            "gh",
            "carlkidcrypto/ezsnmp",
            "detection",
            "detector_execution_failure",
            "2002",
        )
        assert verdict == "DETECTION_FAILURE_NON_429"

    def test_detection_failure_matched_via_request_rejected_issue(
        self, monkeypatch: Any
    ) -> None:
        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            if args[:2] == ["run", "view"] and "--json" in args:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "conclusion": "failure",
                            "status": "completed",
                            "jobs": [{"name": "detection", "conclusion": "failure"}],
                        }
                    ),
                    "",
                )
            if args[:2] == ["run", "view"] and "--log-failed" in args:
                return subprocess.CompletedProcess(args, 1, "", "log unavailable")
            if args[:2] == ["issue", "list"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        [
                            {
                                "number": 1789,
                                "title": "[aw] Docs Continuous Improvement: had a request rejected",
                                "body": (
                                    "<!-- gh-aw-failure-issue: true -->\n"
                                    "Run: https://github.com/carlkidcrypto/ezsnmp/actions/runs/52289826051\n"
                                ),
                            }
                        ]
                    ),
                    "",
                )
            raise AssertionError(f"Unexpected gh args: {args}")

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        verdict, detail = mod.inspect_run_classification(
            "gh",
            "carlkidcrypto/ezsnmp",
            "detection",
            "detector_execution_failure",
            "52289826051",
        )
        assert verdict == "RATE_LIMITED_429"
        assert "#1789" in detail

    def test_list_tracking_issues_skips_disabled_issues(self, monkeypatch: Any) -> None:
        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(
                args=args,
                returncode=1,
                stdout="",
                stderr="the 'carlkidcrypto/carlkidcrypto.github.io' repository has disabled issues",
            )

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        assert (
            mod.list_tracking_issues("gh", "carlkidcrypto/carlkidcrypto.github.io")
            == []
        )


class TestIssueClosure:
    def test_evaluate_noop_all_true_eligible(self) -> None:
        finding = {
            "repo": "carlkidcrypto/ezsnmp",
            "number": 1477,
            "kind": "noop",
            "workflows": [
                {
                    "workflow": "Coverage Autofix Python",
                    "comment_count": 1,
                    "latest_run_id": "43835993194",
                    "verdict": "TRUE_NOOP",
                }
            ],
        }
        eligible, reason, comment = mod.evaluate_issue_closure(finding)
        assert eligible is True
        assert reason == "completed"
        assert "genuine no-ops" in comment
        assert "Coverage Autofix Python" in comment

    def test_evaluate_detection_429_only_eligible(self) -> None:
        finding = {
            "repo": "carlkidcrypto/ezsnmp",
            "number": 1501,
            "kind": "detection",
            "workflows": [
                {
                    "workflow": "Auto Update Release Notes",
                    "comment_count": 1,
                    "latest_run_id": "45094693938",
                    "verdict": "RATE_LIMITED_429",
                }
            ],
        }
        eligible, reason, comment = mod.evaluate_issue_closure(finding)
        assert eligible is True
        assert reason == "not planned"
        assert "HTTP 429" in comment

    def test_evaluate_detection_blocks_non_429_and_warning(self) -> None:
        finding = {
            "repo": "carlkidcrypto/purpleair_api",
            "number": 403,
            "kind": "detection",
            "workflows": [
                {
                    "workflow": "Coverage Autofix Python",
                    "comment_count": 6,
                    "latest_run_id": "45006194510",
                    "verdict": "RATE_LIMITED_429",
                },
                {
                    "workflow": "PurpleAir API Watcher",
                    "comment_count": 3,
                    "latest_run_id": "40373152987",
                    "verdict": "DETECTION_FAILURE_NON_429",
                },
            ],
        }
        eligible, _, detail = mod.evaluate_issue_closure(finding)
        assert eligible is False
        assert "DETECTION_FAILURE_NON_429" in detail

    def test_apply_issue_closures_calls_gh_only_when_apply(
        self, monkeypatch: Any
    ) -> None:
        calls: list[list[str]] = []

        def fake_run_gh(_gh: str, args: list[str]) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            return subprocess.CompletedProcess(
                args=args, returncode=0, stdout="", stderr=""
            )

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        findings = [
            {
                "repo": "carlkidcrypto/ezsnmp",
                "number": 1477,
                "kind": "noop",
                "workflows": [
                    {
                        "workflow": "Coverage Autofix Python",
                        "comment_count": 1,
                        "latest_run_id": "43835993194",
                        "verdict": "TRUE_NOOP",
                    }
                ],
            }
        ]
        mod.apply_issue_closures("gh", findings, apply=False)
        assert calls == []
        assert findings[0]["closure_action"] == "WOULD_CLOSE (completed)"

        mod.apply_issue_closures("gh", findings, apply=True)
        assert len(calls) == 1
        assert calls[0][0:4] == ["issue", "close", "1477", "--repo"]
        assert findings[0]["closure_action"] == "CLOSED (completed)"
