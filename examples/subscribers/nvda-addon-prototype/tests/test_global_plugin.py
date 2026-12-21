# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the NVDA integration layer.

globalPlugin.py is the only module that touches NVDA's APIs. It imports
them behind a try/except so it can be loaded outside NVDA, and these tests
run in exactly that state: HAS_NVDA is False, so the plugin falls back to
logging instead of speaking.

What is worth checking without NVDA is the wiring: that every gesture a
user could press is declared, that the gestures the handler tells users
about are the ones actually bound, and that the plugin can be constructed
and torn down without leaving a background thread running.
"""

from __future__ import annotations

import pytest

from aaep_nvda_subscriber import globalPlugin as plugin_module
from aaep_nvda_subscriber import sse_client as sse_module
from aaep_nvda_subscriber.globalPlugin import GlobalPlugin, _nvda_priority
from aaep_nvda_subscriber.handler import SpeechPriority


@pytest.fixture
def offline_plugin(monkeypatch):
    """A plugin that does not open any connection."""
    started = []

    class DeadClient:
        def __init__(self, *, endpoint, on_event, on_status=None):
            self.endpoint = endpoint
            started.append(endpoint)

        def start(self):
            pass

        def stop(self, *, timeout=5.0):
            pass

    monkeypatch.setattr(plugin_module, "AAEPSSEClient", DeadClient)
    plugin = GlobalPlugin()
    plugin.started_endpoints = started
    yield plugin
    plugin.terminate()


# === Running outside NVDA ===

class TestOutsideNVDA:

    def test_nvda_is_not_present_in_the_test_environment(self):
        # Every assertion below is about the fallback path, so this one has
        # to hold or the rest are testing something else.
        assert plugin_module.HAS_NVDA is False

    def test_the_base_class_falls_back_to_object(self):
        assert plugin_module._BASE_CLASS is object

    def test_the_script_decorator_stub_keeps_its_arguments(self):
        @plugin_module.script(description="Do a thing", gesture="kb:NVDA+shift+z")
        def handler(self, gesture):
            return "done"

        assert handler.__script_kwargs__["gesture"] == "kb:NVDA+shift+z"
        assert handler.__script_kwargs__["description"] == "Do a thing"

    def test_the_decorator_stub_does_not_change_the_function(self):
        @plugin_module.script(description="Do a thing")
        def handler(self, gesture):
            return "done"

        assert handler(None, None) == "done"

    def test_priority_passes_through_as_a_plain_value_without_nvda(self):
        for priority in SpeechPriority:
            assert _nvda_priority(priority) == priority.value


# === Construction ===

class TestConstruction:

    def test_the_plugin_builds_without_nvda(self, offline_plugin):
        assert offline_plugin.handler is not None
        assert offline_plugin.config is not None

    def test_it_subscribes_to_the_configured_endpoint_on_load(self, offline_plugin):
        assert offline_plugin.started_endpoints == ["http://localhost:8080"]

    def test_terminate_drops_every_client(self, offline_plugin):
        offline_plugin.terminate()
        assert offline_plugin.clients == []

    def test_restarting_does_not_accumulate_clients(self, offline_plugin):
        offline_plugin.start_subscriptions()
        offline_plugin.start_subscriptions()
        assert len(offline_plugin.clients) == 1

    def test_stopping_twice_is_safe(self, offline_plugin):
        offline_plugin.stop_subscriptions()
        offline_plugin.stop_subscriptions()
        assert offline_plugin.clients == []

    def test_the_default_config_does_not_speak_progress(self, offline_plugin):
        assert offline_plugin.config.speak_progress_updates is False

    def test_the_default_config_interrupts_on_critical(self, offline_plugin):
        assert offline_plugin.config.interrupt_on_critical is True


# === Gestures ===

class TestGestures:

    def test_accept_and_reject_are_both_bound(self):
        assert hasattr(GlobalPlugin, "script_accept_confirmation")
        assert hasattr(GlobalPlugin, "script_reject_confirmation")

    def test_nine_numbered_option_gestures_exist(self):
        # The clarification prompt tells users about NVDA+Shift+1 through 9,
        # so all nine have to be bound or the instruction is a lie.
        for index in range(1, 10):
            assert hasattr(GlobalPlugin, f"script_select_option_{index}"), index

    def test_the_bound_gestures_match_what_the_handler_announces(
        self, offline_plugin
    ):
        # The handler reads out "Press NVDA+Shift+A to accept". If the script
        # is bound to a different key, the user presses the wrong one.
        config = offline_plugin.config
        bindings = {
            name: getattr(GlobalPlugin, name).__script_kwargs__["gesture"]
            for name in (
                "script_accept_confirmation",
                "script_reject_confirmation",
                "script_clarify_response",
            )
        }
        # NVDA gesture strings are not case sensitive, so the comparison is
        # about which key, not how it was typed.
        assert bindings["script_accept_confirmation"].lower() == (
            "kb:" + config.accept_gesture.lower()
        )
        assert bindings["script_reject_confirmation"].lower() == (
            "kb:" + config.reject_gesture.lower()
        )
        assert bindings["script_clarify_response"].lower() == (
            "kb:" + config.clarify_gesture.lower()
        )

    def test_no_two_scripts_share_a_gesture(self):
        # A duplicate binding means one action silently never fires.
        gestures = []
        for name in dir(GlobalPlugin):
            if not name.startswith("script_"):
                continue
            kwargs = getattr(getattr(GlobalPlugin, name), "__script_kwargs__", None)
            if kwargs and "gesture" in kwargs:
                gestures.append(kwargs["gesture"])
        assert len(gestures) == len(set(gestures)), (
            f"duplicate gesture bindings: {sorted(gestures)}"
        )

    def test_every_script_has_a_description(self):
        # NVDA's input gestures dialog lists the description. An empty one
        # leaves the user with an unlabelled row they cannot rebind safely.
        for name in dir(GlobalPlugin):
            if not name.startswith("script_"):
                continue
            kwargs = getattr(getattr(GlobalPlugin, name), "__script_kwargs__", None)
            if kwargs is None:
                continue
            assert kwargs.get("description"), f"{name} has no description"

    def test_the_script_category_is_set(self):
        # Without it the gestures scatter through NVDA's gesture dialog
        # instead of grouping under one heading.
        assert GlobalPlugin.scriptCategory == "AAEP Subscriber"

    def test_a_gesture_with_nothing_pending_is_harmless(self, offline_plugin):
        offline_plugin.script_accept_confirmation(None)
        offline_plugin.script_reject_confirmation(None)
        for index in range(1, 10):
            getattr(offline_plugin, f"script_select_option_{index}")(None)


# === Speech and reply plumbing ===

class TestSpeechAndReply:

    def test_empty_text_is_not_spoken(self, offline_plugin, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger="aaep_nvda_subscriber.globalPlugin"):
            offline_plugin._on_speak("", SpeechPriority.NEXT)
        assert caplog.text == ""

    def test_text_reaches_the_fallback_log_without_nvda(self, offline_plugin, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger="aaep_nvda_subscriber.globalPlugin"):
            offline_plugin._on_speak("Transfer failed.", SpeechPriority.NOW)
        assert "Transfer failed." in caplog.text

    def test_a_reply_goes_to_the_configured_endpoint(
        self, offline_plugin, monkeypatch
    ):
        seen = {}

        def fake_send_reply(*, endpoint, reply_token, message_type, payload):
            seen.update(
                endpoint=endpoint,
                reply_token=reply_token,
                message_type=message_type,
                payload=payload,
            )
            return True

        monkeypatch.setattr(plugin_module, "send_reply", fake_send_reply)
        offline_plugin._on_reply(
            "rt_abc123", "confirmation.reply", {"decision": "reject"}
        )
        assert seen["endpoint"] == "http://localhost:8080"
        assert seen["reply_token"] == "rt_abc123"
        assert seen["payload"] == {"decision": "reject"}

    def test_a_reply_with_no_endpoint_is_dropped_rather_than_crashing(
        self, offline_plugin, monkeypatch
    ):
        called = []
        monkeypatch.setattr(
            plugin_module, "send_reply", lambda **kwargs: called.append(kwargs)
        )
        offline_plugin.config.__dict__["endpoints"] = []
        offline_plugin._on_reply(
            "rt_abc123", "confirmation.reply", {"decision": "reject"}
        )
        assert called == []

    def test_a_failed_reply_does_not_raise_without_nvda(
        self, offline_plugin, monkeypatch
    ):
        monkeypatch.setattr(plugin_module, "send_reply", lambda **kwargs: False)
        offline_plugin._on_reply(
            "rt_abc123", "confirmation.reply", {"decision": "reject"}
        )

    def test_an_accept_gesture_sends_the_pending_decision(
        self, offline_plugin, monkeypatch
    ):
        # The whole point of the add-on, end to end: an event arrives, the
        # user presses a key, a decision goes back.
        seen = {}

        def fake_send_reply(*, endpoint, reply_token, message_type, payload):
            seen.update(reply_token=reply_token, payload=payload)
            return True

        monkeypatch.setattr(plugin_module, "send_reply", fake_send_reply)
        offline_plugin.handler.handle(
            {
                "type": "aaep:agent.awaiting.confirmation",
                "reply_token": "rt_abc123",
                "action": "Transfer 50000 NGN",
                "consequence": "The money leaves your account.",
                "summary_normal": "Confirmation needed.",
                "urgency": "critical",
            }
        )
        offline_plugin.script_accept_confirmation(None)
        assert seen["reply_token"] == "rt_abc123"
        assert seen["payload"] == {"decision": "accept"}

    def test_a_reject_gesture_sends_a_rejection(self, offline_plugin, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            plugin_module,
            "send_reply",
            lambda **kwargs: (seen.update(kwargs), True)[1],
        )
        offline_plugin.handler.handle(
            {
                "type": "aaep:agent.awaiting.confirmation",
                "reply_token": "rt_abc123",
                "summary_normal": "Confirmation needed.",
            }
        )
        offline_plugin.script_reject_confirmation(None)
        assert seen["payload"] == {"decision": "reject"}

    def test_an_option_gesture_sends_the_chosen_option(
        self, offline_plugin, monkeypatch
    ):
        seen = {}
        monkeypatch.setattr(
            plugin_module,
            "send_reply",
            lambda **kwargs: (seen.update(kwargs), True)[1],
        )
        offline_plugin.handler.handle(
            {
                "type": "aaep:agent.awaiting.clarification",
                "reply_token": "rt_abc123",
                "question": "Which account?",
                "options": ["Savings", "Current"],
                "summary_normal": "Clarification needed.",
            }
        )
        offline_plugin.script_select_option_2(None)
        assert seen["payload"] == {"response": "Current"}

    def test_toggling_stops_and_restarts_the_subscriptions(self, offline_plugin):
        assert offline_plugin.clients
        offline_plugin.script_toggle_subscriptions(None)
        assert offline_plugin.clients == []
        offline_plugin.script_toggle_subscriptions(None)
        assert offline_plugin.clients

    def test_a_status_change_is_logged_rather_than_announced(
        self, offline_plugin, caplog
    ):
        import logging

        with caplog.at_level(logging.INFO, logger="aaep_nvda_subscriber.globalPlugin"):
            offline_plugin._on_status("http://localhost:8080", "reconnecting in 4s")
        assert "reconnecting in 4s" in caplog.text


# === Event flow into speech ===

class TestEventFlow:

    def test_an_event_reaches_the_speech_fallback(self, offline_plugin, caplog):
        import logging

        with caplog.at_level(logging.INFO, logger="aaep_nvda_subscriber.globalPlugin"):
            offline_plugin.handler.handle(
                {
                    "type": "aaep:agent.session.started",
                    "summary_normal": "Working on it.",
                    "urgency": "normal",
                }
            )
        assert "Working on it." in caplog.text

    def test_the_handler_is_what_the_sse_client_is_given(
        self, offline_plugin, monkeypatch
    ):
        # The client has to call handler.handle directly. Anything else means
        # events are parsed and then dropped.
        captured = {}

        class CapturingClient:
            def __init__(self, *, endpoint, on_event, on_status=None):
                captured["on_event"] = on_event

            def start(self):
                pass

            def stop(self, *, timeout=5.0):
                pass

        monkeypatch.setattr(plugin_module, "AAEPSSEClient", CapturingClient)
        offline_plugin.start_subscriptions()
        assert captured["on_event"] == offline_plugin.handler.handle

    def test_the_real_client_is_the_one_from_sse_client(self):
        assert plugin_module.AAEPSSEClient is sse_module.AAEPSSEClient
