#!/usr/bin/env python3
"""Unit tests for update_pypi_requirement_hashes.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest import mock

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "update_pypi_requirement_hashes.py"
SPEC = importlib.util.spec_from_file_location(
    "update_pypi_requirement_hashes", SCRIPT_PATH
)
assert SPEC is not None and SPEC.loader is not None
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


SAMPLE_REQ = """\
certifi==2026.11.20 \\
    --hash=sha256:aaaa
    # via requests
purpleair-api==2026.12.16b0 \\
    --hash=sha256:1111 \\
    --hash=sha256:2222
    # via purpleair-data-logger
purpleair-data-logger==2026.12.16b0
requests==2.34.2 \\
    --hash=sha256:bbbb
    # via
    #   purpleair-api
    #   purpleair-data-logger
"""


def test_parse_package_specs_normalizes_names():
    assert MOD.parse_package_specs(["PurpleAir_API==2026.12.19"]) == [
        ("purpleair-api", "2026.12.19")
    ]
    with pytest.raises(ValueError):
        MOD.parse_package_specs(["invalid-spec"])


def test_update_requirements_text_preserves_via_comments_and_handles_unhashed_line():
    updated = MOD.update_requirements_text(
        SAMPLE_REQ, "purpleair-api", "2026.12.19", ["cccc", "dddd"]
    )
    assert "purpleair-api==2026.12.19 \\\n" in updated
    assert "    --hash=sha256:cccc \\\n" in updated
    assert "    --hash=sha256:dddd\n    # via purpleair-data-logger\n" in updated

    updated2 = MOD.update_requirements_text(
        updated, "purpleair-data-logger", "2026.12.20", ["eeee"]
    )
    assert "purpleair-data-logger==2026.12.20 \\\n    --hash=sha256:eeee\n" in updated2
    assert "requests==2.34.2" in updated2


def test_verify_required_wheel_substrings():
    files = [
        "pkg-1.0-cp314-cp314-manylinux_2_28_x86_64.whl",
        "pkg-1.0.tar.gz",
    ]
    MOD.verify_required_wheel_substrings("pkg", "1.0", files, ["cp314", "manylinux"])
    with pytest.raises(ValueError):
        MOD.verify_required_wheel_substrings(
            "pkg", "1.0", files, ["cp315", "manylinux"]
        )


def test_main_dry_run_and_write(tmp_path: Path):
    req_file = tmp_path / "requirements.txt"
    req_file.write_text(SAMPLE_REQ, encoding="utf-8")

    fake_release = {
        "info": {"requires_dist": ["requests>=2.34.2"]},
        "urls": [
            {
                "filename": "purpleair_api-2026.12.19-cp314-cp314-manylinux_2_28_x86_64.whl",
                "digests": {"sha256": "deadbeef" * 8},
            }
        ],
    }

    with mock.patch.object(MOD, "fetch_pypi_release", return_value=fake_release):
        rc = MOD.main(
            [
                "--requirements",
                str(req_file),
                "--pkg",
                "purpleair-api==2026.12.19",
                "--require-wheel",
                "cp314",
                "--require-wheel",
                "manylinux",
                "--dry-run",
            ]
        )
        assert rc == 0
        assert "2026.12.16b0" in req_file.read_text(encoding="utf-8")

        rc2 = MOD.main(
            [
                "--requirements",
                str(req_file),
                "--pkg",
                "purpleair-api==2026.12.19",
            ]
        )
        assert rc2 == 0
        final_text = req_file.read_text(encoding="utf-8")
        assert "purpleair-api==2026.12.19" in final_text
        assert f"--hash=sha256:{'deadbeef' * 8}" in final_text
