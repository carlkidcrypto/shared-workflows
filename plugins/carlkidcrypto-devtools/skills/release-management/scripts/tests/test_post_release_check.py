"""Unit tests for post_release_check.py."""

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import post_release_check as mod


def test_get_release_workflow_runs_filters_by_tag():
    sample_runs = [
        {
            "databaseId": 1,
            "workflowName": "npm Distributions",
            "status": "completed",
            "conclusion": "success",
            "url": "https://example.com/1",
            "headBranch": "v2026.11.28b0",
        },
        {
            "databaseId": 2,
            "workflowName": "npm Distributions",
            "status": "completed",
            "conclusion": "failure",
            "url": "https://example.com/2",
            "headBranch": "v2026.11.27",
        },
    ]
    fake_res = subprocess.CompletedProcess(
        args=["gh"], returncode=0, stdout=json.dumps(sample_runs), stderr=""
    )
    with mock.patch.object(mod.subprocess, "run", return_value=fake_res):
        runs = mod.get_release_workflow_runs(
            "gh", "carlkidcrypto/purpleair_data_logger", "v2026.11.28b0"
        )
    assert len(runs) == 1
    assert runs[0]["databaseId"] == 1


def test_check_live_registries_parses_pypi_npm_nuget():
    def fake_curl_json(url: str, timeout: int = 10):
        if "pypi.org" in url:
            return {"info": {"version": "2026.11.27"}}
        if "npmjs.org" in url:
            return {"latest": "2026.11.27", "next": "2026.11.28-beta.0"}
        if "nuget.org" in url:
            return {"versions": ["2026.11.25", "2026.11.27"]}
        return None

    with mock.patch.object(mod, "curl_json", side_effect=fake_curl_json):
        res = mod.check_live_registries("purpleair_data_logger")
    assert res["pypi"] == "2026.11.27"
    assert res["npm_dist_tags"]["next"] == "2026.11.28-beta.0"
    assert res["nuget_latest"] == "2026.11.27"
