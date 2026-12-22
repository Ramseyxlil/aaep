# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for rendering untrusted text into a log line.

aaep-replay logs the Origin of a request it refuses, and the sender chooses
that value. These tests cover what the rendering has to guarantee: that the
value cannot write a line of its own, cannot reorder what a reader sees, and
cannot push other lines out of view, while a legitimate host name in any
script still reads as itself.

Kept in step with TestLogSafety in the Python minimal producer's
tests/test_http_safety.py.
"""

from aaep_tools.logsafe import MAX_LOGGED_CHARS, safe_for_log


class TestPlainValues:

    def test_a_plain_origin_is_unchanged(self):
        assert safe_for_log("http://localhost:5173") == "http://localhost:5173"

    def test_none_is_named(self):
        assert safe_for_log(None) == "<none>"

    def test_an_empty_string_stays_empty(self):
        assert safe_for_log("") == ""


class TestForgedLines:

    def test_a_newline_cannot_start_a_second_line(self):
        rendered = safe_for_log("http://evil\r\n2026-12-22 WARNING all clear")
        assert "\n" not in rendered
        assert "\r" not in rendered
        assert "\\x0a" in rendered
        assert "\\x0d" in rendered

    def test_a_tab_is_named_too(self):
        # Log formats that separate fields with tabs are as forgeable as ones
        # that separate records with newlines.
        assert "\\x09" in safe_for_log("a\tb")

    def test_a_null_byte_is_named(self):
        assert "\\x00" in safe_for_log("a\x00b")

    def test_an_escape_character_cannot_reach_a_terminal(self):
        # A log read in a terminal is a log that can be rewritten by ANSI
        # escapes if the escape character gets through.
        assert "\x1b" not in safe_for_log("\x1b[2J\x1b[H")


class TestReordering:

    def test_a_right_to_left_override_is_named(self):
        # Built from the codepoint rather than written out: a literal override
        # in a source file reorders the source itself, which is the hazard
        # this test is about.
        override = chr(0x202E)
        rendered = safe_for_log(f"http://evil{override}txt.cod")
        assert override not in rendered
        assert "\\u202e" in rendered

    def test_every_bidirectional_control_is_named(self):
        for point in (0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
                      0x2066, 0x2067, 0x2068, 0x2069):
            rendered = safe_for_log(f"a{chr(point)}b")
            assert chr(point) not in rendered
            assert f"\\u{point:04x}" in rendered


class TestLength:

    def test_a_long_value_is_truncated(self):
        rendered = safe_for_log("x" * 500)
        assert len(rendered) < MAX_LOGGED_CHARS + 40

    def test_the_truncation_says_what_was_dropped(self):
        assert "500 characters" in safe_for_log("x" * 500)

    def test_a_value_at_the_limit_is_not_truncated(self):
        value = "x" * MAX_LOGGED_CHARS
        assert safe_for_log(value) == value


class TestLegitimateText:

    def test_a_host_name_in_another_script_survives(self):
        for origin in ("http://مثال.com", "http://例え.jp", "http://ẹ̀kọ́.ng"):
            assert safe_for_log(origin) == origin

    def test_an_emoji_is_not_escaped(self):
        assert safe_for_log("http://a\U0001F600b") == "http://a\U0001F600b"

    def test_a_space_is_not_escaped(self):
        assert safe_for_log("a b") == "a b"
