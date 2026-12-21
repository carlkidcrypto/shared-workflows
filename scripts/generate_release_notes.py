#!/usr/bin/env python3
"""Generate and update GitHub release notes for a repository.

This script automates the generation of high-signal, human-readable release
notes for tagged releases.

It deterministically:
1. Identifies release context (tag, prerelease status, PyPI version).
2. Resolves the appropriate base tag according to semantic priority rules.
3. Extracts and categorizes commit history and pull request references into
   standard themes based on file paths and conventional prefixes.
4. Generates a formatted release note matching the standard template.
5. Optionally patches the GitHub release via the GitHub CLI (gh).

Usage:
    # Process a single release tag (dry-run):
    python3 scripts/generate_release_notes.py --repo owner/pkg --tag v1.5.0

    # Process and publish a single release tag:
    python3 scripts/generate_release_notes.py --repo owner/pkg --tag v1.5.0 --publish
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path.cwd()
DEFAULT_REPO = os.environ.get("GITHUB_REPOSITORY", "")
DEFAULT_PACKAGE = DEFAULT_REPO.split("/")[-1] if DEFAULT_REPO else ""
SUPPORTED_ECOSYSTEMS = ("auto", "github-action", "multi", "npm", "pypi", "none")

# Standard theme categories in priority display order
THEME_CATEGORIES = [
    "Features / Enhancements",
    "Bug Fixes",
    "API / Core Library",
    "Tests",
    "Packaging",
    "CI / Workflows",
    "Documentation",
    "Dependencies",
    "Chores / Misc",
]


def run_cmd(
    cmd: list[str],
    cwd: Path | None = None,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> str:
    """Run a subprocess command and return stdout."""
    effective_env = os.environ.copy()
    if env:
        effective_env.update(env)
    if "/opt/homebrew/bin" not in effective_env.get("PATH", ""):
        effective_env["PATH"] = f"/opt/homebrew/bin:{effective_env.get('PATH', '')}"

    res = subprocess.run(
        cmd,
        cwd=cwd or REPO_ROOT,
        capture_output=True,
        text=True,
        env=effective_env,
    )
    if check and res.returncode != 0:
        raise RuntimeError(
            f"Command failed (exit {res.returncode}): {' '.join(cmd)}\nStderr: {res.stderr}"
        )
    return res.stdout.strip()


def ensure_git_tags(repo_root: Path = REPO_ROOT) -> None:
    """Ensure git tags are fetched, handling shallow repositories gracefully."""
    try:
        is_shallow = run_cmd(
            ["git", "rev-parse", "--is-shallow-repository"],
            cwd=repo_root,
            check=False,
        )
        if is_shallow.strip() == "true":
            run_cmd(
                ["git", "fetch", "--tags", "--unshallow"],
                cwd=repo_root,
                check=False,
            )
        else:
            run_cmd(["git", "fetch", "--tags"], cwd=repo_root, check=False)
    except Exception as exc:
        print(f"Warning: git tag fetch failed: {exc}", file=sys.stderr)


def get_git_tags(repo_root: Path = REPO_ROOT) -> set[str]:
    """Return all git tags present in the local repository."""
    out = run_cmd(["git", "tag"], cwd=repo_root, check=False)
    if not out:
        return set()
    return set(out.splitlines())


def get_all_releases(repo: str = DEFAULT_REPO) -> list[dict[str, Any]]:
    """Fetch all releases from GitHub API via gh cli in chronological order (oldest first)."""
    raw = run_cmd(
        [
            "gh",
            "api",
            f"/repos/{repo}/releases?per_page=100",
            "--paginate",
        ]
    )
    if not raw:
        return []
    releases = json.loads(raw)
    releases.sort(key=lambda r: r.get("created_at") or r.get("published_at") or "")
    return releases


def clean_title(title: str) -> str:
    """Clean PR and commit titles, removing PR numbers and release noise."""
    t = title.strip()
    by_idx = t.lower().find(" by @")
    if by_idx != -1:
        t = t[:by_idx].rstrip()
    while t.endswith(")"):
        open_idx = t.rfind("(")
        if open_idx == -1:
            break
        inner = t[open_idx + 1 : -1].strip()
        if inner.startswith("#") and inner[1:].isdigit():
            t = t[:open_idx].rstrip()
        else:
            break
    parts = [
        tok for tok in t.split(" ") if not (tok.startswith("#") and tok[1:].isdigit())
    ]
    t = " ".join(parts).strip()
    t = re.sub(
        r"^[\U00010000-\U0010ffff\u2600-\u27bf\u2b50\ufe0f\s]+",
        "",
        t,
    ).strip()
    return t


def rewrite_to_natural_language(title: str) -> str:
    """Rewrite terse commit messages to natural language with active verbs."""
    t = clean_title(title)

    # Detect conventional prefix like feat(scope): or fix:
    prefix_match = re.match(
        r"^(feat|fix|docs|test|tests|chore|ci|refactor|style|build|perf)(?:\([\w-]+\))?:\s*",
        t,
        flags=re.IGNORECASE,
    )
    prefix = prefix_match.group(1).lower() if prefix_match else ""

    # Detect bracket tag like [docs], [coverage-autofix]
    bracket_match = re.match(r"^\[([\w-]+)\]\s*", t)
    bracket_tag = bracket_match.group(1).lower() if bracket_match else ""

    t = re.sub(r"^\[[\w-]+\]\s*", "", t)
    t = re.sub(
        r"^(feat|fix|docs|test|tests|chore|ci|refactor|style|build|perf)(?:\([\w-]+\))?:\s*",
        "",
        t,
        flags=re.IGNORECASE,
    )
    t = t.strip()
    if not t:
        return title

    # Ensure capitalized
    t = t[0].upper() + t[1:]

    # Conjugate leading verb to 3rd person singular active
    verb_replacements: list[tuple[str, str]] = [
        (r"^(?:Add|Added)\b", "Adds"),
        (r"^(?:Fix|Fixed)\b", "Fixes"),
        (r"^(?:Update|Updated)\b", "Updates"),
        (r"^(?:Improve|Improved)\b", "Improves"),
        (r"^(?:Remove|Removed)\b", "Removes"),
        (r"^(?:Allow|Allowed)\b", "Allows"),
        (r"^(?:Support|Supported)\b", "Supports"),
        (r"^(?:Ensure|Ensured)\b", "Ensures"),
        (r"^(?:Refactor|Refactored)\b", "Refactors"),
        (r"^(?:Resolve|Resolved)\b", "Resolves"),
        (r"^(?:Prevent|Prevented)\b", "Prevents"),
        (r"^(?:Enable|Enabled)\b", "Enables"),
        (r"^(?:Disable|Disabled)\b", "Disables"),
        (r"^(?:Bump|Bumped)\b", "Bumps"),
        (r"^(?:Upgrade|Upgraded)\b", "Upgrades"),
        (r"^(?:Move|Moved)\b", "Moves"),
        (r"^(?:Clean|Cleaned)\b", "Cleans"),
        (r"^(?:Serialize|Serialized)\b", "Serializes"),
        (r"^(?:Handle|Handled)\b", "Handles"),
        (r"^(?:Align|Aligned)\b", "Aligns"),
        (r"^(?:Scope|Scoped)\b", "Scopes"),
        (r"^(?:Split|Splitted)\b", "Splits"),
        (r"^(?:Drop|Dropped)\b", "Drops"),
        (r"^(?:Harden|Hardened)\b", "Hardens"),
        (r"^(?:Correct|Corrected)\b", "Corrects"),
        (r"^(?:Introduce|Introduced)\b", "Introduces"),
        (r"^(?:Include|Included)\b", "Includes"),
        (r"^(?:Switch|Switched)\b", "Switches"),
        (r"^(?:Standardize|Standardized)\b", "Standardizes"),
        (r"^(?:Migrate|Migrated)\b", "Migrates"),
        (r"^(?:Optimize|Optimized)\b", "Optimizes"),
        (r"^(?:Configure|Configured)\b", "Configures"),
        (r"^(?:Adopt|Adopted)\b", "Adopts"),
    ]
    conjugated = False
    for pattern, replacement in verb_replacements:
        if re.search(pattern, t):
            t = re.sub(pattern, replacement, t)
            conjugated = True
            break

    # If no leading verb was matched, infer active verb from commit prefix/tag
    if not conjugated:
        known_active = (
            "Adds",
            "Fixes",
            "Updates",
            "Improves",
            "Removes",
            "Allows",
            "Supports",
            "Ensures",
            "Refactors",
            "Resolves",
            "Prevents",
            "Enables",
            "Disables",
            "Bumps",
            "Upgrades",
            "Moves",
            "Cleans",
            "Serializes",
            "Handles",
            "Aligns",
            "Scopes",
            "Splits",
            "Drops",
            "Hardens",
            "Corrects",
            "Introduces",
            "Includes",
            "Switches",
            "Standardizes",
            "Migrates",
            "Optimizes",
            "Configures",
            "Adopts",
        )
        if not any(t.startswith(f"{v} ") for v in known_active):
            first_char_lower = t[0].lower() + t[1:]
            if prefix == "fix":
                t = f"Fixes {first_char_lower}"
            elif prefix == "feat":
                t = f"Adds {first_char_lower}"
            elif prefix in ("docs",) or bracket_tag == "docs":
                t = f"Updates {first_char_lower}"
            elif prefix in ("test", "tests"):
                t = f"Adds {first_char_lower}"

    return t


def categorize_item(
    title: str,
    files: list[str],
    core_prefixes: tuple[str, ...] = ("src/",),
) -> str:
    """Categorize an item into one of the 9 standard themes."""
    title_lower = title.lower()

    # 1. Dependencies
    if (
        any(
            title_lower.startswith(p)
            for p in ["bump", "chore(deps)", "deps:", "chore(deps-dev)"]
        )
        or "dependabot" in title_lower
    ):
        return "Dependencies"
    if files and all(
        f
        in (
            "requirements.txt",
            "tests/requirements.txt",
        )
        for f in files
    ):
        return "Dependencies"

    # 2. CI / Workflows (priority over docs so .github/workflows/*.md isn't marked doc)
    if files and all(f.startswith(".github/") for f in files):
        return "CI / Workflows"
    if any(
        title_lower.startswith(p)
        for p in ["ci", "workflow", "workflows", "action", "actions"]
    ):
        return "CI / Workflows"

    # 3. Documentation
    if files and all(
        (f.startswith(("docs/", "sphinx_docs_build/")) or f.endswith((".rst", ".md")))
        and not f.startswith(".github/")
        for f in files
    ):
        return "Documentation"
    if any(title_lower.startswith(p) for p in ["docs", "doc:"]):
        return "Documentation"

    # 4. Tests
    if files and all(f.startswith("tests/") for f in files):
        return "Tests"
    if any(title_lower.startswith(p) for p in ["test", "tests"]):
        return "Tests"

    # 5. Packaging
    if (
        files
        and any(
            f
            in (
                "setup.py",
                "setup.cfg",
                "pyproject.toml",
                "requirements.txt",
            )
            for f in files
        )
        and not any(f.startswith(core_prefixes) for f in files)
    ):
        return "Packaging"
    if any(
        title_lower.startswith(p)
        for p in [
            "packaging",
            "wheel",
            "pypi",
        ]
    ):
        return "Packaging"

    # 6. Core Library / Bug Fixes / Features
    touches_core = any(f.startswith(core_prefixes) for f in files)
    is_bug = any(
        w in title_lower
        for w in [
            "fix",
            "bug",
            "patch",
            "error",
            "leak",
            "crash",
            "regression",
            "resolve",
            "prevent",
        ]
    )
    is_feat = any(
        w in title_lower
        for w in [
            "feat",
            "add",
            "support",
            "implement",
            "new",
            "allow",
            "introduce",
            "option",
        ]
    )

    if touches_core:
        if is_bug:
            return "Bug Fixes"
        elif is_feat:
            return "Features / Enhancements"
        return "API / Core Library"

    if is_bug:
        return "Bug Fixes"
    if is_feat:
        return "Features / Enhancements"

    return "Chores / Misc"


def parse_semver(tag: str) -> tuple[int, int, int, int, str] | None:
    """Parse a version tag into (major, minor, patch, is_stable, prerelease_suffix)."""
    raw = tag[1:] if tag.startswith("v") else tag
    if not raw or not raw[0].isdigit():
        return None
    nums: list[int] = []
    pos = 0
    n = len(raw)
    while len(nums) < 3 and pos < n and raw[pos].isdigit():
        start = pos
        while pos < n and raw[pos].isdigit():
            pos += 1
        nums.append(int(raw[start:pos]))
        if (
            pos < n
            and raw[pos] == "."
            and len(nums) < 3
            and pos + 1 < n
            and raw[pos + 1].isdigit()
        ):
            pos += 1
        else:
            break
    suffix = raw[pos:].lstrip(".-")
    if suffix and any(
        ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"
        for ch in suffix
    ):
        return None
    major = nums[0]
    minor = nums[1] if len(nums) > 1 else 0
    patch = nums[2] if len(nums) > 2 else 0
    is_stable = 1 if not suffix else 0
    return (major, minor, patch, is_stable, suffix)


def determine_base_tag(
    current_release: dict[str, Any],
    all_chronological_releases: list[dict[str, Any]],
    git_tags: set[str],
) -> str:
    """Determine the base tag according to the priority rules in auto_release_notes.md."""
    body = current_release.get("body") or ""

    # Priority 1: Explicit override marker
    override_match = re.search(r"<!--\s*BASE_TAG:\s*([^\s]+)\s*-->", body)
    if override_match:
        base = override_match.group(1).strip()
        print(f"Selected base for {current_release['tag_name']}: {base}")
        return base

    current_tag = current_release["tag_name"]
    is_prerelease = current_release.get("prerelease", False)

    # Find position of current release in chronological list
    idx = -1
    for i, r in enumerate(all_chronological_releases):
        if r["tag_name"] == current_tag:
            idx = i
            break

    if idx > 0:
        earlier_releases = all_chronological_releases[:idx]
        if not is_prerelease:
            # Priority 2: Most recent earlier stable release by publish date
            for r in reversed(earlier_releases):
                if not r.get("prerelease", False) and r["tag_name"] != current_tag:
                    base = r["tag_name"]
                    print(f"Selected base for {current_tag}: {base}")
                    return base
        else:
            # Priority 3: Most recent earlier release (stable or prerelease)
            for r in reversed(earlier_releases):
                if r["tag_name"] != current_tag:
                    base = r["tag_name"]
                    print(f"Selected base for {current_tag}: {base}")
                    return base

    # Priority 4: Semver sorting fallback from git tags
    current_semver = parse_semver(current_tag)
    if current_semver:
        lower_tags: list[tuple[tuple[int, int, int, int, str], str]] = []
        for t in git_tags:
            if t == current_tag:
                continue
            sv = parse_semver(t)
            if sv and sv < current_semver:
                lower_tags.append((sv, t))
        if lower_tags:
            lower_tags.sort()
            base = lower_tags[-1][1]
            print(f"Selected base for {current_tag}: {base}")
            return base

    # Priority 5: Final fallback root commit
    root_commit = run_cmd(["git", "rev-list", "--max-parents=0", "HEAD"]).splitlines()[
        0
    ]
    print(f"Selected base for {current_tag}: {root_commit}")
    return root_commit


def get_git_commits_in_range(
    base: str, current: str, repo_root: Path = REPO_ROOT
) -> dict[str, dict[str, Any]]:
    """Run a single batched git command to retrieve commit hashes, titles, and touched files."""
    try:
        raw = run_cmd(
            [
                "git",
                "log",
                f"{base}..{current}",
                "--name-only",
                "--format=COMMIT:%H%x09%s",
            ],
            cwd=repo_root,
        )
    except Exception as exc:
        print(f"Warning: git log {base}..{current} failed: {exc}", file=sys.stderr)
        return {}

    commits: dict[str, dict[str, Any]] = {}
    current_commit: str | None = None

    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("COMMIT:"):
            parts = line[len("COMMIT:") :].split("\t", 1)
            commit_hash = parts[0]
            title = parts[1] if len(parts) > 1 else ""
            current_commit = commit_hash
            commits[current_commit] = {"title": title, "files": []}
        elif current_commit:
            commits[current_commit]["files"].append(line)

    return commits


def parse_existing_prs(
    raw_body: str,
    git_commits: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[str]]:
    """Extract PRs mentioned in previous release notes."""
    prs: list[dict[str, Any]] = []
    seen: set[str] = set()

    for line in raw_body.splitlines():
        line = line.strip()
        if not line.startswith("*"):
            continue
        marker = " in https://github.com/"
        marker_idx = line.find(marker)
        if marker_idx == -1:
            continue
        url_tail = line[marker_idx + len(marker) :].split()[0]
        url_parts = url_tail.split("/")
        if len(url_parts) < 4 or url_parts[2] != "pull" or not url_parts[3].isdigit():
            continue
        pr_num = url_parts[3]
        prefix = line[1:marker_idx].strip()
        by_idx = prefix.rfind(" by @")
        if by_idx == -1:
            continue
        title = prefix[:by_idx].strip()
        if not title:
            continue
        if pr_num not in seen:
            seen.add(pr_num)
            matched_files: list[str] = []
            for _, cdata in git_commits.items():
                if f"(#{pr_num})" in cdata["title"] or f"#{pr_num}" in cdata["title"]:
                    matched_files.extend(cdata["files"])
            prs.append(
                {
                    "title": title,
                    "pr": pr_num,
                    "files": list(set(matched_files)),
                }
            )

    return prs, seen


def synthesize_summary(
    categories: dict[str, list[str]],
    is_prerelease: bool,
    additional_context: str = "",
    package: str = DEFAULT_PACKAGE,
) -> str:
    """Synthesize a 1-2 sentence human-readable executive summary."""
    highlights: list[str] = []
    if categories["Features / Enhancements"]:
        highlights.append("features and enhancements")
    if categories["Bug Fixes"]:
        highlights.append("bug fixes")
    if categories["API / Core Library"]:
        highlights.append("core API client improvements")
    if categories["Packaging"]:
        highlights.append("packaging and build infrastructure")
    if categories["Tests"]:
        highlights.append("test coverage expansion")
    if categories["Documentation"]:
        highlights.append("documentation updates")
    if categories["Dependencies"] or categories["CI / Workflows"]:
        highlights.append("routine CI and dependency maintenance")

    if not highlights:
        highlights = ["maintenance updates and stability improvements"]

    if len(highlights) == 1:
        hl_str = highlights[0]
    elif len(highlights) == 2:
        hl_str = f"{highlights[0]} and {highlights[1]}"
    else:
        hl_str = f"{', '.join(highlights[:-1])}, and {highlights[-1]}"

    release_type = "prerelease" if is_prerelease else "release"
    pkg_label = f"the {package} package" if package else "this repository"
    summary = f"This {release_type} focuses on {hl_str} across {pkg_label}."
    if additional_context:
        summary = f"{summary} {additional_context.strip()}"
    return summary


def _to_semver(version: str) -> str:
    """Convert PEP 440 prerelease versions (aN/bN/rcN) to SemVer 2.0.0."""
    m = re.match(r"^(\d+(?:\.\d+)*)(a|b|rc)(\d+)$", version)
    if not m:
        return version
    base, pre, num = m.groups()
    mapping = {"a": "alpha", "b": "beta", "rc": "rc"}
    return f"{base}-{mapping[pre]}.{num}"


def _read_json_name(path: Path) -> str:
    """Return the 'name' field from a JSON manifest if present."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        name = data.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    except (OSError, ValueError):
        pass
    return ""


