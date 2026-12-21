"""Unit tests for triage_release_issues.py."""

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import triage_release_issues as mod


def _completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(
        args=["gh"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def test_resolve_previous_tag_respects_stable_only():
    tags = [
        {"name": "v2026.12.20b0"},
        {"name": "v2026.12.19rc1"},
        {"name": "v2026.12.19"},
    ]
    with mock.patch.object(mod, "run_gh", return_value=_completed(json.dumps(tags))):
        assert (
            mod.resolve_previous_tag("gh", "carlkidcrypto/ezsnmp", stable_only=False)
            == "v2026.12.20b0"
        )
        assert (
            mod.resolve_previous_tag("gh", "carlkidcrypto/ezsnmp", stable_only=True)
            == "v2026.12.19"
        )


def test_triage_issues_categorizes_all_buckets():
    issues = [
        {"number": 10, "title": "Fix crash on empty OID", "body": "", "url": "u10"},
        {"number": 11, "title": "Add ASan support", "body": "", "url": "u11"},
        {"number": 12, "title": "Partial refactor", "body": "", "url": "u12"},
        {
            "number": 13,
            "title": "[aw] CI Doctor hit engine rate limit (HTTP 429)",
            "body": "engine_rate_limit_429",
            "url": "u13",
        },
        {"number": 14, "title": "Protected tracking issue", "body": "", "url": "u14"},
        {"number": 15, "title": "Future feature idea", "body": "", "url": "u15"},
    ]
    merged_prs = [
        {
            "number": 100,
            "title": "fix: guard empty OID (#10)",
            "body": "Fixes #10",
            "mergedAt": "2026-12-18T10:00:00Z",
        },
        {
            "number": 101,
            "title": "feat: part 1 refactor (#12)",
            "body": "Refs #12",
            "mergedAt": "2026-12-19T10:00:00Z",
        },
        {
            "number": 99,
            "title": "old merged PR (#15)",
            "body": "Fixes #15",
            "mergedAt": "2026-11-01T00:00:00Z",
        },
    ]
    open_prs = [
        {"number": 200, "title": "feat: ASan POC (#11)", "body": "Tracks #11"},
    ]

    result = mod.triage_issues(
        issues=issues,
        merged_prs=merged_prs,
        open_prs=open_prs,
        since_date="2026-12-01T00:00:00Z",
        excluded={14},
    )

    assert result["counts"] == {
        "RESOLVED": 1,
        "PARTIAL": 2,
        "AW_429": 1,
        "UNTOUCHED": 1,
        "EXCLUDED": 1,
    }
    assert [i["number"] for i in result["categories"]["RESOLVED"]] == [10]
    assert [i["number"] for i in result["categories"]["PARTIAL"]] == [11, 12]
    assert [i["number"] for i in result["categories"]["AW_429"]] == [13]
    assert [i["number"] for i in result["categories"]["EXCLUDED"]] == [14]
    assert [i["number"] for i in result["categories"]["UNTOUCHED"]] == [15]
