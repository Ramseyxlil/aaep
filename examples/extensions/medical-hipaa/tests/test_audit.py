# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for audit metadata and the audit log sink.

Two things are being checked, and the second is the one with teeth.

That the metadata is built correctly, which is ordinary. And that an audit
record carries what a review needs while carrying none of the text PHI
reaches first. An audit log is a durable copy: an identifier that leaks into
one is in a file somebody keeps for six years on purpose.
"""

import logging

import pytest

from aaep_ext_medical_hipaa.audit import (
    MemoryAuditSink,
    NullAuditSink,
    PurposeOfUse,
    audit_coverage_warning,
    audit_entry_for_event,
    audit_metadata_for,
    hash_patient_identifier,
    record_event,
)

MRN = "MRN12345678"


def tool_event(**fields):
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "type": "aaep:agent.tool.invoked",
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "timestamp": "2026-12-22T14:22:11.342Z",
        "producer": {"agent_id": "clinical-assistant", "agent_version": "1.1.0"},
        "urgency": "normal",
        "tool": "order_medication",
        "tool_call_id": "call_1",
        "risk_level": "high",
        "irreversible": True,
        "args_summary": f"patient={MRN} drug=warfarin dose=5mg",
        "summary_normal": f"Ordering warfarin for {MRN}",
        "extensions": {
            "aaep-ext-medical-hipaa": {
                "audit_metadata": audit_metadata_for(
                    purpose_of_use=PurposeOfUse.TREATMENT,
                    user_role="physician",
                    patient_identifier=MRN,
                    patient_id_salt="test-deployment",
                ),
            },
        },
    }
    event.update(fields)
    return event


class TestHashingAnIdentifier:

    def test_it_is_deterministic(self):
        assert hash_patient_identifier(MRN) == hash_patient_identifier(MRN)

    def test_it_does_not_contain_the_identifier(self):
        assert MRN not in hash_patient_identifier(MRN)

    def test_a_salt_changes_the_hash(self):
        # A per-deployment salt stops the same patient being correlated across
        # two deployments that both log hashes.
        assert hash_patient_identifier(MRN, salt="a") != hash_patient_identifier(MRN, salt="b")

    def test_it_is_labelled_with_its_algorithm(self):
        assert hash_patient_identifier(MRN).startswith("sha256:")

    def test_an_empty_identifier_gives_a_fixed_value(self):
        assert hash_patient_identifier("") == "sha256:" + "0" * 64


class TestTheMetadataBlock:

    def test_it_carries_the_purpose_and_role(self):
        meta = audit_metadata_for(
            purpose_of_use=PurposeOfUse.TREATMENT, user_role="nurse",
        )
        assert meta["purpose_of_use"] == "treatment"
        assert meta["user_role"] == "nurse"

    def test_a_string_purpose_is_accepted(self):
        meta = audit_metadata_for(purpose_of_use="research", user_role="x")
        assert meta["purpose_of_use"] == "research"

    def test_a_correlation_id_is_generated_when_not_given(self):
        meta = audit_metadata_for(purpose_of_use="treatment", user_role="x")
        assert meta["session_correlation_id"]

    def test_additional_context_cannot_overwrite_a_standard_field(self):
        # A caller that could overwrite purpose_of_use could make an audit
        # record say something the producer did not.
        meta = audit_metadata_for(
            purpose_of_use="treatment", user_role="physician",
            additional_context={"purpose_of_use": "research", "facility": "A"},
        )
        assert meta["purpose_of_use"] == "treatment"
        assert meta["facility"] == "A"


class TestWhatAnAuditRecordCarries:

    def test_it_identifies_the_event(self):
        entry = audit_entry_for_event(tool_event())
        assert entry["event_id"] == "evt_8a3f5b22c91e4d7a"
        assert entry["session_id"] == "sess_2c91a7b4d23f1e88"
        assert entry["event_type"] == "aaep:agent.tool.invoked"

    def test_it_identifies_the_agent(self):
        entry = audit_entry_for_event(tool_event())
        assert entry["agent_id"] == "clinical-assistant"
        assert entry["agent_version"] == "1.1.0"

    def test_it_carries_the_producers_audit_metadata(self):
        entry = audit_entry_for_event(tool_event())
        assert entry["purpose_of_use"] == "treatment"
        assert entry["user_role"] == "physician"
        assert entry["patient_identifier_hash"].startswith("sha256:")

    def test_it_names_the_tool(self):
        # The tool's name is what a reviewer is usually looking for, and it is
        # not an identifier.
        entry = audit_entry_for_event(tool_event())
        assert entry["tool"] == "order_medication"
        assert entry["tool_call_id"] == "call_1"

    def test_it_carries_the_risk_assessment(self):
        entry = audit_entry_for_event(tool_event())
        assert entry["risk_level"] == "high"
        assert entry["irreversible"] is True

    def test_it_records_the_outcome(self):
        # The one field an audit log cannot reconstruct afterwards. A reviewer
        # asking whether an action was authorised needs it.
        entry = audit_entry_for_event(tool_event(), outcome="accepted")
        assert entry["outcome"] == "accepted"

    def test_a_confirmation_carries_its_default_decision(self):
        event = tool_event(
            type="aaep:agent.awaiting.confirmation",
            default_decision="reject",
        )
        entry = audit_entry_for_event(event)
        assert entry["default_decision"] == "reject"


class TestWhatAnAuditRecordDoesNotCarry:
    """
    The half with teeth. An audit log is kept on purpose for years, so an
    identifier that reaches one is not a transient disclosure.
    """

    def test_the_patient_identifier_is_not_in_the_record(self):
        entry = audit_entry_for_event(tool_event())
        assert MRN not in str(entry)

    def test_the_args_summary_is_not_in_the_record(self):
        # The field PHI reaches first.
        entry = audit_entry_for_event(tool_event())
        assert "args_summary" not in entry
        assert "warfarin" not in str(entry)

    def test_no_summary_field_is_in_the_record(self):
        event = tool_event(
            summary_terse=f"Ordering for {MRN}",
            summary_detailed=f"Ordering warfarin 5mg for {MRN}",
        )
        entry = audit_entry_for_event(event)
        for key in ("summary_terse", "summary_normal", "summary_detailed"):
            assert key not in entry

    def test_a_confirmations_action_and_consequence_are_not_in_the_record(self):
        event = tool_event(
            type="aaep:agent.awaiting.confirmation",
            action=f"Order warfarin for {MRN}",
            consequence="The prescription is sent to the pharmacy.",
        )
        entry = audit_entry_for_event(event)
        assert "action" not in entry
        assert "consequence" not in entry
        assert MRN not in str(entry)

    def test_an_event_with_no_audit_metadata_still_produces_a_record(self):
        # A producer that forgot the metadata should still leave a trace that
        # the event happened. A record with gaps is better than no record.
        event = tool_event()
        del event["extensions"]
        entry = audit_entry_for_event(event)
        assert entry["event_id"]
        assert "purpose_of_use" not in entry

    def test_malformed_extensions_do_not_break_the_record(self):
        event = tool_event(extensions="not an object")
        assert audit_entry_for_event(event)["event_id"]


class TestTheSinks:

    def test_the_memory_sink_keeps_what_it_is_given(self):
        sink = MemoryAuditSink()
        assert record_event(sink, tool_event()) is True
        assert len(sink.entries) == 1

    def test_the_memory_sink_copies_rather_than_aliasing(self):
        # A caller that mutates the event afterwards must not change the
        # record already written.
        sink = MemoryAuditSink()
        record_event(sink, tool_event())
        sink.entries[0]["outcome"] = "tampered"
        record_event(sink, tool_event())
        assert sink.entries[1]["outcome"] == "emitted"

    def test_the_memory_sink_counts_what_it_drops(self):
        # A sink that quietly stops recording is worse than one that never
        # started, because the gap is invisible.
        sink = MemoryAuditSink(limit=2)
        for _ in range(5):
            record_event(sink, tool_event())
        assert len(sink.entries) == 2
        assert sink.dropped == 3

    def test_the_null_sink_discards_and_says_it_is_not_enabled(self):
        sink = NullAuditSink()
        assert record_event(sink, tool_event()) is True
        assert sink.enabled is False

    def test_the_null_sink_is_the_one_that_warns(self):
        warning = audit_coverage_warning(NullAuditSink())
        assert warning is not None
        assert "164.312(b)" in warning

    def test_a_working_sink_does_not_warn(self):
        assert audit_coverage_warning(MemoryAuditSink()) is None


class TestASinkFailureDoesNotStopTheAgent:
    """
    A producer that fails an agent run because the audit sink was briefly
    unavailable has turned an observability problem into a clinical one, and
    the person waiting on the agent pays for it.
    """

    def test_a_raising_sink_does_not_propagate(self):
        class Broken:
            enabled = True

            def record(self, entry):
                raise RuntimeError("the SIEM is down")

        assert record_event(Broken(), tool_event()) is False

    def test_the_failure_is_logged_loudly(self, caplog):
        class Broken:
            enabled = True

            def record(self, entry):
                raise RuntimeError("the SIEM is down")

        with caplog.at_level(logging.ERROR):
            record_event(Broken(), tool_event())
        assert any("audit" in r.message.lower() for r in caplog.records)
        assert any("gap is real" in r.message for r in caplog.records)

    @pytest.mark.parametrize("event", [
        {},
        {"type": "aaep:agent.tool.invoked"},
        {"extensions": None},
        {"producer": "not an object"},
    ])
    def test_an_odd_event_does_not_stop_the_record(self, event):
        sink = MemoryAuditSink()
        assert record_event(sink, event) is True