def _read_pyproject_name(path: Path) -> str:
    """Extract [project] name from a pyproject.toml file without external deps."""
    try:
        text = path.read_text(encoding="utf-8")
        in_project = False
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("["):
                in_project = stripped == "[project]"
                continue
            if in_project:
                m = re.match(r'^name\s*=\s*["\']([^"\']+)["\']', stripped)
                if m:
                    return m.group(1).strip()
    except OSError:
        pass
    return ""


def _read_csproj_package_id(path: Path) -> str:
    """Extract <PackageId> or <AssemblyName> (fallback: file stem) from a .csproj."""
    try:
        text = path.read_text(encoding="utf-8")
        for tag in ("PackageId", "AssemblyName"):
            m = re.search(rf"<{tag}>\s*([^<\s]+)\s*</{tag}>", text)
            if m:
                return m.group(1).strip()
    except OSError:
        pass
    return path.stem


def _read_go_module(path: Path) -> str:
    """Extract the module path from a go.mod file."""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*module\s+(\S+)", line)
            if m:
                return m.group(1).strip()
    except OSError:
        pass
    return ""


def detect_multilang_targets(
    repo_root: Path = REPO_ROOT,
    repo: str = DEFAULT_REPO,
    package: str = "",
) -> dict[str, str]:
    """Detect language distribution manifests in a multi-language repository.

    Returns a mapping of target key (``pypi``, ``npm``, ``nuget``, ``go``) to
    its resolved package/module identifier. Root ``package.json`` is ignored
    here so Python repos with root JS dev tooling (e.g. Prettier) stay ``pypi``.
    """
    targets: dict[str, str] = {}

    # Python (PyPI)
    for py_manifest in (
        repo_root / "python" / "pyproject.toml",
        repo_root / "pyproject.toml",
    ):
        if py_manifest.is_file():
            targets["pypi"] = (
                package
                or _read_pyproject_name(py_manifest)
                or (repo.split("/")[-1] if repo else DEFAULT_PACKAGE)
            )
            break
    if "pypi" not in targets and (
        (repo_root / "setup.cfg").is_file() or (repo_root / "setup.py").is_file()
    ):
        targets["pypi"] = package or (repo.split("/")[-1] if repo else DEFAULT_PACKAGE)

    # JavaScript / Node.js (npm) — dedicated javascript/ or bindings/javascript/ directory
    for js_pkg in (
        repo_root / "javascript" / "package.json",
        repo_root / "bindings" / "javascript" / "package.json",
    ):
        if js_pkg.is_file():
            npm_name = _read_json_name(js_pkg)
            if npm_name:
                targets["npm"] = npm_name
            break

    # C# / .NET (NuGet) — top-level *.csproj inside csharp/ or bindings/csharp/
    for csharp_dir in (
        repo_root / "csharp",
        repo_root / "bindings" / "csharp",
    ):
        if csharp_dir.is_dir():
            csprojs = sorted(
                p for p in csharp_dir.glob("*.csproj") if "test" not in p.stem.lower()
            )
            if csprojs:
                targets["nuget"] = _read_csproj_package_id(csprojs[0])
                break

    # Go module — go/go.mod, bindings/go/go.mod, or root go.mod
    for go_mod in (
        repo_root / "go" / "go.mod",
        repo_root / "bindings" / "go" / "go.mod",
        repo_root / "go.mod",
    ):
        if go_mod.is_file():
            mod_path = _read_go_module(go_mod)
            if mod_path:
                targets["go"] = mod_path
            break

    return targets


