# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
audit.py: HIPAA-aligned audit metadata helpers.

Builds the `ext_medical_hipaa.audit_metadata` envelope field documented in
the extension. Uses HL7 Purpose-of-Use codes for the `purpose_of_use` field
so output is compatible with existing healthcare audit infrastructure.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Protocol

logger = logging.getLogger("aaep_ext_medical_hipaa.audit")


class PurposeOfUse(str, Enum):
    """
    HL7 v3 PurposeOfUse codes (subset).

    Full code system at:
        https://terminology.hl7.org/CodeSystem-v3-PurposeOfUse.html

    Use the most specific value that applies. TREATMENT is the most common
    in clinical AI contexts.
    """

    TREATMENT = "treatment"
    PAYMENT = "payment"
    OPERATIONS = "operations"
    RESEARCH = "research"
    PUBLIC_HEALTH = "public_health"
    QUALITY_ASSURANCE = "quality_assurance"
    DISCLOSURE = "disclosure"
    EMERGENCY = "emergency"


def hash_patient_identifier(
    patient_id: str,
    *,
    salt: str | None = None,
) -> str:
    """
    Hash a patient identifier for audit logging.

    Returns a string of the form "sha256:<64-hex-chars>".

    The salt (if provided) is mixed into the hash. Using a per-deployment
    salt prevents cross-deployment correlation of the same patient.

    NOTE: This does not anonymize the patient: the same ID always produces
    the same hash. The purpose is to obscure the raw identifier in logs
    while preserving deterministic correlation for audit queries.
    """
    if not patient_id:
        return "sha256:" + "0" * 64

    h = hashlib.sha256()
    if salt is not None:
        h.update(salt.encode("utf-8"))
        h.update(b":")
    h.update(patient_id.encode("utf-8"))
    return f"sha256:{h.hexdigest()}"


