# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Medical HIPAA-Aware Extension for AAEP.

Provides PHI redaction, BAA capability negotiation, medical-domain risk
classification, and HL7-aligned audit metadata helpers.

Public API:

    from aaep_ext_medical_hipaa import (
        redact_phi,                  # Apply PHI redaction to a string
        RedactionLevel,              # Strictness enum
        classify_medical_risk,       # Get risk assessment for a tool
        MedicalRiskAssessment,       # Risk outcome dataclass
        audit_metadata_for,          # Build audit metadata block
        hash_patient_identifier,     # Hash an MRN for audit logs
        PurposeOfUse,                # HL7 purpose-of-use codes
    )

See README.md for usage examples and compliance scope notes.
"""

from __future__ import annotations

__version__ = "1.1.1"
__author__ = "Abdulrafiu Izuafa"
__email__ = "Abdulrafiu@izusoft.tech"
__license__ = "MIT"
__aaep_spec_version__ = "1.1.0"
__extension_id__ = "aaep-ext-medical-hipaa"


from aaep_ext_medical_hipaa.redaction import (
    RedactionLevel,
    redact_phi,
    is_likely_phi,
    PHI_PATTERNS,
    SAFE_HARBOR_CATEGORIES,
    safe_harbor_coverage,
)
from aaep_ext_medical_hipaa.risk_classification import (
    MedicalRiskAssessment,
    classify_medical_risk,
    load_risk_table,
)
from aaep_ext_medical_hipaa.audit import (
    PurposeOfUse,
    audit_metadata_for,
    hash_patient_identifier,
    AuditSink,
    MemoryAuditSink,
    NullAuditSink,
    audit_coverage_warning,
    audit_entry_for_event,
    record_event,
)
from aaep_ext_medical_hipaa.negotiation import (
    EXTENSION_ID,
    MedicalCapabilities,
    NegotiationResult,
    capabilities_from_request,
    negotiate,
    subscription_accepted_extension,
    subscription_request_extension,
)


__all__ = [
    "__version__",
    "__author__",
    "__email__",
    "__license__",
    "__aaep_spec_version__",
    "__extension_id__",
    # Redaction
    "redact_phi",
    "is_likely_phi",
    "RedactionLevel",
    "PHI_PATTERNS",
    # Risk
    "classify_medical_risk",
    "MedicalRiskAssessment",
    "load_risk_table",
    # Safe Harbor coverage, added in extension 1.0. Read this before
    # relying on the redaction: six of eighteen identifier categories
    # cannot be addressed by pattern matching, and the table says so.
    "SAFE_HARBOR_CATEGORIES",
    "safe_harbor_coverage",
    # Audit
    "audit_metadata_for",
    "hash_patient_identifier",
    # Audit log integration, added in extension 1.0. A field on an event
    # that nobody writes down is not a record.
    "AuditSink",
    "NullAuditSink",
    "MemoryAuditSink",
    "audit_entry_for_event",
    "record_event",
    "audit_coverage_warning",
    # Capability negotiation, added in extension 1.0
    "EXTENSION_ID",
    "MedicalCapabilities",
    "NegotiationResult",
    "negotiate",
    "capabilities_from_request",
    "subscription_request_extension",
    "subscription_accepted_extension",
    "PurposeOfUse",
]
