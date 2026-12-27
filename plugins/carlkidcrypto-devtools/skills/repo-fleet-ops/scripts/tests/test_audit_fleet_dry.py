#!/usr/bin/env python3
"""Unit tests for repo-fleet-ops/scripts/audit_fleet_dry.py."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_fleet_dry  # noqa: E402

PIN_OLD = "1111111111111111111111111111111111111111"


def _init_repo_with_files(repo_dir: Path, files: dict[str, str]) -> str:
    """Create a git repo with an initial commit on main and return its full SHA."""
    repo_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=repo_dir,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"], cwd=repo_dir, check=True
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"], cwd=repo_dir, check=True
    )
    for rel, content in files.items():
        target = repo_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=repo_dir,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo_dir, text=True
    ).strip()
    return sha


class TestAuditFleetDry(unittest.TestCase):
    """Tests for fleet-wide DRY auditing."""

    def test_run_audit_detects_drift_inline_actions_md_and_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sw_sha = _init_repo_with_files(
                root / "shared-workflows",
                {
                    ".github/workflows/reusable_tests_python.yml": "name: Reusable\n",
                    "actions/upload-codecov/action.yml": "name: Upload\n",
                    "scripts/generate_icon_assets.py": "print('icon')\n",
                    "shared/codecov-coverage.md": "# Shared\n",
                },
            )
            sw_short = sw_sha[:7]

            _init_repo_with_files(
                root / "repo_a",
                {
                    ".github/workflows/tests_python.yml": (
                        f"uses: carlkidcrypto/shared-workflows/.github/workflows/reusable_tests_python.yml@{sw_sha}\n"
                    ),
                    ".github/workflows/custom.yml": "name: Custom\n" * 10,
                    ".github/workflows/agent.md": (
                        f"imports:\n  - carlkidcrypto/shared-workflows/shared/codecov-coverage.md@{sw_sha}\n"
                    ),
                    ".github/actions/upload-codecov/action.yml": "name: Local Dup\n",
                    "tools/helper.py": "def run():\n    return 1\n",
                },
            )
            _init_repo_with_files(
                root / "repo_b",
                {
                    ".github/workflows/tests_python.yml": "name: Inline Tests\n",
                    ".github/workflows/custom.yml": "name: Custom\n" * 10,
                    ".github/workflows/agent.md": "# No shared import\n",
                    ".github/actions/custom-action/action.yml": (
                        f"uses: carlkidcrypto/shared-workflows/actions/upload-codecov@{PIN_OLD}\n"
                    ),
                    "tools/helper.py": "def run():\n    return 1\n",
                },
            )

            report = audit_fleet_dry.run_audit(
                root,
                repos=("repo_a", "repo_b", "missing_repo"),
                ref="main",
                do_fetch=False,
            )

            self.assertEqual(report["shared_workflows"]["head_short"], sw_short)
            self.assertEqual(report["missing_repos"], ["missing_repo"])
            self.assertTrue(report["sha_pin_drift"]["repo_a"]["up_to_date"])
            self.assertFalse(report["sha_pin_drift"]["repo_b"]["up_to_date"])
            self.assertEqual(report["sha_pin_drift"]["repo_b"]["pins"], [PIN_OLD[:7]])

            # tests_python.yml has 1 inline (repo_b) and 1 reusable caller (repo_a)
            self.assertIn("tests_python.yml", report["inline_workflows"])
            self.assertIn("custom.yml", report["inline_workflows"])

            # Local composite action overlapping shared-workflows flagged
            self.assertTrue(
                report["local_actions"]["upload-codecov"]["in_shared_workflows"]
            )
            self.assertFalse(
                report["local_actions"]["custom-action"]["in_shared_workflows"]
            )

            # Agentic workflow .md import comparison
            self.assertEqual(
                len(report["agentic_workflows"]["agent.md"]["no_shared_import"]), 1
            )
            self.assertEqual(
                len(report["agentic_workflows"]["agent.md"]["with_import"]), 1
            )

            # Repeated identical scripts
            self.assertTrue(report["repeated_scripts"]["helper.py"]["identical"])
            self.assertEqual(
                report["repeated_scripts"]["helper.py"]["variant_count"], 1
            )

            rendered = audit_fleet_dry.format_report(report)
            self.assertIn("UP-TO-DATE", rendered)
            self.assertIn("[IN SHARED-WORKFLOWS!]", rendered)
            self.assertIn("[IDENTICAL]", rendered)

    def test_main_json_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_repo_with_files(
                root / "shared-workflows",
                {".github/workflows/reusable_a.yml": "name: A\n"},
            )
            _init_repo_with_files(root / "repo_a", {"README.md": "hi\n"})

            stdout = io.StringIO()
            with redirect_stdout(stdout):
                rc = audit_fleet_dry.main(
                    [
                        "--root",
                        str(root),
                        "--repo",
                        "repo_a",
                        "--ref",
                        "main",
                        "--no-fetch",
                        "--json",
                    ]
                )

            self.assertEqual(rc, 0)
            parsed = json.loads(stdout.getvalue())
            self.assertEqual(parsed["scanned_repos"], ["repo_a"])
            self.assertEqual(
                parsed["shared_workflows"]["reusable_workflows"], ["reusable_a.yml"]
            )

    def test_run_git_rejects_disallowed_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                audit_fleet_dry.run_git(Path(tmp), "--upload-pack=evil")


if __name__ == "__main__":
    unittest.main()
