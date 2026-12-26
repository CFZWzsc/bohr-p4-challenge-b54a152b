"""TaolunGuard: clean-room epistemic routing and non-blocking fidelity engine for Discussion drafting."""
from __future__ import annotations

__all__ = [
    "__version__",
    "CorpusHarvester",
    "HarvestEnvelope",
    "EpistemicRouter",
    "EpistemicTier",
    "EpistemicLedger",
    "ProseFidelityInspector",
    "InspectionSummary",
    "BriefWriter",
    "ContractFinalizer",
]

__version__ = "2.0.0"

from .bundle_emitter import BriefWriter, ContractFinalizer
from .draft_inspector import InspectionSummary, ProseFidelityInspector
from .epistemic_classifier import EpistemicLedger, EpistemicRouter, EpistemicTier
from .source_harvest import CorpusHarvester, HarvestEnvelope
