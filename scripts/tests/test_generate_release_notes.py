"""Unit tests for scripts/generate_release_notes.py."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "generate_release_notes.py"
_SPEC = importlib.util.spec_from_file_location(
    "generate_release_notes", str(_SCRIPT_PATH)
)
assert _SPEC is not None and _SPEC.loader is not None
gen_mod = importlib.util.module_from_spec(_SPEC)
sys.modules["generate_release_notes"] = gen_mod
_SPEC.loader.exec_module(gen_mod)


class TestGenerateReleaseNotes(unittest.TestCase):
    """Test cases for generate_release_notes."""

    def test_clean_title(self) -> None:
        raw1 = (
            "Fix rate limit header parsing (#123) by @contributor "
            "in https://github.com/owner/example_pkg/pull/123"
        )
        self.assertEqual(gen_mod.clean_title(raw1), "Fix rate limit header parsing")

        raw2 = "[docs] Update documentation for Read API #456"
        self.assertEqual(
            gen_mod.clean_title(raw2), "[docs] Update documentation for Read API"
        )

    def test_rewrite_to_natural_language(self) -> None:
        self.assertEqual(
            gen_mod.rewrite_to_natural_language(
                "feat(read): add batch sensor request option"
            ),
            "Adds batch sensor request option",
        )
        self.assertEqual(
            gen_mod.rewrite_to_natural_language(
                "fix: resolve timeout on large payload"
            ),
            "Resolves timeout on large payload",
        )
        self.assertEqual(
            gen_mod.rewrite_to_natural_language(
                "chore(deps): bump requests from 2.31 to 2.32"
            ),
            "Bumps requests from 2.31 to 2.32",
        )

    def test_categorize_item(self) -> None:
        self.assertEqual(
            gen_mod.categorize_item("Update deps", ["requirements.txt"]),
            "Dependencies",
        )
        self.assertEqual(
            gen_mod.categorize_item("Fix CI", [".github/workflows/ci.yml"]),
            "CI / Workflows",
        )
        self.assertEqual(
            gen_mod.categorize_item("Add unit test", ["tests/test_example.py"]),
            "Tests",
        )
        self.assertEqual(
            gen_mod.categorize_item(
                "Fix bug in core",
                ["example_pkg/client.py"],
                core_prefixes=("example_pkg/",),
            ),
            "Bug Fixes",
        )

    def test_parse_semver_and_determine_base_tag(self) -> None:
        self.assertEqual(gen_mod.parse_semver("v1.5.0"), (1, 5, 0, 1, ""))
        releases = [
            {"tag_name": "v1.4.0", "prerelease": False},
            {"tag_name": "v1.5.0a0", "prerelease": True},
            {"tag_name": "v1.5.0", "prerelease": False},
        ]
        self.assertEqual(
            gen_mod.determine_base_tag(
                releases[-1], releases, {"v1.4.0", "v1.5.0a0", "v1.5.0"}
            ),
            "v1.4.0",
        )

    def test_build_release_notes(self) -> None:
        release: dict[str, Any] = {
            "tag_name": "v1.5.0",
            "prerelease": False,
            "body": (
                "* Add async client support by @contributor "
                "in https://github.com/owner/example_pkg/pull/102"
            ),
        }
        git_commits: dict[str, dict[str, Any]] = {
            "abcdef1234567": {
                "title": "Add async client support (#102)",
                "files": ["example_pkg/client.py"],
            },
            "1112223334445": {
                "title": "Fix timeout handling",
                "files": ["example_pkg/http.py"],
            },
        }
        notes = gen_mod.build_release_notes(
            release,
            "v1.4.0",
            git_commits,
            repo="owner/example_pkg",
            package="example_pkg",
            core_prefixes=("example_pkg/",),
        )
        self.assertIn("example_pkg", notes)
        self.assertIn("pip install example_pkg==1.5.0", notes)
        self.assertIn("https://pypi.org/project/example_pkg/1.5.0/", notes)
        self.assertIn(
            "**Full Changelog**: https://github.com/owner/example_pkg/compare/v1.4.0...v1.5.0",
            notes,
        )

    def test_detect_ecosystem(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Empty dir defaults to pypi
            self.assertEqual(gen_mod.detect_ecosystem(root), "pypi")

            # Node/npm package only
            (root / "package.json").write_text(
                '{"name": "@scope/pkg"}', encoding="utf-8"
            )
            self.assertEqual(gen_mod.detect_ecosystem(root), "npm")
            self.assertEqual(
                gen_mod.resolve_package_name("npm", "owner/repo", repo_root=root),
                "@scope/pkg",
            )

            # Python project with secondary package.json still detects pypi
            (root / "pyproject.toml").write_text(
                "[project]\nname='p'\n", encoding="utf-8"
            )
            self.assertEqual(gen_mod.detect_ecosystem(root), "pypi")

            # GitHub Action (action.yml + package.json like os-specific-runner) takes precedence
            (root / "action.yml").write_text("name: Runner\n", encoding="utf-8")
            self.assertEqual(gen_mod.detect_ecosystem(root), "github-action")

    def test_build_release_notes_github_action_and_npm_and_none(self) -> None:
        release: dict[str, Any] = {
            "tag_name": "v2026.11.30-beta.0",
            "prerelease": True,
            "body": "",
        }
        git_commits: dict[str, dict[str, Any]] = {
            "1112223334445": {
                "title": "feat: clarify supported platforms (#328)",
                "files": ["README.rst"],
            },
        }
        sha = "3a371b8dc557cb76fed81a03f12b58512a4d4455"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "action.yml").write_text(
                "name: os-specific-runner\n", encoding="utf-8"
            )
            (root / "package.json").write_text(
                '{"name": "os-specific-runner"}', encoding="utf-8"
            )

            action_notes = gen_mod.build_release_notes(
                release,
                "v2.5.0",
                git_commits,
                repo="carlkidcrypto/os-specific-runner",
                repo_root=root,
                commit_sha=sha,
            )
            self.assertIn("## Usage", action_notes)
            self.assertIn(
                "- uses: carlkidcrypto/os-specific-runner@v2026.11.30-beta.0",
                action_notes,
            )
            self.assertIn(
                f"- uses: carlkidcrypto/os-specific-runner@{sha} # v2026.11.30-beta.0",
                action_notes,
            )
            self.assertNotIn("pip install", action_notes)
            self.assertNotIn("pypi.org", action_notes)

        npm_notes = gen_mod.build_release_notes(
            release,
            "v2.5.0",
            git_commits,
            repo="carlkidcrypto/purpleair-matterbridge",
            package="purpleair-matterbridge",
            ecosystem="npm",
        )
        self.assertIn("npm install purpleair-matterbridge@2026.11.30-beta.0", npm_notes)
        self.assertIn(
            "https://www.npmjs.com/package/purpleair-matterbridge/v/2026.11.30-beta.0",
            npm_notes,
        )
        self.assertNotIn("pip install", npm_notes)

        none_notes = gen_mod.build_release_notes(
            release,
            "v2.5.0",
            git_commits,
            repo="carlkidcrypto/example",
            ecosystem="none",
        )
        self.assertNotIn("## Install / Upgrade", none_notes)
        self.assertNotIn("## Usage", none_notes)

        with self.assertRaises(ValueError):
            gen_mod.render_install_section(
                "invalid", "owner/repo", "v1.0.0", "pkg", "1.0.0"
            )

    def test_detect_and_render_multilang_ecosystem(self) -> None:
        self.assertEqual(gen_mod._to_semver("2026.12.19"), "2026.12.19")
        self.assertEqual(gen_mod._to_semver("2026.12.19a0"), "2026.12.19-alpha.0")
        self.assertEqual(gen_mod._to_semver("2026.12.19b1"), "2026.12.19-beta.1")
        self.assertEqual(gen_mod._to_semver("2026.12.19rc2"), "2026.12.19-rc.2")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "python").mkdir()
            (root / "python" / "pyproject.toml").write_text(
                '[project]\nname = "purpleair_api"\n', encoding="utf-8"
            )
            (root / "javascript").mkdir()
            (root / "javascript" / "package.json").write_text(
                '{"name": "purpleair-api"}', encoding="utf-8"
            )
            (root / "csharp").mkdir()
            (root / "csharp" / "PurpleAirAPI.csproj").write_text(
                "<Project><PropertyGroup><AssemblyName>PurpleAirAPI</AssemblyName></PropertyGroup></Project>",
                encoding="utf-8",
            )
            (root / "go").mkdir()
            (root / "go" / "go.mod").write_text(
                "module github.com/carlkidcrypto/purpleair_api/go\n\ngo 1.21\n",
                encoding="utf-8",
            )

            self.assertEqual(gen_mod.detect_ecosystem(root), "multi")
            release: dict[str, Any] = {
                "tag_name": "v2026.12.19b0",
                "prerelease": True,
                "body": "",
            }
            git_commits: dict[str, dict[str, Any]] = {
                "abcdef1234567": {
                    "title": "feat(api): add Groups parity (#606)",
                    "files": ["swig/src/PurpleAirReadAPI.cpp"],
                },
            }
            notes = gen_mod.build_release_notes(
                release,
                "v2026.11.26",
                git_commits,
                repo="carlkidcrypto/purpleair_api",
                repo_root=root,
            )
            self.assertIn("### Python (PyPI)", notes)
            self.assertIn("pip install purpleair_api==2026.12.19b0", notes)
            self.assertIn("### JavaScript / Node.js (npm)", notes)
            self.assertIn("npm install purpleair-api@2026.12.19-beta.0", notes)
            self.assertIn("### C# / .NET (NuGet)", notes)
            self.assertIn(
                "dotnet add package PurpleAirAPI --version 2026.12.19-beta.0", notes
            )
            self.assertIn("### Go", notes)
            self.assertIn(
                "go get github.com/carlkidcrypto/purpleair_api/go@v2026.12.19-beta.0",
                notes,
            )


if __name__ == "__main__":
    unittest.main()


def test_detect_multilang_targets_bindings_subdir_layout(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "ezsnmp-data-logger"\n', encoding="utf-8"
    )
    js_dir = tmp_path / "bindings" / "javascript"
    js_dir.mkdir(parents=True)
    (js_dir / "package.json").write_text(
        '{"name": "ezsnmp-data-logger"}\n', encoding="utf-8"
    )
    cs_dir = tmp_path / "bindings" / "csharp"
    cs_dir.mkdir(parents=True)
    (cs_dir / "EzSnmpDataLogger.csproj").write_text(
        "<Project><PropertyGroup><PackageId>EzSnmpDataLogger</PackageId></PropertyGroup></Project>\n",
        encoding="utf-8",
    )
    go_dir = tmp_path / "bindings" / "go"
    go_dir.mkdir(parents=True)
    (go_dir / "go.mod").write_text(
        "module github.com/carlkidcrypto/ezsnmp_data_logger/bindings/go\n",
        encoding="utf-8",
    )

    assert gen_mod.detect_ecosystem(tmp_path) == "multi"
    targets = gen_mod.detect_multilang_targets(
        tmp_path, repo="carlkidcrypto/ezsnmp_data_logger"
    )
    assert targets == {
        "pypi": "ezsnmp-data-logger",
        "npm": "ezsnmp-data-logger",
        "nuget": "EzSnmpDataLogger",
        "go": "github.com/carlkidcrypto/ezsnmp_data_logger/bindings/go",
    }
