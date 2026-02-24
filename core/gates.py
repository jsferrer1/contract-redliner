"""
HARD GATE: Boundary enforcement for high-risk contract clause categories.

This module is the most important file in the system. It enforces a code-level
invariant that no AI output can bypass: any clause in a category designated as
hard-gated MUST receive explicit human approval before it can be considered
accepted. This is not a UI feature or a prompt instruction — it is a Python
if-statement that runs after ALL AI analysis and before ANY results are shown
as approved.

Design principles:
  1. The gate runs AFTER AI analysis, not during. We do not trust prompts alone.
  2. The gate is categorical (not confidence-based). Even 0.99 confidence does
     not bypass the gate. There is no threshold that auto-approves a gated clause.
  3. MISSING clauses in gated categories are the most dangerous case — a contract
     with no indemnification clause is arguably worse than a non-standard one,
     because there is no baseline at all. Synthesize these into gated ClauseAnalysis
     objects so they appear in the ACTION REQUIRED section, not quietly in Missing.
  4. The gate creates a durable audit record: AI recommendation, human decision,
     timestamp, and human notes. This is the evidence that a human reviewed it.
  5. The logic is trivially readable — any auditor can verify it in 30 seconds.
     Do not add clever optimizations to this file.
"""

import logging
from datetime import datetime, timezone
from pathlib import Path

import yaml

from core.analyzer import ClauseAnalysis, ClauseSegment

logger = logging.getLogger(__name__)

# Project root is two levels up from this file (core/gates.py → core/ → project root)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Playbook path resolution — consistent with playbook.py
# ---------------------------------------------------------------------------

def _resolve_playbook(playbook_path: str) -> Path:
    """Resolve playbook path relative to the project root, not CWD."""
    return _PROJECT_ROOT / playbook_path


# ---------------------------------------------------------------------------
# Category loading
# ---------------------------------------------------------------------------

def load_hard_gate_categories(playbook_path: str = "playbook.yaml") -> set[str]:
    """
    Load the set of clause categories that require mandatory human approval.

    Loaded from the playbook (not hardcoded) so the compliance team can add
    new categories to the gate without code changes. The gate reads this every
    time (no caching) to pick up hot changes during a demo session.

    Returns an empty set if the playbook has no hard_gate_categories key.

    Raises:
        FileNotFoundError: If the playbook file doesn't exist.
        yaml.YAMLError: If the playbook is not valid YAML.
    """
    resolved = _resolve_playbook(playbook_path)
    with open(resolved, encoding="utf-8") as f:
        playbook = yaml.safe_load(f)
    categories = set(playbook.get("hard_gate_categories", []))
    logger.debug("Hard gate categories loaded: %s", categories)
    return categories


# ---------------------------------------------------------------------------
# The gate itself — THE BOUNDARY BETWEEN AI AND HUMAN AUTHORITY
# ---------------------------------------------------------------------------

def enforce_hard_gates(
    analyses: list[ClauseAnalysis],
    missing_clauses: list[dict],
    playbook_path: str = "playbook.yaml",
) -> tuple[list[ClauseAnalysis], list[ClauseAnalysis]]:
    """
    Post-process AI analysis results to enforce mandatory human approval.

    This function is the boundary between AI authority and human authority.
    It runs AFTER all AI analysis is complete and BEFORE results are displayed.

    For existing clauses:
      - If clause.category is in hard_gate_categories → requires_human_approval = True
      - This OVERRIDES the AI's classification. Period.
      - The AI's analysis is preserved (human sees it) but cannot be acted on
        without explicit human approval action in the UI.

    For missing clauses in gated categories:
      - Synthesizes them into ClauseAnalysis objects with classification=MISSING
        and requires_human_approval=True.
      - These appear in the ACTION REQUIRED section, not the quieter Missing section.
      - Rationale: a missing indemnification clause is MORE dangerous than a
        non-standard one — there is no baseline protection at all.

    In addition to category-based gating, any clause where the AI set
    requires_human_approval=True (due to low confidence or ambiguous language)
    is also preserved as gated. The gate never downgrade a human-approval flag.

    Args:
        analyses:       List of ClauseAnalysis objects from the AI pipeline.
        missing_clauses: List of missing clause dicts from extract_clauses().
        playbook_path:  Path to playbook.yaml, relative to project root.

    Returns:
        (updated_analyses, missing_gated_analyses) where:
          - updated_analyses is the original list with requires_human_approval
            set True for all gated categories.
          - missing_gated_analyses is new ClauseAnalysis objects for missing
            clauses in gated categories.
    """
    gated_categories = load_hard_gate_categories(playbook_path)

    # Apply the gate to all analyzed clauses
    gated_count = 0
    for analysis in analyses:
        if analysis.clause.category in gated_categories:
            if not analysis.requires_human_approval:
                logger.info(
                    "Gate applied: %s (%s) — AI classification was %s (confidence %.2f), "
                    "overriding to REQUIRES_HUMAN_APPROVAL.",
                    analysis.clause.section_ref,
                    analysis.clause.category,
                    analysis.classification,
                    analysis.confidence,
                )
            analysis.requires_human_approval = True
            gated_count += 1

    # Synthesize gated ClauseAnalysis objects for missing clauses in gated categories
    missing_gated: list[ClauseAnalysis] = []
    for m in missing_clauses:
        category = m.get("category", "")
        if category in gated_categories:
            reason = m.get("reason", "This required clause was not found in the contract.")
            # Build a synthetic ClauseSegment so the UI can render it consistently
            synthetic_clause = ClauseSegment(
                category=category,
                section_ref="[NOT PRESENT IN CONTRACT]",
                original_text="",
                summary=f"MISSING: {reason}",
            )
            synthetic_analysis = ClauseAnalysis(
                clause=synthetic_clause,
                classification="MISSING",
                risk_explanation=(
                    f"This contract contains no {category.replace('_', ' ')} clause. "
                    f"{reason} "
                    "A missing clause creates unconstrained default-law exposure — "
                    "which is typically worse than a non-standard clause."
                ),
                standard_position_ref=(
                    "The company playbook requires this clause. Its absence is a hard-gate item."
                ),
                confidence=1.0,
                requires_human_approval=True,
            )
            missing_gated.append(synthetic_analysis)
            logger.info(
                "Missing gated clause synthesized: category=%s", category
            )

    logger.info(
        "Hard gate enforcement complete: %d existing clauses gated, "
        "%d missing clauses synthesized as gated.",
        gated_count, len(missing_gated),
    )
    return analyses, missing_gated