def audit_metadata_for(
    *,
    purpose_of_use: PurposeOfUse | str,
    user_role: str,
    patient_identifier: str | None = None,
    patient_id_salt: str | None = None,
    minimum_necessary: bool = True,
    session_correlation_id: str | None = None,
    additional_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Build a HIPAA-aligned audit metadata block.

    Returns a dict suitable for inclusion in an AAEP event's
    `ext_medical_hipaa.audit_metadata` field.

    Args:
        purpose_of_use: HL7 purpose-of-use code (use PurposeOfUse enum)
        user_role: Role of the user driving the agent (e.g., "physician",
                   "nurse", "pharmacist", "patient")
        patient_identifier: Optional patient ID to hash for audit correlation
        patient_id_salt: Per-deployment salt for the patient ID hash
        minimum_necessary: Producer's assertion that this is the minimum
                           PHI access required for the task (per HIPAA)
        session_correlation_id: Optional ID linking related events;
                                auto-generated if not provided
        additional_context: Extra fields to include (e.g., facility_id, role_specialty)

    Returns:
        A dict with the audit metadata fields.

    Example
        >>> meta = audit_metadata_for(
        ...     purpose_of_use=PurposeOfUse.TREATMENT,
        ...     user_role="physician",
        ...     patient_identifier="MRN12345678",
        ...     patient_id_salt="hospital-deployment-2026",
        ... )
        >>> meta["purpose_of_use"]
        'treatment'
        >>> meta["minimum_necessary"]
        True
        >>> meta["patient_identifier_hash"].startswith("sha256:")
        True
    """
    purpose_str = (
        purpose_of_use.value
        if isinstance(purpose_of_use, PurposeOfUse)
        else str(purpose_of_use)
    )

    metadata: dict[str, Any] = {
        "purpose_of_use": purpose_str,
        "user_role": user_role,
        "minimum_necessary": bool(minimum_necessary),
        "session_correlation_id": (
            session_correlation_id
            or f"audit-{uuid.uuid4()}"
        ),
        "audit_timestamp": datetime.now(timezone.utc).isoformat(),
    }

    if patient_identifier is not None:
        metadata["patient_identifier_hash"] = hash_patient_identifier(
            patient_identifier,
            salt=patient_id_salt,
        )

    if additional_context:
        # Don't allow override of standard fields
        protected = set(metadata.keys())
        safe_extras = {
            k: v for k, v in additional_context.items()
            if k not in protected
        }
        metadata.update(safe_extras)

    return metadata


# === Audit log integration, added in extension 1.0 ===
#
# audit_metadata_for builds a block to put on an event. That is half of what
# HIPAA's audit requirement asks for: §164.312(b) requires a mechanism that
# records and examines activity in systems containing PHI, and a field on an
# event that nobody writes down is not a record.
#
# What follows is the other half: somewhere for those records to go. Not a
# logging framework, and deliberately not: every deployment already has one,
# and an extension that brings its own is an extension that has to be fought.
# This is an interface and two implementations, so a producer can wire its own
# sink in with ten lines and so the tests have something to assert against.


class AuditSink(Protocol):
    """
    Where audit records go.

    Implement this against whatever the deployment already uses: a SIEM, a
    database table, a syslog facility, an append-only file on a volume
    somebody else backs up. The two implementations below are a null sink and
    an in-memory one, which is what the tests use.

    `record` must not raise. A producer that fails an agent run because the
    audit sink was briefly unavailable has turned an observability problem
    into a clinical one, and the person waiting on the agent is the one who
    pays for it. Report the failure some other way, through the sink's own
    error channel or a counter, and let the run continue. HIPAA requires an
    audit mechanism, not an audit mechanism that can stop care.
    """

    def record(self, entry: dict[str, Any]) -> None:
        """Persist one audit record. Must not raise."""


class NullAuditSink:
    """
    Discards every record.

    The default, and a deliberate one. A producer that has not been given a
    sink is a producer nobody has configured for audit, and inventing a
    destination for PHI-adjacent records is worse than discarding them: a file
    this extension chose would be a file nobody knows to protect, back up or
    rotate.

    `enabled` is False, so a producer can check and warn rather than believing
    it has an audit trail.
    """

    enabled = False

    def record(self, entry: dict[str, Any]) -> None:
        return None


class MemoryAuditSink:
    """
    Keeps records in a list. For tests, and for a development run.

    Not for production: it grows without bound and it goes away with the
    process, which is the opposite of what an audit trail is for.
    """

    enabled = True

    def __init__(self, *, limit: int = 10_000) -> None:
        self.entries: list[dict[str, Any]] = []
        self.dropped = 0
        self._limit = limit

    def record(self, entry: dict[str, Any]) -> None:
        if len(self.entries) >= self._limit:
            # Counted, not silent. A sink that quietly stops recording is
            # worse than one that never started, because the gap is invisible.
            self.dropped += 1
            return
        self.entries.append(dict(entry))


def audit_entry_for_event(
    event: dict[str, Any],
    *,
    outcome: str = "emitted",
    sink_note: str | None = None,
) -> dict[str, Any]:
    """
    Build one audit record from an AAEP event.

    What goes in is what a later review needs in order to answer "who did
    what, to whose record, when, and did it succeed": the event's identity,
    its type, the audit metadata the producer attached, and the outcome.

    What stays out is the event's human-readable text. Every summary field,
    `args_summary` and the confirmation's action and consequence are
    excluded, because those are the fields PHI reaches first and an audit log
    is a durable copy. The event id is recorded instead, so a reviewer who
    needs the text can go and find it in a system that is supposed to hold it.

    `outcome` follows the shape of the event: "emitted" for an ordinary
    event, "accepted" or "rejected" for an answered confirmation, "timeout"
    for one that was not answered. A reviewer asking whether an action was
    authorised needs that, and it is the one field an audit log cannot
    reconstruct afterwards.
    """
    extensions = event.get("extensions")
    extensions = extensions if isinstance(extensions, dict) else {}
    namespaced = extensions.get("aaep-ext-medical-hipaa")
    namespaced = namespaced if isinstance(namespaced, dict) else {}
    metadata = namespaced.get("audit_metadata")
    metadata = metadata if isinstance(metadata, dict) else {}

    entry: dict[str, Any] = {
        "audit_timestamp": datetime.now(timezone.utc).isoformat(),
        "event_id": event.get("event_id"),
        "session_id": event.get("session_id"),
        "event_type": event.get("type"),
        "event_timestamp": event.get("timestamp"),
        "outcome": outcome,
    }

    producer = event.get("producer")
    if isinstance(producer, dict):
        entry["agent_id"] = producer.get("agent_id")
        entry["agent_version"] = producer.get("agent_version")

    # The audit metadata the producer attached, carried through as it was.
    for key in (
        "purpose_of_use", "user_role", "minimum_necessary",
        "patient_identifier_hash", "session_correlation_id",
    ):
        if key in metadata:
            entry[key] = metadata[key]

    # A tool call is what a reviewer is usually looking for, and the tool's
    # name is not PHI. Its arguments are, so they are not here.
    if event.get("type") in (
        "aaep:agent.tool.invoked", "aaep:agent.tool.completed",
    ):
        entry["tool"] = event.get("tool") or event.get("tool_name")
        entry["tool_call_id"] = event.get("tool_call_id")
        for key in ("risk_level", "irreversible", "status"):
            if key in event:
                entry[key] = event[key]

    if event.get("type") == "aaep:agent.awaiting.confirmation":
        for key in ("risk_level", "irreversible", "default_decision"):
            if key in event:
                entry[key] = event[key]

    if sink_note:
        entry["note"] = sink_note

    return entry


def record_event(
    sink: AuditSink,
    event: dict[str, Any],
    *,
    outcome: str = "emitted",
) -> bool:
    """
    Write one event's audit record, and never raise.

    Returns True if the sink accepted it. A False means the record did not
    land, and the caller should surface that somewhere a human looks, but it
    must not stop the agent: see the note on AuditSink.record.
    """
    try:
        sink.record(audit_entry_for_event(event, outcome=outcome))
        return True
    except Exception:  # noqa: BLE001 - see the note on AuditSink.record
        logger.exception(
            "The audit sink refused a record for event %s. The agent run "
            "continues: an audit failure must not become a clinical one. "
            "This gap is real and needs attention.",
            event.get("event_id"),
        )
        return False


def audit_coverage_warning(sink: AuditSink) -> str | None:
    """
    A warning to log at startup when there is no real audit trail.

    Returns None when the sink says it is enabled. A producer running in a
    medical deployment with the null sink has no audit trail at all, and
    §164.312(b) requires one, so it should be told once at startup rather
    than discovering it during a review.
    """
    if getattr(sink, "enabled", True):
        return None
    return (
        "No audit sink is configured, so no audit records are being kept. "
        "HIPAA §164.312(b) requires a mechanism that records and examines "
        "activity in systems containing PHI. Pass an AuditSink that writes "
        "somewhere this deployment protects, retains and reviews."
    )
