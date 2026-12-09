"""Unit tests for sync_release_project.py."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sync_release_project as mod  # noqa: E402


class TestCommitExtractionAndCategorization:
    def test_extract_numbers_from_commits(self) -> None:
        commits = [
            {
                "commit": {
                    "message": "feat(swig): optimize typemaps (#1585)\n\nFixes #1580"
                }
            },
            {
                "commit": {
                    "message": "Merge pull request #1592 from carlkidcrypto/test/perf\n\nCloses #1578, refs #1579"
                }
            },
        ]
        prs, issues = mod.extract_numbers_from_commits(commits)
        assert prs == {1585, 1592}
        assert issues == {1578, 1579, 1580}

    def test_categorize_perf_swig_cpp_pr(self) -> None:
        labels = mod.categorize_item(
            "perf(swig): add %nothread to Result accessors (#1584)",
            file_paths=[
                "ezsnmp/interface/datatypes.i",
                "ezsnmp/src/datatypes.cpp",
                "python_tests/test_perf_regressions.py",
            ],
        )
        assert {
            "performance",
            "area:swig",
            "area:cpp",
            "area:python",
            "tests",
        } <= set(labels)

    def test_categorize_integration_and_docs_and_ci(self) -> None:
        labels = mod.categorize_item(
            "test(fd): harden cross-platform FD leak tests",
            file_paths=[
                "integration_tests/test_file_descriptors.py",
                "cpp_tests/test_file_descriptors.cpp",
                ".github/workflows/integration_tests.yml",
                "sphinx_docs_build/source/software_requirements.rst",
            ],
        )
        assert {
            "tests",
            "area:integration",
            "area:cpp",
            "area:python",
            "ci",
            "documentation",
        } <= set(labels)

    def test_categorize_aw_and_dependabot(self) -> None:
        aw_labels = mod.categorize_item("[aw] Triage Incoming Bug Reports: hit 429")
        assert {"automated-pr", "ci"} <= set(aw_labels)

        dep_labels = mod.categorize_item(
            "chore(deps): bump actions/checkout from 4 to 5"
        )
        assert "dependencies" in dep_labels


class TestSyncWorkflowDryRunAndApply:
    def test_dry_run_discovers_labels_and_project_idempotently(
        self, monkeypatch: Any
    ) -> None:
        calls: List[List[str]] = []

        def fake_run_gh(
            gh_bin: str, args: List[str]
        ) -> subprocess.CompletedProcess[str]:
            calls.append(list(args))
            if args[:2] == ["release", "list"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps([{"tagName": "v2026.11.28"}]),
                    "",
                )
            if args[0] == "api" and "compare/v2026.11.28...HEAD" in args[1]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "commits": [
                                {
                                    "commit": {
                                        "message": "perf(swig): speed up Result (#1584)\n\nFixes #1579"
                                    }
                                }
                            ]
                        }
                    ),
                    "",
                )
            if args[0] == "api" and args[1].endswith("/issues/1584"):
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "number": 1584,
                            "state": "closed",
                            "title": "perf(swig): speed up Result",
                            "body": "Fixes #1579",
                            "html_url": "https://github.com/carlkidcrypto/ezsnmp/pull/1584",
                            "pull_request": {},
                            "labels": [{"name": "performance"}],
                        }
                    ),
                    "",
                )
            if args[0] == "api" and "/pulls/1584/files" in args[1]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps([{"filename": "ezsnmp/interface/datatypes.i"}]),
                    "",
                )
            if args[0] == "api" and args[1].endswith("/issues/1579"):
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "number": 1579,
                            "state": "closed",
                            "title": "perf(swig): add %nothread",
                            "body": "",
                            "html_url": "https://github.com/carlkidcrypto/ezsnmp/issues/1579",
                            "labels": [],
                        }
                    ),
                    "",
                )
            if args[:2] == ["project", "list"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "projects": [
                                {
                                    "number": 19,
                                    "title": "ezsnmp Roadmap",
                                    "closed": False,
                                    "url": "https://github.com/users/carlkidcrypto/projects/19",
                                }
                            ]
                        }
                    ),
                    "",
                )
            if args[:2] == ["project", "item-list"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "items": [
                                {
                                    "content": {
                                        "url": "https://github.com/carlkidcrypto/ezsnmp/pull/1584"
                                    }
                                }
                            ]
                        }
                    ),
                    "",
                )
            raise AssertionError(f"Unexpected gh call: {args}")

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        result = mod.sync_release_items(
            gh_bin="gh",
            full_repo="carlkidcrypto/ezsnmp",
            owner="carlkidcrypto",
            apply=False,
        )
        assert result["from_tag"] == "v2026.11.28"
        assert result["project"]["number"] == 19
        by_num: Dict[int, Dict[str, Any]] = {
            item["number"]: item for item in result["items"]
        }
        assert by_num[1584]["project_action"] == "already-in-project"
        assert by_num[1584]["labels_to_add"] == ["area:swig"]
        assert by_num[1584]["label_action"] == "would-label"
        assert by_num[1579]["project_action"] == "would-add"
        assert set(by_num[1579]["labels_to_add"]) == {"area:swig", "performance"}

    def test_apply_labels_and_adds_to_project(self, monkeypatch: Any) -> None:
        calls: List[List[str]] = []

        def fake_run_gh(
            gh_bin: str, args: List[str]
        ) -> subprocess.CompletedProcess[str]:
            calls.append(list(args))
            if args[0] == "api" and "compare/" in args[1]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {"commits": [{"commit": {"message": "fix(cpp): bug (#42)"}}]}
                    ),
                    "",
                )
            if args[0] == "api" and args[1].endswith("/issues/42"):
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "number": 42,
                            "state": "closed",
                            "title": "fix(cpp): bug",
                            "body": "",
                            "html_url": "https://github.com/carlkidcrypto/ezsnmp/pull/42",
                            "pull_request": {},
                            "labels": [],
                        }
                    ),
                    "",
                )
            if args[0] == "api" and "/pulls/42/files" in args[1]:
                return subprocess.CompletedProcess(
                    args, 0, json.dumps([{"filename": "ezsnmp/src/helpers.cpp"}]), ""
                )
            if args[:2] == ["label", "list"]:
                return subprocess.CompletedProcess(
                    args, 0, json.dumps([{"name": "bug"}]), ""
                )
            if args[:2] == ["label", "create"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            if args[:3] == ["api", "-X", "POST"] and args[3].endswith(
                "/issues/42/labels"
            ):
                return subprocess.CompletedProcess(args, 0, "[]", "")
            if args[:2] == ["project", "view"]:
                return subprocess.CompletedProcess(
                    args,
                    0,
                    json.dumps(
                        {
                            "number": 19,
                            "title": "ezsnmp",
                            "closed": False,
                            "url": "https://github.com/users/carlkidcrypto/projects/19",
                        }
                    ),
                    "",
                )
            if args[:2] == ["project", "item-list"]:
                return subprocess.CompletedProcess(
                    args, 0, json.dumps({"items": []}), ""
                )
            if args[:2] == ["project", "item-add"]:
                return subprocess.CompletedProcess(args, 0, "", "")
            raise AssertionError(f"Unexpected gh call: {args}")

        monkeypatch.setattr(mod, "run_gh", fake_run_gh)
        result = mod.sync_release_items(
            gh_bin="gh",
            full_repo="carlkidcrypto/ezsnmp",
            owner="carlkidcrypto",
            from_tag="v1.0.0",
            to_tag="v1.1.0",
            project_number=19,
            apply=True,
        )
        assert result["items"][0]["label_action"] == "labeled"
        assert result["items"][0]["project_action"] == "added"
        assert any(c[:3] == ["label", "create", "area:cpp"] for c in calls)
        assert any(
            c[:4]
            == ["api", "-X", "POST", "repos/carlkidcrypto/ezsnmp/issues/42/labels"]
            for c in calls
        )
        assert any(c[:3] == ["project", "item-add", "19"] for c in calls)