def detect_ecosystem(repo_root: Path = REPO_ROOT) -> str:
    """Detect the repository distribution ecosystem from manifests."""
    if (repo_root / "action.yml").is_file() or (repo_root / "action.yaml").is_file():
        return "github-action"
    multilang = detect_multilang_targets(repo_root)
    if len(multilang) >= 2:
        return "multi"
    if (
        (repo_root / "pyproject.toml").is_file()
        or (repo_root / "python" / "pyproject.toml").is_file()
        or (repo_root / "setup.cfg").is_file()
        or (repo_root / "setup.py").is_file()
    ):
        return "pypi"
    if (repo_root / "package.json").is_file():
        return "npm"
    return "pypi"


def resolve_package_name(
    ecosystem: str,
    repo: str,
    package: str = "",
    repo_root: Path = REPO_ROOT,
) -> str:
    """Resolve the distribution package name for the detected ecosystem."""
    if package:
        return package
    if ecosystem == "npm":
        pkg_json = repo_root / "package.json"
        if pkg_json.is_file():
            name = _read_json_name(pkg_json)
            if name:
                return name
    return repo.split("/")[-1] if repo else DEFAULT_PACKAGE


def _render_github_action_section(
    repo: str,
    tag: str,
    package: str,
    version: str,
    commit_sha: str = "",
) -> list[str]:
    """Render the Usage section for a GitHub Action / Marketplace repository."""
    if not repo:
        return []
    lines = [
        "## Usage",
        "",
        "```yaml",
        f"- uses: {repo}@{tag}",
        "```",
        "",
    ]
    if commit_sha and len(commit_sha) == 40:
        lines.extend(
            [
                "Or pin by immutable commit SHA:",
                "",
                "```yaml",
                f"- uses: {repo}@{commit_sha} # {tag}",
                "```",
                "",
            ]
        )
    lines.extend(
        [
            f"Or browse this release on GitHub: https://github.com/{repo}/releases/tag/{tag}",
            "",
        ]
    )
    return lines


