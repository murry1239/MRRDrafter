"""MedDRA coding service hook.

In v0.1, no local MedDRA dictionary file is bundled; LLM-proposed LLT/PT terms
are surfaced strictly as unverified reviewer suggestions (without fabricating
numeric codes). When a licensed MedDRA ASCII/CSV dictionary is added later,
`LocalMedDRADictionary` can be plugged in here without modifying extraction or UI code.
"""

from __future__ import annotations

from app.schemas.e2b_r3 import MedDRACoding


def normalize_meddra_coding(coding: MedDRACoding) -> MedDRACoding:
    """Ensure LLM-suggested MedDRA codes are explicitly marked as unverified."""
    if coding.coding_source == "llm_suggested":
        coding.verified_by_reviewer = False
        # Do not trust LLM-invented numeric MedDRA codes when no local dictionary exists
        if not coding.version:
            coding.selected_llt_code = None
            coding.selected_pt_code = None
            for cand in coding.candidates:
                cand.llt_code = None
                cand.pt_code = None
    return coding
