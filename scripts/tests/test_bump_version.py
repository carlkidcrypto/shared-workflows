"""Unit tests for scripts/bump_version.py."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bump_version as mod


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=str(repo_dir), check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(repo_dir),
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"], cwd=str(repo_dir), check=True
    )


def test_version_validation_and_conversions():
    mod.validate_version("2026.12.10")
    mod.validate_version("2026.12.10a0")
    mod.validate_version("2026.12.10b1")
    mod.validate_version("2026.12.10rc2")
    mod.validate_version("2026.12.10.1")
    mod.validate_version("2026.12.10-beta.1")

    with pytest.raises(ValueError, match="leading zeroes"):
        mod.validate_version("2026.01.05")
    with pytest.raises(ValueError, match="Unsupported"):
        mod.validate_version("not-a-version")

    assert mod.to_semver("2026.12.10a0") == "2026.12.10-alpha.0"
    assert mod.to_semver("2026.12.10b1") == "2026.12.10-beta.1"
    assert mod.to_semver("2026.12.10rc2") == "2026.12.10-rc.2"
    assert mod.to_semver("2026.12.10.1") == "2026.12.10-1"
    assert mod.to_semver("2026.12.10") == "2026.12.10"

    assert mod.to_pep440("2026.12.10-alpha.0") == "2026.12.10a0"
    assert mod.to_pep440("2026.12.10-beta.1") == "2026.12.10b1"
    assert mod.to_pep440("2026.12.10-rc.2") == "2026.12.10rc2"
    assert mod.to_pep440("2026.12.10-1") == "2026.12.10.1"


def test_bump_multi_language_repo_and_respects_excludes(tmp_path: Path):
    _init_git_repo(tmp_path)
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "2026.11.27b0"\n', encoding="utf-8"
    )
    (tmp_path / "bindings" / "javascript").mkdir(parents=True)
    (tmp_path / "bindings" / "javascript" / "package.json").write_text(
        json.dumps({"name": "demo", "version": "2026.11.27-beta.0"}, indent=2) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "bindings" / "csharp").mkdir(parents=True)
    (tmp_path / "bindings" / "csharp" / "Demo.csproj").write_text(
        "<Project><PropertyGroup><Version>2026.11.27-beta.0</Version></PropertyGroup></Project>\n",
        encoding="utf-8",
    )
    (tmp_path / "sphinx_docs_build" / "source").mkdir(parents=True)
    (tmp_path / "sphinx_docs_build" / "source" / "conf.py").write_text(
        'release = "v2026.11.27b0"\n', encoding="utf-8"
    )
    # Excluded Matter spec file should NOT be modified
    (tmp_path / "matter_spec.py").write_text(
        'MATTER_SPEC = "2026.11.27b0"\n', encoding="utf-8"
    )
    (tmp_path / "CHANGELOG.md").write_text("## v2026.11.27b0\n", encoding="utf-8")
    (tmp_path / "release_tools").mkdir()
    (tmp_path / "release_tools" / "release_config.json").write_text(
        json.dumps(
            {
                "version_source": "pyproject.toml",
                "excludes": ["matter_spec.py"],
                "semver_files": [
                    "bindings/javascript/package.json",
                    "bindings/csharp/Demo.csproj",
                ],
                "extra_files": ["sphinx_docs_build/source/conf.py"],
            }
        ),
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(tmp_path), check=True)

    # Dry-run should report files without modifying them
    dry = mod.bump_repo_version(tmp_path, "2026.12.10", dry_run=True)
    assert set(dry["modified_files"]) == {
        "pyproject.toml",
        "bindings/javascript/package.json",
        "bindings/csharp/Demo.csproj",
        "sphinx_docs_build/source/conf.py",
    }
    assert "2026.11.27b0" in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")

    # Real run
    res = mod.bump_repo_version(tmp_path, "2026.12.10", dry_run=False)
    assert res["new_version"] == "2026.12.10"
    assert res["new_semver"] == "2026.12.10"
    assert 'version = "2026.12.10"' in (tmp_path / "pyproject.toml").read_text(
        encoding="utf-8"
    )
    assert '"version": "2026.12.10"' in (
        tmp_path / "bindings" / "javascript" / "package.json"
    ).read_text(encoding="utf-8")
    assert "<Version>2026.12.10</Version>" in (
        tmp_path / "bindings" / "csharp" / "Demo.csproj"
    ).read_text(encoding="utf-8")
    assert 'release = "v2026.12.10"' in (
        tmp_path / "sphinx_docs_build" / "source" / "conf.py"
    ).read_text(encoding="utf-8")
    # Excluded files untouched
    assert "2026.11.27b0" in (tmp_path / "matter_spec.py").read_text(encoding="utf-8")
    assert "v2026.11.27b0" in (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")


def test_bump_preserves_dep_pins_and_updates_cmake_and_msix(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=str(tmp_path), check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(tmp_path),
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"], cwd=str(tmp_path), check=True
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo_dl"\nversion = "2026.12.10b0"\ndependencies = [\n  "purpleair_api>=2026.12.10b0",\n]\n',
        encoding="utf-8",
    )
    (tmp_path / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.16)\nproject(demo_dl VERSION 2026.12.10 LANGUAGES CXX)\n",
        encoding="utf-8",
    )
    (tmp_path / "python_tests").mkdir()
    (tmp_path / "python_tests" / "test_desktop_packaging.py").write_text(
        'assert format_msix_version("2026.12.10b0") == "2026.12.10.0"\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(tmp_path), check=True)

    mod.bump_repo_version(tmp_path, "2026.12.16b0", dry_run=False)
    py_text = (tmp_path / "pyproject.toml").read_text(encoding="utf-8")
    assert 'version = "2026.12.16b0"' in py_text
    assert '"purpleair_api>=2026.12.10b0"' in py_text
    cmake_text = (tmp_path / "CMakeLists.txt").read_text(encoding="utf-8")
    assert "project(demo_dl VERSION 2026.12.16 LANGUAGES CXX)" in cmake_text
    msix_text = (tmp_path / "python_tests" / "test_desktop_packaging.py").read_text(
        encoding="utf-8"
    )
    assert 'assert format_msix_version("2026.12.16b0") == "2026.12.16.0"' in msix_text


def test_bump_stable_to_prerelease_keeps_cmake_msix_jsdoc_and_matter_numeric(
    tmp_path: Path,
) -> None:
    subprocess.run(["git", "init", "-q"], cwd=str(tmp_path), check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(tmp_path),
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"], cwd=str(tmp_path), check=True
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "2026.12.20"\n',
        encoding="utf-8",
    )
    (tmp_path / "CMakeLists.txt").write_text(
        'cmake_minimum_required(VERSION 3.16)\nproject(demo VERSION 2026.12.20 LANGUAGES CXX)\nset(DEMO_VERSION_STRING "2026.12.20")\n',
        encoding="utf-8",
    )
    (tmp_path / "python_tests").mkdir()
    (tmp_path / "python_tests" / "test_desktop_packaging.py").write_text(
        'assert format_msix_version("2026.12.20") == "2026.12.20.0"\n'
        'render(version="2026.12.20.0")\n',
        encoding="utf-8",
    )
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "purpleair-endpoint.ts").write_text(
        "// Example: 2026.12.20 or 2026.12.20-beta.0\n",
        encoding="utf-8",
    )
    (tmp_path / "vitest").mkdir()
    (tmp_path / "vitest" / "purpleair-endpoint.test.ts").write_text(
        'expect(parse("2026.12.20")).toBe(20261220);\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(tmp_path), check=True)

    mod.bump_repo_version(tmp_path, "2026.12.29a0", dry_run=False)

    cmake_text = (tmp_path / "CMakeLists.txt").read_text(encoding="utf-8")
    assert "project(demo VERSION 2026.12.29 LANGUAGES CXX)" in cmake_text
    assert 'set(DEMO_VERSION_STRING "2026.12.29a0")' in cmake_text

    msix_text = (tmp_path / "python_tests" / "test_desktop_packaging.py").read_text(
        encoding="utf-8"
    )
    assert 'assert format_msix_version("2026.12.29a0") == "2026.12.29.0"' in msix_text
    assert 'render(version="2026.12.29.0")' in msix_text

    jsdoc_text = (tmp_path / "src" / "purpleair-endpoint.ts").read_text(
        encoding="utf-8"
    )
    assert "2026.12.20-beta.0" in jsdoc_text
    assert "-alpha.0-beta.0" not in jsdoc_text

    vitest_text = (tmp_path / "vitest" / "purpleair-endpoint.test.ts").read_text(
        encoding="utf-8"
    )
    assert 'expect(parse("2026.12.29a0")).toBe(20261229);' in vitest_text