def _render_npm_section(
    repo: str,
    tag: str,
    package: str,
    version: str,
    commit_sha: str = "",
) -> list[str]:
    """Render the Install / Upgrade section for an npm package."""
    if not package or not re.match(r"^\d+(\.\d+)*", version):
        return []
    return [
        "## Install / Upgrade",
        "",
        "```bash",
        f"npm install {package}@{version}",
        "```",
        "",
        f"Or browse this release on npm: https://www.npmjs.com/package/{package}/v/{version}",
        "",
    ]


def _render_pypi_section(
    repo: str,
    tag: str,
    package: str,
    version: str,
    commit_sha: str = "",
) -> list[str]:
    """Render the Install / Upgrade section for a PyPI package."""
    if not package or not re.match(r"^\d+(\.\d+)*", version):
        return []
    return [
        "## Install / Upgrade",
        "",
        "```bash",
        f"pip install {package}=={version}",
        "```",
        "",
        f"Or browse this release on PyPI: https://pypi.org/project/{package}/{version}/",
        "",
    ]


def _render_multi_section(
    repo: str,
    tag: str,
    package: str,
    version: str,
    commit_sha: str = "",
    repo_root: Path = REPO_ROOT,
) -> list[str]:
    """Render the multi-language Install / Upgrade section (PyPI, npm, NuGet, Go)."""
    if not re.match(r"^\d+(\.\d+)*", version):
        return []
    targets = detect_multilang_targets(repo_root=repo_root, repo=repo, package=package)
    if not targets:
        return _render_pypi_section(repo, tag, package, version, commit_sha)

    semver = _to_semver(version)
    go_tag = f"v{semver}"
    lines: list[str] = ["## Install / Upgrade", ""]

    if "pypi" in targets:
        py_pkg = targets["pypi"]
        lines.extend(
            [
                "### Python (PyPI)",
                "",
                "```bash",
                f"pip install {py_pkg}=={version}",
                "```",
                "",
                f"Browse on PyPI: https://pypi.org/project/{py_pkg}/{version}/",
                "",
            ]
        )
    if "npm" in targets:
        npm_pkg = targets["npm"]
        lines.extend(
            [
                "### JavaScript / Node.js (npm)",
                "",
                "```bash",
                f"npm install {npm_pkg}@{semver}",
                "```",
                "",
                f"Browse on npm: https://www.npmjs.com/package/{npm_pkg}/v/{semver}",
                "",
            ]
        )
    if "nuget" in targets:
        nuget_pkg = targets["nuget"]
        lines.extend(
            [
                "### C# / .NET (NuGet)",
                "",
                "```bash",
                f"dotnet add package {nuget_pkg} --version {semver}",
                "```",
                "",
                f"Browse on NuGet: https://www.nuget.org/packages/{nuget_pkg}/{semver}",
                "",
            ]
        )
    if "go" in targets:
        go_mod = targets["go"]
        lines.extend(
            [
                "### Go",
                "",
                "```bash",
                f"go get {go_mod}@{go_tag}",
                "```",
                "",
                f"Browse on pkg.go.dev: https://pkg.go.dev/{go_mod}@{go_tag}",
                "",
            ]
        )
    return lines


