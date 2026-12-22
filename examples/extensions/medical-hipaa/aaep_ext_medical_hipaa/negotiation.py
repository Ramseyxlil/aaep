# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Capability negotiation for the medical profile.

Chapter 5 defines a subscription handshake: a subscriber asks for the
capabilities it wants, and a producer answers with what it will honour,
which may be less. §5.3.4 is specific that the honoured set MUST NOT be more
permissive than the requested set, and the conformance suite checks it.

This extension adds capabilities to that handshake, and the direction of
"more permissive" is the whole reason it needs its own module. For an
ordinary capability, honouring less than was asked is a reduction in service.
Here it can be a reduction in safety, and which it is depends on the
capability:

    redaction_level      asking for "none" and being given "strict" is MORE
                         protective, and so is allowed even though it is not
                         what was asked. Asking for "strict" and being given
                         "none" is the one that must be refused.

    audit_metadata       a producer that will not emit it has to say so, so
                         the subscriber knows the audit trail has a hole in
                         it rather than discovering that later.

    purpose_of_use       a subscriber declares why it is accessing the data.
                         A producer may refuse a purpose it is not configured
                         for, and refusing is the safe direction.

So this is not a generic capability intersection with a medical label on it.
`negotiate` knows, per capability, which direction is safe, and refuses the
unsafe one rather than quietly producing a result that looks negotiated.

### What this does not do

It does not authenticate anybody. A subscriber saying `user_role:
"physician"` is making a claim, not proving one, and nothing in AAEP makes
that claim trustworthy. Chapter 10 §10.3 puts authentication at the transport
layer, and a deployment that treats `user_role` as an authorisation decision
has misread both this module and that chapter. What the field is for is the
audit trail: recording what the subscriber said it was, so a later review can
compare that to what the transport actually authenticated.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from aaep_ext_medical_hipaa.audit import PurposeOfUse
from aaep_ext_medical_hipaa.redaction import RedactionLevel

#: The extension's namespace in the handshake, per Chapter 7's naming rules.
EXTENSION_ID = "aaep-ext-medical-hipaa"

#: Redaction levels, ordered from least to most protective. The order is what
#: lets `negotiate` tell a safe substitution from an unsafe one.
_REDACTION_ORDER: tuple[str, ...] = (
    RedactionLevel.NONE.value,
    RedactionLevel.RELAXED.value,
    RedactionLevel.STRICT.value,
)


@dataclass(frozen=True)
class MedicalCapabilities:
    """
    What a subscriber asks for, or what a producer will honour.

    Every field has a safe default, so a subscriber that omits one is not
    silently opted out of protection. `redaction_level` defaults to strict
    and `audit_metadata` to required, because a medical deployment that
    forgot to ask for them still wants them.
    """

    #: How much PHI redaction to apply to human-readable fields.
    redaction_level: str = RedactionLevel.STRICT.value

    #: Whether events must carry `audit_metadata`.
    audit_metadata: bool = True

    #: Why the subscriber is accessing this data. A claim, not a credential.
    purpose_of_use: str = PurposeOfUse.TREATMENT.value

    #: The role the subscriber claims for its user. Also a claim; see the
    #: module docstring.
    user_role: str | None = None

    #: Whether the subscriber wants the medical risk classification applied
    #: to tool calls, which raises the risk level of clinical actions.
    medical_risk_classification: bool = True

    def to_dict(self) -> dict[str, object]:
        """The form that goes in a handshake message."""
        out: dict[str, object] = {
            "redaction_level": self.redaction_level,
            "audit_metadata": self.audit_metadata,
            "purpose_of_use": self.purpose_of_use,
            "medical_risk_classification": self.medical_risk_classification,
        }
        if self.user_role is not None:
            out["user_role"] = self.user_role
        return out

    @classmethod
    def from_dict(cls, data: object) -> "MedicalCapabilities":
        """
        Read capabilities from a handshake message.

        Anything missing or unrecognised takes the safe default rather than
        being rejected. A subscriber from a newer version of this extension
        will send fields this one does not know, and refusing the whole
        handshake over an unknown field is how a subscriber stops working
        against a producer that upgraded.
        """
        if not isinstance(data, dict):
            return cls()

        level = data.get("redaction_level")
        if not isinstance(level, str) or level not in _REDACTION_ORDER:
            level = RedactionLevel.STRICT.value

        purpose = data.get("purpose_of_use")
        if not isinstance(purpose, str) or not purpose:
            purpose = PurposeOfUse.TREATMENT.value

        role = data.get("user_role")
        if not isinstance(role, str) or not role:
            role = None

        audit = data.get("audit_metadata")
        risk = data.get("medical_risk_classification")

        return cls(
            redaction_level=level,
            audit_metadata=True if not isinstance(audit, bool) else audit,
            purpose_of_use=purpose,
            user_role=role,
            medical_risk_classification=(
                True if not isinstance(risk, bool) else risk
            ),
        )


@dataclass(frozen=True)
class NegotiationResult:
    """
    What a producer will honour, and what it refused.

    `honoured` is what to use. `refusals` names each capability the producer
    would not grant as asked and why, so the subscriber can tell the user
    rather than behaving differently with no explanation. `substitutions`
    names each one it granted differently in the safe direction.
    """

    honoured: MedicalCapabilities
    refusals: tuple[str, ...] = field(default_factory=tuple)
    substitutions: tuple[str, ...] = field(default_factory=tuple)

    @property
    def fully_honoured(self) -> bool:
        """Whether everything asked for was granted exactly."""
        return not self.refusals and not self.substitutions

    @property
    def acceptable(self) -> bool:
        """
        Whether a subscriber should proceed.

        A refusal of `audit_metadata` or a weakening of `redaction_level` is
        not something to proceed through quietly: in a medical deployment the
        first means the audit trail has a hole and the second means PHI may
        reach the stream. Both come back as refusals, and this is False.
        """
        return not self.refusals


