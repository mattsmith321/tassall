"""
Tests for BackfillRegistry.

Covers:
  - lookup returns tail for a known ticker
  - lookup is case-insensitive
  - lookup returns None for unknown ticker
  - lookup returns None when file is missing (not an error)
  - multi-hop tail is returned whole (not just first hop)
  - malformed entry (no >) is silently skipped
  - commented-out entries are not loaded
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from tassall.model_store.backfill_registry import BackfillRegistry


def _make_registry(content: str, tmp_path: Path) -> BackfillRegistry:
    ini_file = tmp_path / "backfills.ini"
    ini_file.write_text(content, encoding="utf-8")
    with patch.object(BackfillRegistry, "REGISTRY_PATH", ini_file):
        return BackfillRegistry()


class TestBackfillRegistry:
    def test_lookup_returns_tail_for_known_ticker(self, tmp_path):
        registry = _make_registry("[BACKFILLS]\nSPY = SPY>VFINX\n", tmp_path)
        assert registry.lookup("SPY") == "VFINX"

    def test_lookup_is_case_insensitive(self, tmp_path):
        registry = _make_registry("[BACKFILLS]\nSPY = SPY>VFINX\n", tmp_path)
        assert registry.lookup("spy") == "VFINX"
        assert registry.lookup("SPY") == "VFINX"
        assert registry.lookup("Spy") == "VFINX"

    def test_lookup_returns_none_for_unknown_ticker(self, tmp_path):
        registry = _make_registry("[BACKFILLS]\nSPY = SPY>VFINX\n", tmp_path)
        assert registry.lookup("UNKNOWNXYZ") is None

    def test_lookup_returns_none_when_file_missing(self):
        with patch.object(BackfillRegistry, "REGISTRY_PATH", Path("nonexistent/path/backfills.ini")):
            registry = BackfillRegistry()
        assert registry.lookup("SPY") is None

    def test_multi_hop_tail_preserved(self, tmp_path):
        content = "[BACKFILLS]\nTIP = TIP>VIPSX:2000-01-01>PRTNX:1997-01-01>VFITX\n"
        registry = _make_registry(content, tmp_path)
        assert registry.lookup("TIP") == "VIPSX:2000-01-01>PRTNX:1997-01-01>VFITX"

    def test_malformed_entry_skipped(self, tmp_path):
        content = "[BACKFILLS]\nSPY = SPY_NO_CHAIN\n"
        registry = _make_registry(content, tmp_path)
        assert registry.lookup("SPY") is None

    def test_commented_out_entry_not_loaded(self, tmp_path):
        content = (
            "[BACKFILLS]\n"
            "SPY = SPY>VFINX\n"
            "; BIL = BIL>^IRX\n"
        )
        registry = _make_registry(content, tmp_path)
        assert registry.lookup("BIL") is None

    def test_file_without_backfills_section_is_empty(self, tmp_path):
        """A file that exists but has no [BACKFILLS] section → empty registry."""
        registry = _make_registry("[OTHER]\nSPY = SPY>VFINX\n", tmp_path)
        assert registry.lookup("SPY") is None