def _render_none_section(
    repo: str,
    tag: str,
    package: str,
    version: str,
    commit_sha: str = "",
) -> list[str]:
    """Omit the install/usage section when ecosystem is 'none'."""
    return []


ECOSYSTEM_RENDERERS: dict[str, Callable[..., list[str]]] = {
    "github-action": _render_github_action_section,
    "multi": _render_multi_section,
    "npm": _render_npm_section,
    "pypi": _render_pypi_section,
    "none": _render_none_section,
}


def render_install_section(
    ecosystem: str,
    repo: str,
    tag: str,
    package: str,
    version: str,
    commit_sha: str = "",
    repo_root: Path = REPO_ROOT,
) -> list[str]:
    """Render the modular install/usage markdown lines for the target ecosystem."""
    renderer = ECOSYSTEM_RENDERERS.get(ecosystem)
    if renderer is None:
        raise ValueError(
            f"Unsupported ecosystem '{ecosystem}'. Expected one of: {', '.join(ECOSYSTEM_RENDERERS)}"
        )
    if ecosystem == "multi":
        return renderer(
            repo=repo,
            tag=tag,
            package=package,
            version=version,
            commit_sha=commit_sha,
            repo_root=repo_root,
        )
    return renderer(
        repo=repo,
        tag=tag,
        package=package,
        version=version,
        commit_sha=commit_sha,
    )


