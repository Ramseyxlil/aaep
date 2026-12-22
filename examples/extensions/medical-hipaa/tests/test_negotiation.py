# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for medical capability negotiation.

The rule being tested is Chapter 5 §5.3.4: the honoured capability set must
not be more permissive than the requested set. For an ordinary capability
that reads straightforwardly. For `redaction_level` it reads backwards until
you notice which direction permissive runs in, and getting it backwards means
a producer that was asked for strict redaction and gave none looks like it
negotiated correctly.
"""

import pytest

from aaep_ext_medical_hipaa.negotiation import (
    EXTENSION_ID,
    MedicalCapabilities,
    capabilities_from_request,
    negotiate,
    subscription_accepted_extension,
    subscription_request_extension,
)


class TestTheDefaults:
    """
    A subscriber that forgot to ask still gets protection. A medical
    deployment where omitting a field means opting out of redaction is a
    deployment where somebody will omit it.
    """

    def test_redaction_defaults_to_strict(self):
        assert MedicalCapabilities().redaction_level == "strict"

    def test_audit_metadata_defaults_to_required(self):
        assert MedicalCapabilities().audit_metadata is True

    def test_risk_classification_defaults_to_on(self):
        assert MedicalCapabilities().medical_risk_classification is True

    def test_an_empty_request_gets_the_defaults(self):
        caps = MedicalCapabilities.from_dict({})
        assert caps.redaction_level == "strict"
        assert caps.audit_metadata is True

    def test_a_request_that_is_not_an_object_gets_the_defaults(self):
        assert MedicalCapabilities.from_dict("strict").redaction_level == "strict"

    def test_an_unrecognised_redaction_level_falls_back_to_strict(self):
        # Not rejected: a subscriber from a newer version of this extension
        # may send a level this one does not know, and refusing the handshake
        # over it is how a subscriber stops working against an upgraded
        # producer. Falling back to strict is the safe reading.
        caps = MedicalCapabilities.from_dict({"redaction_level": "paranoid"})
        assert caps.redaction_level == "strict"

    def test_an_unknown_field_does_not_break_the_handshake(self):
        caps = MedicalCapabilities.from_dict({
            "redaction_level": "relaxed",
            "some_field_from_a_later_version": True,
        })
        assert caps.redaction_level == "relaxed"


class TestRedactionIsAsymmetric:
    """
    The direction that matters. More protective than asked is permitted; less
    is refused.
    """

    def test_more_protective_than_asked_is_permitted(self):
        result = negotiate(
            MedicalCapabilities(redaction_level="none"),
            MedicalCapabilities(redaction_level="strict"),
        )
        assert result.acceptable
        assert result.honoured.redaction_level == "strict"

    def test_more_protective_is_recorded_as_a_substitution(self):
        result = negotiate(
            MedicalCapabilities(redaction_level="none"),
            MedicalCapabilities(redaction_level="strict"),
        )
        assert result.substitutions
        assert not result.refusals
        assert "more protective" in result.substitutions[0]

    def test_less_protective_than_asked_is_refused(self):
        result = negotiate(
            MedicalCapabilities(redaction_level="strict"),
            MedicalCapabilities(redaction_level="none"),
        )
        assert not result.acceptable
        assert "more permissive" in result.refusals[0]

    def test_the_refusal_says_what_it_means_for_phi(self):
        result = negotiate(
            MedicalCapabilities(redaction_level="strict"),
            MedicalCapabilities(redaction_level="relaxed"),
        )
        assert "PHI" in result.refusals[0]

    def test_exactly_what_was_asked_is_neither(self):
        result = negotiate(
            MedicalCapabilities(redaction_level="relaxed"),
            MedicalCapabilities(redaction_level="relaxed"),
        )
        assert result.fully_honoured

    @pytest.mark.parametrize("asked,offered,ok", [
        ("none", "none", True),
        ("none", "relaxed", True),
        ("none", "strict", True),
        ("relaxed", "relaxed", True),
        ("relaxed", "strict", True),
        ("relaxed", "none", False),
        ("strict", "strict", True),
        ("strict", "relaxed", False),
        ("strict", "none", False),
    ])
    def test_every_combination(self, asked, offered, ok):
        result = negotiate(
            MedicalCapabilities(redaction_level=asked),
            MedicalCapabilities(redaction_level=offered),
        )
        assert result.acceptable is ok


class TestAuditMetadata:

    def test_a_producer_that_will_not_emit_it_says_so(self):
        result = negotiate(
            MedicalCapabilities(audit_metadata=True),
            MedicalCapabilities(audit_metadata=False),
        )
        assert not result.acceptable
        assert any("hole in it" in r for r in result.refusals)

    def test_a_subscriber_that_does_not_want_it_is_not_forced(self):
        result = negotiate(
            MedicalCapabilities(audit_metadata=False),
            MedicalCapabilities(audit_metadata=True),
        )
        assert result.honoured.audit_metadata is False
        assert result.acceptable

    def test_both_wanting_it_honours_it(self):
        result = negotiate(MedicalCapabilities(), MedicalCapabilities())
        assert result.honoured.audit_metadata is True


class TestRiskClassification:

    def test_a_producer_that_does_not_apply_it_says_what_that_costs(self):
        result = negotiate(
            MedicalCapabilities(medical_risk_classification=True),
            MedicalCapabilities(medical_risk_classification=False),
        )
        assert not result.acceptable
        assert any("confirmation" in r for r in result.refusals)


class TestPurposeOfUse:

    def test_an_allowed_purpose_is_honoured(self):
        result = negotiate(
            MedicalCapabilities(purpose_of_use="research"),
            MedicalCapabilities(purpose_of_use="treatment"),
            allowed_purposes=("treatment", "research"),
        )
        assert result.honoured.purpose_of_use == "research"
        assert result.acceptable

    def test_a_purpose_the_producer_does_not_serve_is_refused(self):
        result = negotiate(
            MedicalCapabilities(purpose_of_use="research"),
            MedicalCapabilities(purpose_of_use="treatment"),
            allowed_purposes=("treatment",),
        )
        assert not result.acceptable
        assert "research" in result.refusals[0]

    def test_no_restriction_allows_anything(self):
        result = negotiate(
            MedicalCapabilities(purpose_of_use="anything"),
            MedicalCapabilities(),
        )
        assert result.honoured.purpose_of_use == "anything"


class TestTheUserRoleIsNotAuthorisation:

    def test_the_role_is_carried_through_unchanged(self):
        # Carried for the audit trail, so a later review can compare what the
        # subscriber claimed against what the transport authenticated. It is
        # not checked here because nothing in AAEP makes the claim
        # trustworthy; Chapter 10 §10.3 puts authentication at the transport.
        result = negotiate(
            MedicalCapabilities(user_role="physician"),
            MedicalCapabilities(),
        )
        assert result.honoured.user_role == "physician"

    def test_a_role_nobody_has_heard_of_is_still_carried(self):
        result = negotiate(
            MedicalCapabilities(user_role="sorcerer"),
            MedicalCapabilities(),
        )
        assert result.honoured.user_role == "sorcerer"


class TestTheHandshakeBlocks:

    def test_the_request_block_is_namespaced(self):
        block = subscription_request_extension(MedicalCapabilities())
        assert list(block) == [EXTENSION_ID]

    def test_the_namespace_is_the_extension_id(self):
        assert EXTENSION_ID == "aaep-ext-medical-hipaa"

    def test_the_request_carries_every_capability(self):
        block = subscription_request_extension(
            MedicalCapabilities(user_role="nurse"),
        )[EXTENSION_ID]
        for key in ("redaction_level", "audit_metadata", "purpose_of_use",
                    "medical_risk_classification", "user_role"):
            assert key in block

    def test_a_missing_role_is_omitted_rather_than_sent_as_null(self):
        block = subscription_request_extension(MedicalCapabilities())[EXTENSION_ID]
        assert "user_role" not in block

    def test_the_accepted_block_carries_the_refusals(self):
        # A producer that returns only the honoured set leaves the subscriber
        # to work out by comparison what it did not get, and a subscriber that
        # has to infer a refusal will not tell its user about one.
        result = negotiate(
            MedicalCapabilities(redaction_level="strict"),
            MedicalCapabilities(redaction_level="none"),
        )
        block = subscription_accepted_extension(result)[EXTENSION_ID]
        assert "refusals" in block
        assert block["refusals"]

    def test_the_accepted_block_carries_the_substitutions(self):
        result = negotiate(
            MedicalCapabilities(redaction_level="none"),
            MedicalCapabilities(redaction_level="strict"),
        )
        block = subscription_accepted_extension(result)[EXTENSION_ID]
        assert "substitutions" in block

    def test_a_clean_negotiation_carries_neither(self):
        result = negotiate(MedicalCapabilities(), MedicalCapabilities())
        block = subscription_accepted_extension(result)[EXTENSION_ID]
        assert "refusals" not in block
        assert "substitutions" not in block

    def test_reading_a_request_round_trips(self):
        caps = MedicalCapabilities(
            redaction_level="relaxed", user_role="pharmacist",
        )
        message = {
            "type": "aaep:subscription.request",
            "extensions": subscription_request_extension(caps),
        }
        assert capabilities_from_request(message) == caps

    def test_a_request_with_no_extension_block_gets_the_defaults(self):
        caps = capabilities_from_request({"type": "aaep:subscription.request"})
        assert caps.redaction_level == "strict"

    def test_a_request_from_a_subscriber_that_does_not_know_this_extension(self):
        # It still gets redaction. In a medical deployment, a subscriber that
        # has not heard of this extension is the one most in need of it.
        message = {
            "type": "aaep:subscription.request",
            "extensions": {"some-other-extension": {"x": 1}},
        }
        assert capabilities_from_request(message).redaction_level == "strict"

    def test_a_malformed_message_gets_the_defaults(self):
        assert capabilities_from_request(None).redaction_level == "strict"
        assert capabilities_from_request([]).redaction_level == "strict"
