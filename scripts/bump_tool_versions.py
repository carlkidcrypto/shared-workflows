#!/usr/bin/env python3
"""Bump reusable workflow tool defaults (yamllint, actionlint, gh-aw) and shared/*.md pins."""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional


def fetch_json(url: str) -> Dict[str, object]:
    """Fetch JSON from a public HTTPS endpoint."""
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "shared-workflows-bot"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def latest_yamllint_version() -> str:
    """Return latest published yamllint version on PyPI."""
    data = fetch_json("https://pypi.org/pypi/yamllint/json")
    return str(data["info"]["version"])  # type: ignore[index]


def latest_github_release_tag(repo: str) -> str:
    """Return latest GitHub release tag_name for `owner/repo`."""
    data = fetch_json(f"https://api.github.com/repos/{repo}/releases/latest")
    return str(data["tag_name"])


def _replace_and_write(path: Path, pattern: re.Pattern[str], repl: str) -> bool:
    if not path.is_file():
        return False
    original = path.read_text(encoding="utf-8")
    updated = pattern.sub(repl, original)
    if updated != original:
        path.write_text(updated, encoding="utf-8")
        return True
    return False


def bump_repo_tools(
    repo_root: Path,
    yamllint_ver: Optional[str] = None,
    actionlint_tag: Optional[str] = None,
    gh_aw_tag: Optional[str] = None,
) -> List[str]:
    """Update workflow defaults, actionlint-version.txt, and shared/*.md tool refs."""
    changed: List[str] = []
    wf_dir = repo_root / ".github" / "workflows"
    reusable_verify = wf_dir / "reusable_verify_syntax.yml"
    verify_syntax = wf_dir / "verify_syntax.yml"
    bump_consumer = wf_dir / "bump_consumer_shared_workflows.yml"
    actionlint_txt = repo_root / "tools" / "actionlint-version.txt"

    if yamllint_ver:
        if _replace_and_write(
            reusable_verify,
            re.compile(r"(yamllint-version:[\s\S]*?default:\s*')[^']+(')"),
            rf"\g<1>{yamllint_ver}\g<2>",
        ):
            changed.append(str(reusable_verify.relative_to(repo_root)))
        if _replace_and_write(
            verify_syntax,
            re.compile(r"(yamllint==)[0-9A-Za-z._-]+"),
            rf"\g<1>{yamllint_ver}",
        ):
            changed.append(str(verify_syntax.relative_to(repo_root)))

    if actionlint_tag:
        if _replace_and_write(
            reusable_verify,
            re.compile(r"(actionlint-version:[\s\S]*?default:\s*')[^']+(')"),
            rf"\g<1>{actionlint_tag}\g<2>",
        ):
            changed.append(str(reusable_verify.relative_to(repo_root)))
        if _replace_and_write(
            verify_syntax,
            re.compile(
                r"(uses:\s*\./actions/setup-actionlint[\s\S]*?version:\s*)[^\s#]+"
            ),
            rf"\g<1>{actionlint_tag}",
        ):
            changed.append(str(verify_syntax.relative_to(repo_root)))
        if actionlint_txt.is_file():
            cur = actionlint_txt.read_text(encoding="utf-8").strip()
            if cur != actionlint_tag:
                actionlint_txt.write_text(f"{actionlint_tag}\n", encoding="utf-8")
                changed.append(str(actionlint_txt.relative_to(repo_root)))

    if gh_aw_tag:
        if _replace_and_write(
            reusable_verify,
            re.compile(r"(gh-aw-version:[\s\S]*?default:\s*')[^']+(')"),
            rf"\g<1>{gh_aw_tag}\g<2>",
        ):
            changed.append(str(reusable_verify.relative_to(repo_root)))
        if _replace_and_write(
            bump_consumer,
            re.compile(
                r"(uses:\s*github/gh-aw-actions/setup-cli@[^\n]+\n\s+with:\n\s+version:\s*)[^\s#]+"
            ),
            rf"\g<1>{gh_aw_tag}",
        ):
            changed.append(str(bump_consumer.relative_to(repo_root)))

    shared_dir = repo_root / "shared"
    if shared_dir.is_dir():
        for md_file in sorted(shared_dir.glob("*.md")):
            if gh_aw_tag and _replace_and_write(
                md_file,
                re.compile(
                    r"(gh-aw-version:\s*['\"]?)v?[0-9]+\.[0-9]+\.[0-9]+(['\"]?)"
                ),
                rf"\g<1>{gh_aw_tag}\g<2>",
            ):
                changed.append(str(md_file.relative_to(repo_root)))

    return sorted(set(changed))


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Bump yamllint, actionlint, and gh-aw versions across shared-workflows."
    )
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--yamllint", default=None)
    parser.add_argument("--actionlint", default=None)
    parser.add_argument("--gh-aw", default=None)
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    yl = args.yamllint or latest_yamllint_version()
    al = args.actionlint or latest_github_release_tag("rhysd/actionlint")
    aw = args.gh_aw or latest_github_release_tag("github/gh-aw")
    changed = bump_repo_tools(Path(args.repo_root).resolve(), yl, al, aw)
    if changed:
        print(f"Updated ({yl}, {al}, {aw}): {', '.join(changed)}")
    else:
        print(f"Already up to date ({yl}, {al}, {aw}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