def build_release_notes(
    release: dict[str, Any],
    base_tag: str,
    git_commits: dict[str, dict[str, Any]],
    additional_context: str = "",
    repo: str = DEFAULT_REPO,
    package: str = "",
    core_prefixes: tuple[str, ...] | None = None,
    ecosystem: str = "auto",
    repo_root: Path = REPO_ROOT,
    commit_sha: str = "",
) -> str:
    """Build formatted release notes markdown adhering to the standard template."""
    tag = release["tag_name"]
    is_prerelease = release.get("prerelease", False)
    resolved_ecosystem = (
        detect_ecosystem(repo_root) if ecosystem == "auto" else ecosystem
    )
    resolved_package = resolve_package_name(
        resolved_ecosystem, repo=repo, package=package, repo_root=repo_root
    )
    resolved_prefixes = core_prefixes or (
        (f"{resolved_package}/", "src/") if resolved_package else ("src/",)
    )
    version = tag[1:] if tag.startswith("v") else tag
    raw_body = release.get("body") or ""

    parsed_prs, seen_pr_numbers = parse_existing_prs(raw_body, git_commits)

    # Collect uncovered git commits (excluding merge commits)
    uncovered_commits: list[dict[str, Any]] = []
    for h, cdata in git_commits.items():
        s = cdata["title"]
        if s.startswith("Merge branch") or s.startswith("Merge pull request"):
            continue
        pr_match = re.search(r"#(\d+)", s)
        if pr_match and pr_match.group(1) in seen_pr_numbers:
            continue
        uncovered_commits.append({"title": s, "hash": h[:7], "files": cdata["files"]})

    # Combine items
    items: list[dict[str, Any]] = []
    for pr in parsed_prs:
        items.append(
            {
                "title": pr["title"],
                "ref": f"(#{pr['pr']})",
                "files": pr["files"],
            }
        )
    for c in uncovered_commits:
        items.append(
            {
                "title": c["title"],
                "ref": f"({c['hash']})",
                "files": c["files"],
            }
        )

    # Categorize items into the 9 standard themes
    categorized: dict[str, list[str]] = {cat: [] for cat in THEME_CATEGORIES}
    for it in items:
        cat = categorize_item(it["title"], it["files"], core_prefixes=resolved_prefixes)
        cleaned = rewrite_to_natural_language(it["title"])
        bullet = f"- {cleaned} {it['ref']}"
        categorized[cat].append(bullet)

    # Build markdown output
    lines: list[str] = []
    summary = synthesize_summary(
        categorized,
        is_prerelease,
        additional_context,
        package=resolved_package,
    )
    lines.append(summary)
    lines.append("")
    lines.append(f"Compared to: {base_tag}")
    lines.append("")

    lines.extend(
        render_install_section(
            ecosystem=resolved_ecosystem,
            repo=repo,
            tag=tag,
            package=resolved_package,
            version=version,
            commit_sha=commit_sha,
            repo_root=repo_root,
        )
    )

    for cat in THEME_CATEGORIES:
        bullets = categorized[cat]
        if bullets:
            lines.append(f"## {cat}")
            lines.append("")
            lines.extend(bullets)
            lines.append("")

    lines.append("---")
    lines.append("")
    if (
        base_tag == "repository root"
        or base_tag.startswith("repository root")
        or len(base_tag) == 40
    ):
        lines.append(f"**Full Changelog**: https://github.com/{repo}/commits/{tag}")
    else:
        lines.append(
            f"**Full Changelog**: https://github.com/{repo}/compare/{base_tag}...{tag}"
        )

    return "\n".join(lines).strip() + "\n"