def negotiate(
    requested: MedicalCapabilities,
    supported: MedicalCapabilities,
    *,
    allowed_purposes: tuple[str, ...] | None = None,
) -> NegotiationResult:
    """
    Work out what a producer will honour, per Chapter 5 §5.3.4.

    `requested` is what the subscriber asked for. `supported` is the most the
    producer can do. `allowed_purposes` restricts which purposes of use this
    producer is configured to serve; None allows any.

    The rule §5.3.4 states is that the honoured set must not be more
    permissive than the requested set. For `redaction_level` that reads
    backwards unless you notice which direction permissive runs in: a
    subscriber asking for no redaction and being given strict redaction has
    been granted *less* than it asked for, and that is the safe direction, so
    it is allowed and recorded as a substitution. The reverse is refused.
    """
    refusals: list[str] = []
    substitutions: list[str] = []

    # Redaction. More protective than asked is fine; less is not.
    wanted_level = requested.redaction_level
    producer_level = supported.redaction_level
    wanted_rank = _REDACTION_ORDER.index(wanted_level)
    producer_rank = _REDACTION_ORDER.index(producer_level)

    if producer_rank >= wanted_rank:
        honoured_level = producer_level
        if producer_rank > wanted_rank:
            substitutions.append(
                f"redaction_level: asked for {wanted_level!r}, honouring "
                f"{producer_level!r}, which is more protective. Permitted "
                "under Chapter 5 §5.3.4: the honoured set is less permissive "
                "than the requested set, not more."
            )
    else:
        honoured_level = producer_level
        refusals.append(
            f"redaction_level: asked for {wanted_level!r}, this producer can "
            f"only do {producer_level!r}. That is more permissive than was "
            "asked, which §5.3.4 forbids, and in this profile it means PHI "
            "may reach the event stream. Do not proceed without deciding "
            "that is acceptable."
        )

    # Audit metadata. A producer that will not emit it has to say so.
    honoured_audit = requested.audit_metadata and supported.audit_metadata
    if requested.audit_metadata and not supported.audit_metadata:
        refusals.append(
            "audit_metadata: asked for, and this producer does not emit it. "
            "The audit trail will have a hole in it for this session."
        )

    # Risk classification. Refusing it means clinical tool calls are not
    # raised to the risk level this profile assigns them, which changes
    # whether the user is asked before an action.
    honoured_risk = (
        requested.medical_risk_classification
        and supported.medical_risk_classification
    )
    if (
        requested.medical_risk_classification
        and not supported.medical_risk_classification
    ):
        refusals.append(
            "medical_risk_classification: asked for, and this producer does "
            "not apply it. Clinical tool calls will carry their ordinary risk "
            "level, so some will not raise a confirmation that this profile "
            "would have raised."
        )

    # Purpose of use. A producer may refuse one it is not configured for, and
    # refusing is the safe direction.
    honoured_purpose = requested.purpose_of_use
    if (
        allowed_purposes is not None
        and requested.purpose_of_use not in allowed_purposes
    ):
        honoured_purpose = supported.purpose_of_use
        refusals.append(
            f"purpose_of_use: {requested.purpose_of_use!r} is not one this "
            f"producer serves ({', '.join(allowed_purposes)})."
        )

    honoured = MedicalCapabilities(
        redaction_level=honoured_level,
        audit_metadata=honoured_audit,
        purpose_of_use=honoured_purpose,
        user_role=requested.user_role,
        medical_risk_classification=honoured_risk,
    )
    return NegotiationResult(
        honoured=honoured,
        refusals=tuple(refusals),
        substitutions=tuple(substitutions),
    )


def subscription_request_extension(
    capabilities: MedicalCapabilities,
) -> dict[str, object]:
    """
    The extension block for a `subscription.request`.

    Namespaced under the extension id, per Chapter 7: an extension that puts
    its fields at the top level of a handshake message collides with the core
    protocol and with every other extension.
    """
    return {EXTENSION_ID: capabilities.to_dict()}


def subscription_accepted_extension(
    result: NegotiationResult,
) -> dict[str, object]:
    """
    The extension block for a `subscription.accepted`.

    Carries the refusals and substitutions as well as the honoured set. A
    producer that returns only the honoured set leaves the subscriber to work
    out by comparison what it did not get, and a subscriber that has to infer
    a refusal is a subscriber that will not tell its user about one.
    """
    block: dict[str, object] = {
        "honoured": result.honoured.to_dict(),
    }
    if result.refusals:
        block["refusals"] = list(result.refusals)
    if result.substitutions:
        block["substitutions"] = list(result.substitutions)
    return {EXTENSION_ID: block}


def capabilities_from_request(message: object) -> MedicalCapabilities:
    """
    Read this extension's capabilities out of a `subscription.request`.

    A message with no extension block, or one from a subscriber that does not
    know this extension, yields the safe defaults rather than nothing: a
    subscriber that did not ask for redaction in a medical deployment still
    gets it.
    """
    if not isinstance(message, dict):
        return MedicalCapabilities()
    extensions = message.get("extensions")
    if not isinstance(extensions, dict):
        return MedicalCapabilities()
    return MedicalCapabilities.from_dict(extensions.get(EXTENSION_ID))
