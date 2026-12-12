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