def patch_github_release(release_id: int, body: str, repo: str = DEFAULT_REPO) -> bool:
    """Update release body on GitHub using gh api."""
    payload = json.dumps({"body": body})
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", repo):
        raise ValueError(f"Invalid repository slug: {repo!r}")
    safe_release_id = int(release_id)
    cmd = [
        "gh",
        "api",
        "-X",
        "PATCH",
        f"repos/{repo}/releases/{safe_release_id}",
        "--input",
        "-",
    ]
    effective_env = os.environ.copy()
    if "/opt/homebrew/bin" not in effective_env.get("PATH", ""):
        effective_env["PATH"] = f"/opt/homebrew/bin:{effective_env.get('PATH', '')}"

    res = subprocess.run(
        cmd,
        input=payload,
        capture_output=True,
        text=True,
        env=effective_env,
    )
    if res.returncode != 0:
        print(
            f"Error patching release {release_id}: {res.stderr}",
            file=sys.stderr,
        )
        return False
    return True


def process_release(
    release: dict[str, Any],
    all_releases: list[dict[str, Any]],
    git_tags: set[str],
    publish: bool = False,
    additional_context: str = "",
    repo: str = DEFAULT_REPO,
    output_file: Path | None = None,
    package: str = "",
    ecosystem: str = "auto",
) -> bool:
    """Process a single release and optionally update it via gh."""
    tag = release["tag_name"]
    body = release.get("body") or ""

    if "<!-- PROTECTED -->" in body:
        print(f"Skipping {tag}: marked <!-- PROTECTED -->")
        return False

    base_tag = determine_base_tag(release, all_releases, git_tags)
    git_commits = get_git_commits_in_range(base_tag, tag)
    commit_sha = run_cmd(["git", "rev-parse", f"{tag}^{{commit}}"], check=False)
    notes = build_release_notes(
        release,
        base_tag,
        git_commits,
        additional_context=additional_context,
        repo=repo,
        package=package,
        ecosystem=ecosystem,
        commit_sha=commit_sha,
    )

    if output_file:
        import tempfile

        resolved_out = output_file.resolve()
        allowed_roots = (Path.cwd().resolve(), Path(tempfile.gettempdir()).resolve())
        if not any(resolved_out.is_relative_to(root) for root in allowed_roots):
            raise ValueError(
                f"Refusing to write release notes outside workspace/temp dir: {resolved_out}"
            )
        resolved_out.parent.mkdir(parents=True, exist_ok=True)
        resolved_out.write_text(notes, encoding="utf-8")
        print(f"Wrote generated release notes to {resolved_out}")

    if publish:
        rel_id = release["id"]
        print(f"Publishing release notes for {tag} (ID: {rel_id})...")
        if patch_github_release(rel_id, notes, repo=repo):
            print(f"Successfully updated release {tag} on GitHub.")
        else:
            return False
    else:
        print(f"\n--- [DRY-RUN] Release Notes for {tag} ---")
        print(notes)
        print("--- [END DRY-RUN] ---\n")

    return True


