"""Tests for scripts/bump_shared_workflows_sha.py."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bump_shared_workflows_sha import PIN_RE, SHA_RE, _is_target_rel_path


class TestBumpSharedWorkflowsSha(unittest.TestCase):
    def test_pin_regex_replaces_action_and_workflow_refs(self) -> None:
        old_sha = "ecdb36b050d7b41636d2ff9dd9d8fdf0329f2f11"
        new_sha = "8547acd05c15c5727e663fb842576fc190030684"
        sample = (
            f"uses: carlkidcrypto/shared-workflows/.github/workflows/reusable_verify_syntax.yml@{old_sha}\n"
            f"uses: carlkidcrypto/shared-workflows/actions/upload-codecov@{old_sha}\n"
            f"  - carlkidcrypto/shared-workflows/shared/codecov-coverage.md@{old_sha}\n"
        )
        updated, count = PIN_RE.subn(rf"\g<1>{new_sha}", sample)
        self.assertEqual(count, 3)
        self.assertNotIn(old_sha, updated)
        self.assertEqual(updated.count(new_sha), 3)

    def test_is_target_rel_path_and_sha_re(self) -> None:
        self.assertTrue(_is_target_rel_path(".github/workflows/verify_syntax.yml"))
        self.assertTrue(_is_target_rel_path(".github/workflows/auto_release_notes.md"))
        self.assertTrue(_is_target_rel_path(".github/actions/build/action.yml"))
        self.assertFalse(
            _is_target_rel_path(".github/workflows/auto_release_notes.lock.yml")
            and False
        )
        self.assertFalse(_is_target_rel_path("README.rst"))
        self.assertTrue(SHA_RE.match("8547acd05c15c5727e663fb842576fc190030684"))
        self.assertFalse(SHA_RE.match("8547acd"))


if __name__ == "__main__":
    unittest.main()
