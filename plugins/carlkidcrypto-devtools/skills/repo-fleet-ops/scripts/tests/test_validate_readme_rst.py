"""Unit tests for validate_readme_rst.py."""

import ssl
import subprocess
import urllib.error
from pathlib import Path
from unittest import mock

import pytest

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import validate_readme_rst as mod


def test_extract_image_urls_supports_substitutions_and_plain_directives(tmp_path: Path):
    readme = tmp_path / "README.rst"
    readme.write_text(
        ".. |npm Version| image:: https://img.shields.io/npm/v/foo?style=flat-square\n"
        "   :target: https://www.npmjs.com/package/foo\n"
        ".. image:: https://img.shields.io/pypi/v/foo?style=flat-square\n"
        ".. figure:: https://example.com/diagram.png\n"
        ".. |dup| image:: https://img.shields.io/npm/v/foo?style=flat-square\n",
        encoding="utf-8",
    )
    urls = mod.extract_image_urls(readme)
    assert urls == [
        "https://img.shields.io/npm/v/foo?style=flat-square",
        "https://img.shields.io/pypi/v/foo?style=flat-square",
        "https://example.com/diagram.png",
    ]


def test_check_url_falls_back_to_curl_on_ssl_error():
    ssl_err = urllib.error.URLError(ssl.SSLCertVerificationError("cert failed"))
    fake_curl = subprocess.CompletedProcess(
        args=["curl"],
        returncode=0,
        stdout="<svg><title>npm: v2026.11.27</title></svg>\n__CURL_META__200|image/svg+xml",
        stderr="",
    )
    with mock.patch.object(
        mod.urllib.request, "urlopen", side_effect=ssl_err
    ), mock.patch.object(
        mod.shutil, "which", return_value="/usr/bin/curl"
    ), mock.patch.object(
        mod.subprocess, "run", return_value=fake_curl
    ):
        result = mod.check_url("https://img.shields.io/npm/v/foo", timeout=10)
    assert result["ok"] is True
    assert result["status"] == 200
    assert result["title"] == "npm: v2026.11.27"


def test_check_url_flags_bad_svg_marker_via_curl():
    ssl_err = urllib.error.URLError(ssl.SSLCertVerificationError("cert failed"))
    fake_curl = subprocess.CompletedProcess(
        args=["curl"],
        returncode=0,
        stdout="<svg><title>winget: package not found</title></svg>\n__CURL_META__200|image/svg+xml",
        stderr="",
    )
    with mock.patch.object(
        mod.urllib.request, "urlopen", side_effect=ssl_err
    ), mock.patch.object(
        mod.shutil, "which", return_value="/usr/bin/curl"
    ), mock.patch.object(
        mod.subprocess, "run", return_value=fake_curl
    ):
        result = mod.check_url("https://img.shields.io/winget/v/foo", timeout=10)
    assert result["ok"] is False
    assert "not found" in result["error"]


def test_main_probe_url_mode(capsys: pytest.CaptureFixture[str]):
    with mock.patch.object(
        mod,
        "check_url",
        return_value={
            "url": "https://img.shields.io/npm/v/foo",
            "status": 200,
            "ok": True,
            "title": "npm: v1.0.0",
            "error": "",
        },
    ):
        rc = mod.main(["--probe-url", "https://img.shields.io/npm/v/foo"])
    assert rc == 0
    assert "npm: v1.0.0" in capsys.readouterr().out


def test_check_no_dotgithub_readme_passes_without_shadowing(tmp_path: Path):
    readme = tmp_path / "README.rst"
    readme.write_text("Title\n=====\n", encoding="utf-8")
    dotgithub = tmp_path / ".github"
    dotgithub.mkdir()
    (dotgithub / "AI_TOOLING.md").write_text("# Tooling\n", encoding="utf-8")
    res = mod.check_no_dotgithub_readme(readme)
    assert res["ok"] is True
    assert res["shadowing_files"] == []


def test_check_no_dotgithub_readme_fails_when_shadowing_present(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    readme = tmp_path / "README.rst"
    readme.write_text("Title\n=====\n", encoding="utf-8")
    dotgithub = tmp_path / ".github"
    dotgithub.mkdir()
    (dotgithub / "README.md").write_text("# Shadow\n", encoding="utf-8")

    res = mod.check_no_dotgithub_readme(readme)
    assert res["ok"] is False
    assert res["shadowing_files"] == [".github/README.md"]
    assert "AI_TOOLING.md" in res["error"]

    rc = mod.main([str(readme), "--skip-rst", "--skip-urls"])
    assert rc == 1
    assert "dotgithub_readme_shadow: FAIL" in capsys.readouterr().out
