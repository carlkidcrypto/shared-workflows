"""Tests for scripts/validate_repo_configs.py."""

import tempfile
import unittest
from pathlib import Path

from validate_repo_configs import main, validate_repo

CODECOV_SHA = "303a32d7a59b442fa8d48b6a1cc6825c09c847a5"
CHANGED_FILES_SHA = "9426d40962ed5378910ee2e21d5f8c6fcbf2dd96"


class TestValidateRepoConfigs(unittest.TestCase):
    def _write(self, root: Path, rel: str, content: str) -> None:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def test_valid_repo_configs_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(
                root,
                "codecov.yml",
                "coverage:\n  status:\n    project: {}\nflag_management:\n  default_rules:\n    name: python\n",
            )
            self._write(
                root,
                ".sonarcloud.properties",
                "sonar.exclusions=docs/**\nsonar.cpd.exclusions=docs/**\n",
            )
            self._write(
                root,
                ".github/dependabot.yml",
                'version: 2\nupdates:\n  - package-ecosystem: "github-actions"\n    groups:\n      github-actions:\n        patterns:\n          - "*"\n',
            )
            self._write(
                root,
                ".github/workflows/tests.yml",
                (
                    "jobs:\n  test:\n    steps:\n"
                    f"      - uses: tj-actions/changed-files@{CHANGED_FILES_SHA}\n"
                    f"      - uses: codecov/codecov-action@{CODECOV_SHA}\n"
                    "        with:\n"
                    "          token: ${{ secrets.CODECOV_TOKEN }}\n"
                    "          fail_ci_if_error: false\n"
                ),
            )
            res = validate_repo(
                root,
                require_codecov=True,
                require_sonar=True,
                require_dependabot=True,
                require_workflows=True,
            )
            self.assertTrue(res["passed"], res["errors"])
            self.assertEqual(main(["--repo-root", str(root)]), 0)

    def test_detects_missing_and_unpinned_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write(
                root,
                ".github/workflows/bad.yml",
                "steps:\n  - uses: actions/checkout@1234567\n  - uses: codecov/codecov-action@v5\n",
            )
            res = validate_repo(
                root,
                require_codecov=True,
                require_sonar=True,
                require_dependabot=True,
                require_workflows=True,
            )
            self.assertFalse(res["passed"])
            joined = "\n".join(res["errors"])
            self.assertIn("codecov.yml", joined)
            self.assertIn(".sonarcloud.properties", joined)
            self.assertIn("dependabot.yml", joined)
            self.assertIn("shortened commit SHA", joined)
            self.assertIn("full 40-char SHA", joined)
            self.assertIn("CODECOV_TOKEN", joined)
            self.assertIn("fail_ci_if_error: false", joined)
            self.assertEqual(main(["--repo-root", str(root)]), 1)


if __name__ == "__main__":
    unittest.main()
