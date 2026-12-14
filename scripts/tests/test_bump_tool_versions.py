"""Tests for scripts/bump_tool_versions.py."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bump_tool_versions import bump_repo_tools


class TestBumpToolVersions(unittest.TestCase):
    def test_bumps_workflow_defaults_and_shared_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wf = root / ".github" / "workflows"
            wf.mkdir(parents=True)
            (root / "tools").mkdir()
            (root / "shared").mkdir()

            (wf / "reusable_verify_syntax.yml").write_text(
                "      yamllint-version:\n        default: '1.38.0'\n"
                "      actionlint-version:\n        default: 'v1.7.12'\n"
                "      gh-aw-version:\n        default: 'v0.89.21'\n",
                encoding="utf-8",
            )
            (wf / "verify_syntax.yml").write_text(
                "      - run: python -m pip install yamllint==1.38.0\n"
                "      - uses: ./actions/setup-actionlint\n        with:\n          version: v1.7.12\n",
                encoding="utf-8",
            )
            (root / "tools" / "actionlint-version.txt").write_text(
                "v1.7.12\n", encoding="utf-8"
            )
            (root / "shared" / "sample.md").write_text(
                "gh-aw-version: 'v0.89.21'\n", encoding="utf-8"
            )

            changed = bump_repo_tools(root, "1.39.0", "v1.7.13", "v0.90.0")
            self.assertEqual(
                changed,
                [
                    ".github/workflows/reusable_verify_syntax.yml",
                    ".github/workflows/verify_syntax.yml",
                    "shared/sample.md",
                    "tools/actionlint-version.txt",
                ],
            )
            self.assertIn("1.39.0", (wf / "reusable_verify_syntax.yml").read_text())
            self.assertIn("yamllint==1.39.0", (wf / "verify_syntax.yml").read_text())
            self.assertEqual(
                (root / "tools" / "actionlint-version.txt").read_text().strip(),
                "v1.7.13",
            )
            self.assertIn("v0.90.0", (root / "shared" / "sample.md").read_text())


if __name__ == "__main__":
    unittest.main()
