#!/usr/bin/env python3
"""Validate common repository CI, Codecov, SonarCloud, and Dependabot configs.

Designed for zero-dependency execution (Python 3 stdlib only) across all
carlkidcrypto repositories, replacing per-repo duplicated config tests.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

SHORT_SHA_RE = re.compile(r"uses:\s*[^#\s]+@[0-9a-f]{7,39}(?:\s|$)")
FULL_SHA_LINE_RE = re.compile(r"uses:\s*([^\s#]+)@([0-9a-f]{40})(?:\s|$)")
ACTION_USES_RE = re.compile(r"uses:\s*([^\s#@]+)@([^\s#]+)")


def validate_codecov_yaml(repo_root: Path, required: bool = False) -> List[str]:
    """Validate root codecov.yml structure when present or required."""
    codecov_file = repo_root / "codecov.yml"
    if not codecov_file.is_file():
        return ["codecov.yml must exist at repo root"] if required else []

    content = codecov_file.read_text(encoding="utf-8")
    errors: List[str] = []
    if "coverage:" not in content:
        errors.append("codecov.yml must define top-level 'coverage:'")
    if "component_management:" in content and "component_id:" not in content:
        errors.append(
            "codecov.yml defines 'component_management:' without any 'component_id:'"
        )
    if "flag_management:" in content and "name:" not in content:
        errors.append("codecov.yml defines 'flag_management:' without any 'name:'")
    return errors


def validate_sonarcloud_properties(
    repo_root: Path, required: bool = False
) -> List[str]:
    """Validate root .sonarcloud.properties exclusions when present or required."""
    sonar_file = repo_root / ".sonarcloud.properties"
    if not sonar_file.is_file():
        return [".sonarcloud.properties must exist at repo root"] if required else []

    content = sonar_file.read_text(encoding="utf-8")
    errors: List[str] = []
    if "sonar.exclusions" not in content:
        errors.append(".sonarcloud.properties must define 'sonar.exclusions'")
    if "sonar.cpd.exclusions" not in content:
        errors.append(".sonarcloud.properties must define 'sonar.cpd.exclusions'")
    if "docs/**" not in content and "_build/**" not in content:
        errors.append(
            ".sonarcloud.properties must exclude generated docs ('docs/**' or '_build/**')"
        )
    return errors


def validate_dependabot_yml(repo_root: Path, required: bool = False) -> List[str]:
    """Validate .github/dependabot.yml when present or required."""
    dep_file = repo_root / ".github" / "dependabot.yml"
    if not dep_file.is_file():
        return [".github/dependabot.yml must exist"] if required else []

    content = dep_file.read_text(encoding="utf-8")
    errors: List[str] = []
    if "github-actions" not in content:
        errors.append(".github/dependabot.yml must include 'github-actions' ecosystem")
    if "commit-message:" in content and "chore(deps)" not in content:
        errors.append(
            ".github/dependabot.yml commit-message must standardize prefix 'chore(deps)'"
        )
    return errors


def _has_full_sha_pin(content: str, action_prefix: str) -> bool:
    """Return True if every `uses:` for `action_prefix` uses a 40-char hex SHA."""
    matches = [
        ref
        for name, ref in ACTION_USES_RE.findall(content)
        if name == action_prefix or name.startswith(f"{action_prefix}/")
    ]
    return bool(matches) and all(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in matches)


def validate_workflows(repo_root: Path, required: bool = False) -> List[str]:
    """Validate GitHub Actions workflows for SHA pinning and Codecov standards."""
    wf_dir = repo_root / ".github" / "workflows"
    if not wf_dir.is_dir():
        return [".github/workflows directory must exist"] if required else []

    errors: List[str] = []
    yml_files = sorted(
        p
        for p in wf_dir.iterdir()
        if p.is_file()
        and p.suffix in {".yml", ".yaml"}
        and not p.name.endswith((".lock.yml", ".lock.yaml"))
        and p.name != "agentics-maintenance.yml"
    )
    for wf_path in yml_files:
        content = wf_path.read_text(encoding="utf-8")
        if SHORT_SHA_RE.search(content):
            errors.append(
                f"{wf_path.name}: shortened commit SHA detected; use full 40-char SHA"
            )
        if "codecov/codecov-action" in content:
            if not _has_full_sha_pin(content, "codecov/codecov-action"):
                errors.append(
                    f"{wf_path.name}: codecov/codecov-action must be pinned to a full 40-char SHA"
                )
            if "CODECOV_TOKEN" not in content:
                errors.append(
                    f"{wf_path.name}: codecov/codecov-action must pass secrets.CODECOV_TOKEN"
                )
            if "fail_ci_if_error: false" not in content:
                errors.append(
                    f"{wf_path.name}: codecov/codecov-action must set 'fail_ci_if_error: false'"
                )
        if "tj-actions/changed-files" in content:
            if not _has_full_sha_pin(content, "tj-actions/changed-files"):
                errors.append(
                    f"{wf_path.name}: tj-actions/changed-files must be pinned to a full 40-char SHA"
                )
    return errors


def validate_repo(
    repo_root: Path,
    require_codecov: bool = False,
    require_sonar: bool = False,
    require_dependabot: bool = False,
    require_workflows: bool = False,
) -> Dict[str, object]:
    """Run all repository config checks and return structured results."""
    errors: List[str] = []
    errors.extend(validate_codecov_yaml(repo_root, required=require_codecov))
    errors.extend(validate_sonarcloud_properties(repo_root, required=require_sonar))
    errors.extend(validate_dependabot_yml(repo_root, required=require_dependabot))
    errors.extend(validate_workflows(repo_root, required=require_workflows))
    return {
        "repo_root": str(repo_root),
        "passed": len(errors) == 0,
        "errors": errors,
    }


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Validate Codecov, SonarCloud, Dependabot, and GitHub Actions config standards."
    )
    parser.add_argument(
        "--repo-root",
        default=".",
        help="Path to repository root (default: current directory).",
    )
    parser.add_argument("--require-codecov", action="store_true")
    parser.add_argument("--require-sonar", action="store_true")
    parser.add_argument("--require-dependabot", action="store_true")
    parser.add_argument("--require-workflows", action="store_true")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    result = validate_repo(
        Path(args.repo_root).resolve(),
        require_codecov=args.require_codecov,
        require_sonar=args.require_sonar,
        require_dependabot=args.require_dependabot,
        require_workflows=args.require_workflows,
    )
    if args.json_output:
        print(json.dumps(result, indent=2))
    elif result["passed"]:
        print(f"Repository config validation passed ({result['repo_root']}).")
    else:
        for err in result["errors"]:  # type: ignore[union-attr]
            print(f"ERROR: {err}", file=sys.stderr)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
