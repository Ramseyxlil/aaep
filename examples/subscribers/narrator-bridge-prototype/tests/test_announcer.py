# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the Narrator announcer.

The announcer is the only part of the bridge that touches Windows, so the
tests here cover the parts that do not: which mode it picks, what it does
with each priority, and that it never raises at a caller. Mode selection is
worth testing on its own, because a bridge that silently decided it was in
mock mode on a real Windows machine would look like it was working while
announcing nothing to Narrator.

Running on Linux or macOS, the announcer is always in mock mode, so these
tests cover the mode-independent behaviour and the selection logic.
"""

from __future__ import annotations

import logging

import pytest

from aaep_narrator_bridge import announcer as announcer_module
from aaep_narrator_bridge.announcer import NarratorAnnouncer
from aaep_narrator_bridge.handler import AnnouncementPriority


# === Mode selection ===

class TestModeSelection:

    def test_mock_is_forced_when_asked(self):
        assert NarratorAnnouncer(prefer_mock=True).mode == "mock"

    def test_mock_is_the_only_option_off_windows(self, monkeypatch):
        monkeypatch.setattr(announcer_module, "_IS_WINDOWS", False)
        assert NarratorAnnouncer().mode == "mock"

    def test_win32_is_preferred_on_windows(self, monkeypatch):
        monkeypatch.setattr(announcer_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(announcer_module, "HAS_WIN32", True)
        assert NarratorAnnouncer().mode == "production"

    def test_tk_is_the_fallback_on_windows_without_pywin32(self, monkeypatch):
        monkeypatch.setattr(announcer_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(announcer_module, "HAS_WIN32", False)
        monkeypatch.setattr(announcer_module, "HAS_TK", True)
        assert NarratorAnnouncer().mode == "fallback"

    def test_windows_with_no_backend_falls_back_to_mock_and_warns(
        self, monkeypatch, caplog
    ):
        # Dropping to mock on Windows means Narrator hears nothing, so it has
        # to be said out loud rather than discovered later.
        monkeypatch.setattr(announcer_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(announcer_module, "HAS_WIN32", False)
        monkeypatch.setattr(announcer_module, "HAS_TK", False)
        with caplog.at_level(logging.WARNING):
            announcer = NarratorAnnouncer()
        assert announcer.mode == "mock"
        assert any(r.levelno >= logging.WARNING for r in caplog.records)

    def test_prefer_mock_wins_over_an_available_backend(self, monkeypatch):
        monkeypatch.setattr(announcer_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(announcer_module, "HAS_WIN32", True)
        assert NarratorAnnouncer(prefer_mock=True).mode == "mock"


# === Announcing ===

class TestAnnounce:

    @pytest.fixture
    def announcer(self):
        a = NarratorAnnouncer(prefer_mock=True)
        a.start()
        yield a
        a.stop()

    def test_an_announcement_is_counted(self, announcer):
        announcer.announce("Working on it.", AnnouncementPriority.POLITE)
        assert announcer.announcement_count == 1

    def test_empty_text_is_not_counted(self, announcer):
        announcer.announce("", AnnouncementPriority.POLITE)
        assert announcer.announcement_count == 0

    def test_a_log_only_announcement_is_still_counted(self, announcer):
        # It happened, it just was not spoken.
        announcer.announce("37 percent", AnnouncementPriority.LOG_ONLY)
        assert announcer.announcement_count == 1

    def test_a_log_only_announcement_is_not_surfaced(self, announcer, caplog):
        with caplog.at_level(logging.INFO, logger="aaep_narrator_bridge.announcer"):
            announcer.announce("37 percent", AnnouncementPriority.LOG_ONLY)
        assert not [r for r in caplog.records if r.levelno >= logging.INFO]

    def test_a_polite_announcement_is_surfaced(self, announcer, caplog):
        with caplog.at_level(logging.INFO, logger="aaep_narrator_bridge.announcer"):
            announcer.announce("Working on it.", AnnouncementPriority.POLITE)
        assert "Working on it." in caplog.text

    def test_an_assertive_announcement_is_surfaced(self, announcer, caplog):
        with caplog.at_level(logging.INFO, logger="aaep_narrator_bridge.announcer"):
            announcer.announce("Transfer failed.", AnnouncementPriority.ASSERTIVE)
        assert "Transfer failed." in caplog.text

    def test_the_priority_is_recorded_alongside_the_text(self, announcer, caplog):
        with caplog.at_level(logging.INFO, logger="aaep_narrator_bridge.announcer"):
            announcer.announce("Transfer failed.", AnnouncementPriority.ASSERTIVE)
        assert "assertive" in caplog.text

    def test_counts_accumulate(self, announcer):
        for i in range(5):
            announcer.announce(f"Step {i}", AnnouncementPriority.POLITE)
        assert announcer.announcement_count == 5

    def test_announcing_before_start_does_not_raise(self):
        # An event can arrive between construction and start().
        NarratorAnnouncer(prefer_mock=True).announce(
            "Working on it.", AnnouncementPriority.POLITE
        )

    def test_non_ascii_text_is_announced_unchanged(self, announcer, caplog):
        with caplog.at_level(logging.INFO, logger="aaep_narrator_bridge.announcer"):
            announcer.announce("Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ", AnnouncementPriority.POLITE)
        assert "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ" in caplog.text

    def test_a_production_announcement_with_no_window_is_not_lost(
        self, monkeypatch, caplog
    ):
        # If window creation failed, the text still has to go somewhere a
        # maintainer can find it rather than disappearing.
        monkeypatch.setattr(announcer_module, "_IS_WINDOWS", True)
        monkeypatch.setattr(announcer_module, "HAS_WIN32", True)
        announcer = NarratorAnnouncer()
        assert announcer.mode == "production"
        with caplog.at_level(logging.INFO, logger="aaep_narrator_bridge.announcer"):
            announcer.announce("Transfer failed.", AnnouncementPriority.ASSERTIVE)
        assert "Transfer failed." in caplog.text


# === Lifecycle ===

class TestLifecycle:

    def test_start_and_stop_are_safe_in_mock_mode(self):
        announcer = NarratorAnnouncer(prefer_mock=True)
        announcer.start()
        announcer.stop()

    def test_stop_without_start_is_safe(self):
        NarratorAnnouncer(prefer_mock=True).stop()

    def test_stop_twice_is_safe(self):
        announcer = NarratorAnnouncer(prefer_mock=True)
        announcer.start()
        announcer.stop()
        announcer.stop()

    def test_the_title_is_kept(self):
        announcer = NarratorAnnouncer(title="AAEP test window", prefer_mock=True)
        assert announcer.title == "AAEP test window"

    def test_the_count_survives_a_stop(self):
        announcer = NarratorAnnouncer(prefer_mock=True)
        announcer.start()
        announcer.announce("Working on it.", AnnouncementPriority.POLITE)
        announcer.stop()
        assert announcer.announcement_count == 1
