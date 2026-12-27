"""Unit tests for cascade_blog_stack.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cascade_blog_stack as cbs


def _pr(
    number: int, head: str, base: str, mergeable: str = "MERGEABLE"
) -> cbs.PullRequestNode:
    return cbs.PullRequestNode(
        number=number,
        head_ref=head,
        base_ref=base,
        mergeable=mergeable,
        title=f"PR #{number}",
        url=f"https://github.com/carlkidcrypto/carlkidcrypto.github.io/pull/{number}",
    )


def test_build_stack_chain_orders_bottom_up() -> None:
    prs = [
        _pr(132, "feature/blog-c", "feature/blog-b"),
        _pr(133, "chore/bump-sha", "main"),
        _pr(130, "feature/blog-a", "main", "CONFLICTING"),
        _pr(131, "feature/blog-b", "feature/blog-a"),
    ]
    chain = cbs.build_stack_chain(prs)
    assert [p.number for p in chain] == [130, 131, 132]


def test_build_stack_chain_explicit_root_pr() -> None:
    prs = [
        _pr(130, "feature/blog-a", "main"),
        _pr(131, "feature/blog-b", "feature/blog-a"),
        _pr(132, "feature/blog-c", "feature/blog-b"),
    ]
    chain = cbs.build_stack_chain(prs, root_pr=131)
    assert [p.number for p in chain] == [131, 132]


def test_build_stack_chain_rejects_branching_stack() -> None:
    prs = [
        _pr(130, "feature/blog-a", "main"),
        _pr(131, "feature/blog-b", "feature/blog-a"),
        _pr(132, "feature/blog-c", "feature/blog-a"),
    ]
    with pytest.raises(ValueError, match="Branching stack detected"):
        cbs.build_stack_chain(prs)


def test_is_auto_resolvable_rst() -> None:
    assert cbs.is_auto_resolvable_rst("source/blog/index.rst")
    assert cbs.is_auto_resolvable_rst("source/blog/category-ezsnmp.rst")
    assert cbs.is_auto_resolvable_rst("source/blog/category-purpleair-api.rst")
    assert not cbs.is_auto_resolvable_rst("source/blog/ezsnmp-foo.rst")
    assert not cbs.is_auto_resolvable_rst("README.rst")


def test_resolve_squash_merge_rst_conflict_keeps_head_above_main() -> None:
    raw = (
        "All Posts\n"
        "---------\n\n"
        "<<<<<<< HEAD\n"
        "   .. grid-item-card:: New Post\n"
        "      :link: new-post\n"
        "=======\n"
        ">>>>>>> origin/main\n"
        "   .. grid-item-card:: Merged Post\n"
    )
    resolved = cbs.resolve_squash_merge_rst_conflict(raw)
    assert "<<<<<<<" not in resolved
    assert "=======" not in resolved
    assert ">>>>>>>" not in resolved
    assert resolved.index("New Post") < resolved.index("Merged Post")


def test_resolve_squash_merge_rst_conflict_rejects_non_empty_main_side() -> None:
    raw = (
        "<<<<<<< HEAD\n" "   line-a\n" "=======\n" "   line-b\n" ">>>>>>> origin/main\n"
    )
    with pytest.raises(ValueError, match="No standard HEAD-over-origin/main"):
        cbs.resolve_squash_merge_rst_conflict(raw)


def test_main_dry_run_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prs = [
        _pr(119, "feature/blog-a", "main", "CONFLICTING"),
        _pr(120, "feature/blog-b", "feature/blog-a", "MERGEABLE"),
    ]
    monkeypatch.setattr(cbs, "find_gh", lambda: "/usr/local/bin/gh")
    monkeypatch.setattr(cbs, "fetch_open_prs", lambda _gh, _repo: prs)

    rc = cbs.main(["--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "dry-run"
    assert [item["number"] for item in out["stack"]] == [119, 120]