def is_gated(clause_category: str, playbook_path: str = "playbook.yaml") -> bool:
    """
    Check whether a single clause category is behind the hard gate.

    Utility for UI rendering decisions (show lock icon? show approval buttons?).
    Delegates to load_hard_gate_categories for single-source-of-truth.
    """
    return clause_category in load_hard_gate_categories(playbook_path)


# ---------------------------------------------------------------------------
# Human decision recording
# ---------------------------------------------------------------------------

def record_human_decision(
    analysis: ClauseAnalysis,
    decision: str,
    notes: str = "",
) -> ClauseAnalysis:
    """
    Record a human's decision on a gated clause and create an audit record.

    This is the only function that can mark a gated clause as APPROVED —
    not the AI, not any automatic process, only this function called from
    an explicit human action in the UI.

    The combination of AI recommendation + human decision + timestamp + notes
    is the audit trail that proves a human reviewed every gated clause. In
    production this would also write to a durable audit log (database, S3, etc.).
    For the MVP it's stored on the ClauseAnalysis object and exported to JSON.

    Args:
        analysis:  The ClauseAnalysis to record the decision on.
        decision:  Must be exactly one of: APPROVED, REJECTED, ESCALATED.
        notes:     Human-provided justification. Strongly encouraged; not enforced.

    Returns:
        The mutated analysis object (same object, returned for convenience).

    Raises:
        ValueError: If decision is not one of the three valid values.
    """
    valid_decisions = ("APPROVED", "REJECTED", "ESCALATED")
    if decision not in valid_decisions:
        raise ValueError(
            f"Invalid decision: '{decision}'. Must be one of: {valid_decisions}."
        )

    analysis.human_decision = decision
    analysis.human_notes = notes.strip()
    analysis.decision_timestamp = datetime.now(timezone.utc).isoformat()

    logger.info(
        "Human decision recorded: %s on %s (%s) — AI was %s (confidence %.2f)",
        decision,
        analysis.clause.section_ref,
        analysis.clause.category,
        analysis.classification,
        analysis.confidence,
    )
    return analysis


# ---------------------------------------------------------------------------
# Audit trail export
# ---------------------------------------------------------------------------

def generate_audit_trail(analyses: list[ClauseAnalysis]) -> list[dict]:
    """
    Generate a structured audit trail of all clauses requiring human attention.

    Includes:
      - All hard-gated clauses (requires_human_approval=True) — with their
        AI recommendation and the human's decision (if recorded).
      - All MAJOR_DEVIATION clauses even if not gated — for completeness.
      - Summary counts of auto-passed clauses so the auditor can verify coverage.

    Does NOT include ACCEPTABLE or MINOR_DEVIATION clauses that weren't gated
    (to keep the audit trail focused on material decisions).

    Returns a list of dicts suitable for JSON serialization.
    """
    trail: list[dict] = []

    auto_passed = 0
    for a in analyses:
        if a.classification == "ACCEPTABLE" and not a.requires_human_approval:
            auto_passed += 1
            continue
        if a.classification == "MINOR_DEVIATION" and not a.requires_human_approval:
            auto_passed += 1
            continue

        trail.append({
            "section_ref": a.clause.section_ref,
            "category": a.clause.category,
            "summary": a.clause.summary,
            "original_text": a.clause.original_text,
            "ai_classification": a.classification,
            "ai_confidence": a.confidence,
            "ai_risk_explanation": a.risk_explanation,
            "ai_standard_position_ref": a.standard_position_ref,
            "ai_suggested_redline": a.suggested_redline,
            "requires_human_approval": a.requires_human_approval,
            "human_decision": a.human_decision,
            "human_notes": a.human_notes,
            "decision_timestamp": a.decision_timestamp,
        })

    # Prepend a summary record so the audit file is self-describing
    summary = {
        "_audit_summary": {
            "total_analyzed": len(analyses),
            "auto_passed_count": auto_passed,
            "manual_review_items": len(trail),
            "gated_items": sum(1 for a in analyses if a.requires_human_approval),
            "major_deviations": sum(1 for a in analyses if a.classification == "MAJOR_DEVIATION"),
            "missing_clauses": sum(1 for a in analyses if a.classification == "MISSING"),
            "audit_generated_at": datetime.now(timezone.utc).isoformat(),
        }
    }

    return [summary, *trail]
