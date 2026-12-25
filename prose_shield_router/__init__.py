"""ProseShieldRouter: Clean-room epistemic indexing and boundary-preserving audit engine for scientific Discussion drafting."""

from __future__ import annotations

from .claim_evidence_index import (
    ClaimEvidenceIndexer,
    EpistemicTier,
    ExtractedCue,
    IndexedCorpus,
    MaterialRole,
    TextChunk,
    normalize_whitespace,
    scan_boilerplate_phrases,
)
from .draft_sync_emitter import (
    MAX_RESULT_BYTES,
    AdversarialSelfTestRunner,
    DraftSyncEmitter,
)
from .hedging_boundary_check import (
    AuditReport,
    GateCode,
    GateVerdict,
    HedgingBoundaryChecker,
)

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "MAX_RESULT_BYTES",
    "EpistemicTier",
    "MaterialRole",
    "TextChunk",
    "ExtractedCue",
    "IndexedCorpus",
    "ClaimEvidenceIndexer",
    "GateCode",
    "GateVerdict",
    "AuditReport",
    "HedgingBoundaryChecker",
    "DraftSyncEmitter",
    "AdversarialSelfTestRunner",
    "normalize_whitespace",
    "scan_boilerplate_phrases",
]