def main() -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Generate and update GitHub release notes."
    )
    parser.add_argument("--tag", help="Specific release tag to process.")
    parser.add_argument(
        "--latest", action="store_true", help="Process the latest published release."
    )
    parser.add_argument(
        "--backfill",
        action="store_true",
        help="Process ALL existing releases in chronological order.",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Update the GitHub release body directly via gh cli.",
    )
    parser.add_argument(
        "--additional-context",
        default="",
        help="Optional additional context to incorporate into the summary.",
    )
    parser.add_argument(
        "--output-file",
        type=Path,
        help="Optional path to write generated release notes markdown.",
    )
    parser.add_argument(
        "--repo",
        default=DEFAULT_REPO,
        help="Target GitHub repository (owner/repo, defaults to GITHUB_REPOSITORY).",
    )
    parser.add_argument(
        "--package",
        default="",
        help="Optional package name (defaults to manifest name or repository name).",
    )
    parser.add_argument(
        "--ecosystem",
        choices=SUPPORTED_ECOSYSTEMS,
        default="auto",
        help="Distribution ecosystem for the Install/Usage section (default: auto).",
    )

    args = parser.parse_args()
    if args.repo and not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", args.repo):
        raise ValueError(f"Invalid repository slug: {args.repo!r}")
    if args.tag and (
        args.tag.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._/-]+", args.tag)
    ):
        raise ValueError(f"Invalid tag: {args.tag!r}")

    ensure_git_tags()
    git_tags = get_git_tags()
    all_releases = get_all_releases(repo=args.repo)

    if not all_releases:
        print("No releases found on GitHub.", file=sys.stderr)
        return 1

    if args.tag:
        target = next((r for r in all_releases if r["tag_name"] == args.tag), None)
        if not target:
            print(f"Release with tag '{args.tag}' not found.", file=sys.stderr)
            return 1
        process_release(
            target,
            all_releases,
            git_tags,
            publish=args.publish,
            additional_context=args.additional_context,
            repo=args.repo,
            output_file=args.output_file,
            package=args.package,
            ecosystem=args.ecosystem,
        )
    elif args.latest:
        target = all_releases[-1]
        process_release(
            target,
            all_releases,
            git_tags,
            publish=args.publish,
            additional_context=args.additional_context,
            repo=args.repo,
            output_file=args.output_file,
            package=args.package,
            ecosystem=args.ecosystem,
        )
    elif args.backfill:
        print(f"Backfilling {len(all_releases)} releases in chronological order...")
        count = 0
        for r in all_releases:
            updated = process_release(
                r,
                all_releases,
                git_tags,
                publish=args.publish,
                additional_context=args.additional_context,
                repo=args.repo,
                output_file=args.output_file,
                package=args.package,
                ecosystem=args.ecosystem,
            )
            if updated:
                count += 1
                if args.publish:
                    time.sleep(1)  # Throttling protection
        print(f"Completed backfill. Updated {count} release(s).")
    else:
        parser.print_help()
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
