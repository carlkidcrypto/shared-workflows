#!/usr/bin/env python3
"""Unit tests for upload_issue_screenshot.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest import mock

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "upload_issue_screenshot.py"
SPEC = importlib.util.spec_from_file_location("upload_issue_screenshot", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


def test_infer_github_slug_https_and_ssh():
    assert (
        MOD.infer_github_slug(
            "https://github.com/carlkidcrypto/purpleair-matterbridge.git"
        )
        == "carlkidcrypto/purpleair-matterbridge"
    )
    assert (
        MOD.infer_github_slug("git@github.com:carlkidcrypto/ezsnmp.git")
        == "carlkidcrypto/ezsnmp"
    )
    with pytest.raises(ValueError):
        MOD.infer_github_slug("https://example.com/other/repo.git")


def test_validate_safe_subdir_rejects_traversal():
    assert MOD.validate_safe_subdir("issue-screenshots/pr-1") == Path(
        "issue-screenshots/pr-1"
    )
    with pytest.raises(ValueError):
        MOD.validate_safe_subdir("../escape")


def test_validate_branch_and_commit_message():
    assert MOD.validate_branch_name("ci-screenshots") == "ci-screenshots"
    with pytest.raises(ValueError):
        MOD.validate_branch_name("--delete")
    with pytest.raises(ValueError):
        MOD.validate_branch_name("a..b")
    assert MOD.validate_commit_message("docs: add image") == "docs: add image"
    with pytest.raises(ValueError):
        MOD.validate_commit_message("-flag")


def test_build_raw_url():
    url = MOD.build_raw_url(
        "carlkidcrypto/purpleair-matterbridge",
        "8049899a33ab7f1238e4a0df157fbc105296307d",
        "issue-screenshots/test.png",
    )
    assert url == (
        "https://raw.githubusercontent.com/carlkidcrypto/purpleair-matterbridge/"
        "8049899a33ab7f1238e4a0df157fbc105296307d/issue-screenshots/test.png"
    )


def test_upload_screenshots_dry_run(tmp_path: Path):
    fake_repo = tmp_path / "repo"
    (fake_repo / ".git").mkdir(parents=True)
    img = tmp_path / "sample.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    with mock.patch.object(
        MOD,
        "_run_git",
        return_value=mock.Mock(
            stdout="https://github.com/carlkidcrypto/purpleair-matterbridge.git\n"
        ),
    ):
        result = MOD.upload_screenshots(fake_repo, [img], dry_run=True)

    assert result["dry_run"] is True
    assert result["repo"] == "carlkidcrypto/purpleair-matterbridge"
    assert len(result["images"]) == 1
    assert result["images"][0]["dest"] == "issue-screenshots/sample.png"
