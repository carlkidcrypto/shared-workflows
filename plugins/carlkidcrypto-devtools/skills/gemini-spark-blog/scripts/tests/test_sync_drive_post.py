"""Unit tests for sync_drive_post.py."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sync_drive_post as mod


def test_parse_draft_field_list_extracts_date_and_tags(tmp_path: Path):
    draft = tmp_path / "ezsnmp_test_post.rst"
    draft.write_text(
        """===================
Sample ezsnmp Guide
===================

:Date: 2026-12-23
:Estimated Reading Time: 7 minutes
:Tags: ezsnmp, python, snmp

Overview
========

First prose paragraph describing the guide.
""",
        encoding="utf-8",
    )

    parsed = mod.parse_draft(draft)
    assert parsed["title"] == "Sample ezsnmp Guide"
    assert parsed["date_str"] == "December 23, 2026"
    assert parsed["reading_time"] == 7
    assert parsed["tags"] == ["Ezsnmp", "Python", "Snmp"]
    assert parsed["summary"] == "First prose paragraph describing the guide."
    assert ":Date:" not in parsed["body"]


def test_parse_draft_preformatted_meta_and_note_does_not_duplicate_headers(
    tmp_path: Path,
):
    draft = tmp_path / "purpleair_data_logger_timescaledb_compression_retention.rst"
    draft.write_text(
        """.. meta::
   :description: Tune TimescaleDB chunk intervals and compression
      policies for purpleair_data_logger.
   :keywords: purpleair_data_logger, TimescaleDB

========================================================
TimescaleDB Compression & Retention Tuning for PurpleAir
========================================================

.. note::

   - **Published:** December 20, 2026
   - **Authors:** Written by Gemini Tasks
   - **Estimated Reading Time:** 8 minutes
   - **Tags:** purpleair_data_logger • TimescaleDB • PostgreSQL •
     Compression

Body paragraph starts here.
""",
        encoding="utf-8",
    )

    parsed = mod.parse_draft(draft)
    assert parsed["title"] == "TimescaleDB Compression & Retention Tuning for PurpleAir"
    assert parsed["date_str"] == "December 20, 2026"
    assert parsed["reading_time"] == 8
    assert parsed["tags"] == [
        "purpleair_data_logger",
        "TimescaleDB",
        "PostgreSQL",
        "Compression",
    ]
    assert (
        parsed["summary"]
        == "Tune TimescaleDB chunk intervals and compression policies for purpleair_data_logger."
    )
    assert ".. meta::" not in parsed["body"]
    assert ".. note::" not in parsed["body"]
    assert parsed["body"].startswith("Body paragraph starts here.")

    rendered = mod.generate_sphinx_rst(
        parsed, "purpleair-data-logger-timescaledb-compression-retention"
    )
    assert rendered.count(".. meta::") == 1
    assert rendered.count(".. note::") == 1
    assert "* **Published:** December 20, 2026" in rendered
