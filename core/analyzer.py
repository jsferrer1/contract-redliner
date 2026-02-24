"""
Core AI analysis pipeline. Orchestrates all LLM calls in the contract review workflow.

All calls use Anthropic's tool_use (function calling) to guarantee schema-enforced
JSON output — no regex parsing of free text. This is critical because free-text parsing
of LLM output is fragile; a single unexpected phrase breaks the parser silently.

All LLM calls are wrapped in tenacity retry logic (max 3 attempts, exponential backoff)
because Claude's API is occasionally slow under load and we'd rather wait 30s than
surface an API error to the user during a demo.

PIPELINE ORDER (callers must respect this):
  1. extract_clauses()         → ClauseSegment list + missing list
  2. analyze_clause()          → ClauseAnalysis per clause
  3. generate_redline()        → suggested replacement text for deviations
  4. [gates.py] enforce_hard_gates()  → sets requires_human_approval flags
  5. generate_executive_summary()     → called AFTER gates so gated count is accurate
"""

import logging
import os
from dataclasses import dataclass, field
from typing import Optional

import anthropic
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

from prompts.system import (
    CLAUSE_ANALYSIS_PROMPT,
    CLAUSE_EXTRACTION_PROMPT,
    EXECUTIVE_SUMMARY_PROMPT,
    REDLINE_GENERATION_PROMPT,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Read from environment so .env overrides work without code changes.
# ANTHROPIC_MODEL and ANTHROPIC_BASE_URL are set in .env and loaded by app.py
# via load_dotenv() before any core.* module is imported.
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")

# Per-call timeout. Claude Sonnet responds in 2–10s for normal prompts, but
# clause extraction on a 40-page contract can take 30–45s. 90s is conservative.
LLM_TIMEOUT_SECONDS = 90

# Maximum number of retries on transient API failures (rate limits, timeouts).
MAX_RETRIES = 3


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class LLMError(Exception):
    """
    Raised when an LLM call fails after all retries — API error, timeout,
    or the model returned an unexpected response shape (no tool_use block).
    The message is written to surface directly in the Streamlit UI.
    """
    pass


# ---------------------------------------------------------------------------
# Data models
#
# Plain dataclasses — intentionally mutable. These objects are created in the
# analyzer, mutated by gates.py (setting requires_human_approval), and mutated
# again by the UI (recording human decisions). They are stored in Streamlit's
# session_state, which pickles objects across reruns. All fields are primitives
# or Optional[primitive] so they pickle cleanly. Do NOT add non-picklable fields
# (file handles, locks, generators, lambda functions).
# ---------------------------------------------------------------------------

@dataclass
class ClauseSegment:
    """A single clause extracted from the contract, before risk analysis."""
    category: str         # One of the category strings from CLAUSE_EXTRACTION_PROMPT
    section_ref: str      # e.g., "Section 5.2" or "Article III"
    original_text: str    # Verbatim clause text — never summarized
    summary: str          # One-sentence description of what the clause does


@dataclass
class ClauseAnalysis:
    """A clause with its risk analysis, redline suggestion, and human decision state."""
    clause: ClauseSegment
    classification: str           # ACCEPTABLE | MINOR_DEVIATION | MAJOR_DEVIATION | MISSING
    risk_explanation: str         # Business-English explanation of the risk
    standard_position_ref: str    # Quote from the playbook that this deviates from (or matches)
    confidence: float             # 0.0–1.0 AI confidence in the classification
    suggested_redline: Optional[str] = None   # Drafted replacement language (non-ACCEPTABLE only)
    # Set by gates.py AFTER AI analysis — never set by the AI itself
    requires_human_approval: bool = False
    # Set by the human via the Streamlit UI
    human_decision: Optional[str] = None   # APPROVED | REJECTED | ESCALATED
    human_notes: Optional[str] = None
    decision_timestamp: Optional[str] = None


# ---------------------------------------------------------------------------
# Tool schemas — define the exact JSON the model must return.
# Claude's tool_use enforces these schemas at the API level.
# ---------------------------------------------------------------------------

CLAUSE_EXTRACTION_TOOL: dict = {
    "name": "extract_clauses",
    "description": "Extract and categorize all material clauses from a legal contract.",
    "input_schema": {
        "type": "object",
        "properties": {
            "clauses": {
                "type": "array",
                "description": "All material clauses found in the contract.",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "description": "Clause category from the fixed list.",
                        },
                        "section_ref": {
                            "type": "string",
                            "description": "Section or article reference, e.g. 'Section 5.2'.",
                        },
                        "original_text": {
                            "type": "string",
                            "description": "Full verbatim text of the clause — no summarization.",
                        },
                        "summary": {
                            "type": "string",
                            "description": "One sentence: what legal obligation/right does this create?",
                        },
                    },
                    "required": ["category", "section_ref", "original_text", "summary"],
                },
            },
            "missing_clauses": {
                "type": "array",
                "description": "Standard clause types required but absent from the contract.",
                "items": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "description": "The missing clause category.",
                        },
                        "reason": {
                            "type": "string",
                            "description": "Why this clause is normally required and what risk its absence creates.",
                        },
                    },
                    "required": ["category", "reason"],
                },
            },
        },
        "required": ["clauses", "missing_clauses"],
    },
}

CLAUSE_ANALYSIS_TOOL: dict = {
    "name": "analyze_clause",
    "description": "Analyze a contract clause against the company's standard position.",
    "input_schema": {
        "type": "object",
        "properties": {
            "classification": {
                "type": "string",
                "enum": ["ACCEPTABLE", "MINOR_DEVIATION", "MAJOR_DEVIATION", "MISSING"],
                "description": "Risk classification of this clause vs. company standard.",
            },
            "risk_explanation": {
                "type": "string",
                "description": (
                    "2–3 sentences in plain business English explaining what risk this "
                    "clause creates (or why it's acceptable). Name the specific scenario."
                ),
            },
            "standard_position_ref": {
                "type": "string",
                "description": (
                    "Verbatim quote from the company standard position that this clause "
                    "deviates from, or matches. Used to show the human exactly what changed."
                ),
            },
            "confidence": {
                "type": "number",
                "description": (
                    "Confidence in the classification (0.0–1.0). Use <0.7 when the clause "
                    "language is ambiguous or unusual. Never fake high confidence."
                ),
            },
            "requires_human_approval": {
                "type": "boolean",
                "description": (
                    "True if confidence < 0.7, or if the clause language is genuinely "
                    "ambiguous enough that a human should review regardless of category. "
                    "The hard gate in gates.py will also set this for specific categories."
                ),
            },
        },
        "required": [
            "classification",
            "risk_explanation",
            "standard_position_ref",
            "confidence",
            "requires_human_approval",
        ],
    },
}

REDLINE_GENERATION_TOOL: dict = {
    "name": "generate_redline",
    "description": "Generate replacement contract clause text that aligns with company standard.",
    "input_schema": {
        "type": "object",
        "properties": {
            "replacement_text": {
                "type": "string",
                "description": (
                    "The full replacement clause text. Only the replacement language — "
                    "no preamble, no explanation. Use [PLACEHOLDER] for unknown specifics."
                ),
            },
        },
        "required": ["replacement_text"],
    },
}


# ---------------------------------------------------------------------------
# Retry decorator factory
#
# Applies to all LLM calls. Retries on transient API errors and timeouts.
# Does NOT retry on authentication errors or schema validation errors —
# those are programming bugs, not transient conditions.
# ---------------------------------------------------------------------------

def _llm_retry():
    """
    Return a configured tenacity retry decorator for LLM calls.

    Wraps as a factory (not a module-level constant) so each decorated function
    gets its own retry state per call — preventing cross-call state leakage.
    """
    return retry(
        retry=retry_if_exception_type(
            (anthropic.APITimeoutError, anthropic.RateLimitError, anthropic.InternalServerError)
        ),
        stop=stop_after_attempt(MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )


# ---------------------------------------------------------------------------
# LLM client
# ---------------------------------------------------------------------------

def get_client() -> anthropic.Anthropic:
    """
    Create an Anthropic client scoped to one pipeline run.

    The caller (app.py) must call load_dotenv() before this function is used,
    or ANTHROPIC_API_KEY will not be in the environment. We check for the key
    here and raise a clear error rather than letting the first API call fail
    with a cryptic AuthenticationError.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise LLMError(
            "ANTHROPIC_API_KEY is not set in the environment. "
            "Create a .env file in the contract-redliner/ directory with: "
            "ANTHROPIC_API_KEY=sk-ant-..."
        )
    base_url = os.environ.get("ANTHROPIC_BASE_URL")  # Optional — omit to use SDK default
    kwargs: dict = {"timeout": LLM_TIMEOUT_SECONDS}
    if base_url:
        # Proxy gateways (e.g. Fuelix) expect Authorization: Bearer — use auth_token
        kwargs["base_url"] = base_url
        kwargs["auth_token"] = api_key
    else:
        # Direct Anthropic API uses x-api-key header
        kwargs["api_key"] = api_key
    return anthropic.Anthropic(**kwargs)


# ---------------------------------------------------------------------------
# Stage 1: Clause Extraction
# ---------------------------------------------------------------------------

def extract_clauses(contract_text: str) -> tuple[list[ClauseSegment], list[dict]]:
    """
    Parse raw contract text into structured clause segments.

    Sends the full contract text to Claude in a single shot with a tool_use
    call that forces structured output. The LLM identifies clause boundaries,
    categorizes each clause semantically, and flags missing standard clauses.

    Returns (found_clauses, missing_clauses). Both can be empty lists — a
    contract with no identifiable clauses will still return ([], []) rather
    than raising, so the pipeline can show a useful error at the UI level.

    Raises:
        LLMError: After MAX_RETRIES failed attempts, or if the model returns
            a response with no tool_use block.
    """
    client = get_client()

    @_llm_retry()
    def _call() -> anthropic.types.Message:
        return client.messages.create(
            model=MODEL,
            max_tokens=8096,
            system=CLAUSE_EXTRACTION_PROMPT,
            tools=[CLAUSE_EXTRACTION_TOOL],
            tool_choice={"type": "tool", "name": "extract_clauses"},
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Please analyze the following contract and extract all clauses:\n\n"
                        + contract_text
                    ),
                }
            ],
        )

    try:
        response = _call()
    except anthropic.APITimeoutError as exc:
        raise LLMError(
            f"Clause extraction timed out after {LLM_TIMEOUT_SECONDS}s and {MAX_RETRIES} retries. "
            "The contract may be too long for single-shot extraction. "
            "Try a shorter document or contact support."
        ) from exc
    except anthropic.AuthenticationError as exc:
        raise LLMError(
            "Authentication failed — check that ANTHROPIC_API_KEY is valid in your .env file."
        ) from exc
    except anthropic.APIError as exc:
        raise LLMError(f"Anthropic API error during clause extraction: {exc}") from exc

    tool_input = _get_tool_input(response, "extract_clauses")

    raw_clauses = tool_input.get("clauses", [])
    missing = tool_input.get("missing_clauses", [])

    clauses = [
        ClauseSegment(
            category=c.get("category", "other"),
            section_ref=c.get("section_ref", "Unknown"),
            original_text=c.get("original_text", ""),
            summary=c.get("summary", ""),
        )
        for c in raw_clauses
        if c.get("original_text")  # Skip empty-text entries
    ]

    logger.info(
        "Clause extraction complete: %d clauses found, %d missing",
        len(clauses), len(missing)
    )
    return clauses, missing


# ---------------------------------------------------------------------------
# Stage 2: Clause Analysis (per clause)
# ---------------------------------------------------------------------------

def analyze_clause(clause: ClauseSegment, playbook_entry: dict) -> ClauseAnalysis:
    """
    Compare a single clause against the company playbook standard.

    Each clause is analyzed in a separate LLM call (not batched) so that:
    1. The UI can show progress incrementally (one clause at a time).
    2. Individual failures can be retried without re-running the whole analysis.
    3. In production, calls can be parallelized with asyncio.

    The playbook_entry dict (from core/playbook.py) is injected into the prompt
    at call time — the prompt itself is the reasoning framework.

    Raises:
        LLMError: After MAX_RETRIES failed attempts.
    """
    client = get_client()

    # Format lists as human-readable bullet points for the prompt
    acceptable_str = "\n".join(
        f"  - {v}" for v in playbook_entry.get("acceptable_variations", [])
    ) or "  (none specified)"

    red_flags_str = "\n".join(
        f"  - {f}" for f in playbook_entry.get("red_flags", [])
    ) or "  (none specified)"

    prompt = CLAUSE_ANALYSIS_PROMPT.format(
        standard_position=playbook_entry.get(
            "standard_position", "No company standard defined for this clause type."
        ),
        acceptable_variations=acceptable_str,
        red_flags=red_flags_str,
        clause_text=clause.original_text,
    )

    @_llm_retry()
    def _call() -> anthropic.types.Message:
        return client.messages.create(
            model=MODEL,
            max_tokens=2048,
            tools=[CLAUSE_ANALYSIS_TOOL],
            tool_choice={"type": "tool", "name": "analyze_clause"},
            messages=[{"role": "user", "content": prompt}],
        )

    try:
        response = _call()
    except anthropic.APIError as exc:
        raise LLMError(
            f"Anthropic API error analyzing clause '{clause.section_ref}' "
            f"(category: {clause.category}): {exc}"
        ) from exc

    result = _get_tool_input(response, "analyze_clause")

    return ClauseAnalysis(
        clause=clause,
        classification=result["classification"],
        risk_explanation=result["risk_explanation"],
        standard_position_ref=result["standard_position_ref"],
        confidence=float(result["confidence"]),
        requires_human_approval=bool(result.get("requires_human_approval", False)),
    )


# ---------------------------------------------------------------------------
# Stage 3: Redline Generation (deviations only)
# ---------------------------------------------------------------------------

def generate_redline(analysis: ClauseAnalysis, playbook_entry: dict) -> str:
    """
    Draft replacement clause language for a deviating clause.

    Only called for MINOR_DEVIATION and MAJOR_DEVIATION — never for ACCEPTABLE
    clauses (no replacement needed) or MISSING clauses (no original to replace).

    Uses tool_use to force the model to put the replacement text in a structured
    field — this prevents the model from prepending "Here's the replacement:"
    even when the prompt says not to.

    Raises:
        LLMError: After MAX_RETRIES failed attempts.
    """
    client = get_client()

    prompt = REDLINE_GENERATION_PROMPT.format(
        standard_position=playbook_entry.get("standard_position", ""),
        clause_text=analysis.clause.original_text,
        risk_explanation=analysis.risk_explanation,
    )

    @_llm_retry()
    def _call() -> anthropic.types.Message:
        return client.messages.create(
            model=MODEL,
            max_tokens=2048,
            tools=[REDLINE_GENERATION_TOOL],
            tool_choice={"type": "tool", "name": "generate_redline"},
            messages=[{"role": "user", "content": prompt}],
        )

    try:
        response = _call()
    except anthropic.APIError as exc:
        raise LLMError(
            f"Anthropic API error generating redline for '{analysis.clause.section_ref}': {exc}"
        ) from exc

    result = _get_tool_input(response, "generate_redline")
    return result["replacement_text"].strip()


# ---------------------------------------------------------------------------
# Stage 4 (post-gate): Executive Summary
# ---------------------------------------------------------------------------

def generate_executive_summary(
    contract_name: str,
    analyses: list[ClauseAnalysis],
    missing_clauses: list[dict],
) -> str:
    """
    Generate a one-paragraph executive risk summary from all clause analyses.

    IMPORTANT: Must be called AFTER enforce_hard_gates() in core/gates.py so
    that requires_human_approval flags are set and the gated count is accurate.
    Calling before gates are enforced produces a summary that understates the
    mandatory review burden.

    Uses plain text output (no tool_use) — the summary is free-form prose and
    there's no schema to enforce. The prompt is explicit enough that Claude
    reliably produces the right format.

    Raises:
        LLMError: After MAX_RETRIES failed attempts.
    """
    client = get_client()

    acceptable = [a for a in analyses if a.classification == "ACCEPTABLE"]
    minor = [a for a in analyses if a.classification == "MINOR_DEVIATION"]
    major = [a for a in analyses if a.classification == "MAJOR_DEVIATION"]
    gated = [a for a in analyses if a.requires_human_approval]

    # Build a brief summary of non-acceptable clauses for the prompt
    deviation_lines: list[str] = []
    for a in analyses:
        if a.classification == "ACCEPTABLE":
            continue
        gate_tag = " [GATED — MANDATORY HUMAN APPROVAL]" if a.requires_human_approval else ""
        deviation_lines.append(
            f"- [{a.classification}]{gate_tag} {a.clause.section_ref} "
            f"({a.clause.category}): {a.risk_explanation}"
        )

    for m in missing_clauses:
        deviation_lines.append(
            f"- [MISSING] {m.get('category', 'unknown')}: {m.get('reason', '')}"
        )

    deviation_summaries = "\n".join(deviation_lines) or "No deviations detected."

    prompt = EXECUTIVE_SUMMARY_PROMPT.format(
        contract_name=contract_name,
        total_clauses=len(analyses),
        acceptable_count=len(acceptable),
        minor_count=len(minor),
        major_count=len(major),
        missing_count=len(missing_clauses),
        gated_count=len(gated),
        deviation_summaries=deviation_summaries,
    )

    @_llm_retry()
    def _call() -> anthropic.types.Message:
        return client.messages.create(
            model=MODEL,
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}],
        )

    try:
        response = _call()
    except anthropic.APIError as exc:
        raise LLMError(
            f"Anthropic API error generating executive summary: {exc}"
        ) from exc

    if not response.content or not hasattr(response.content[0], "text"):
        raise LLMError(
            "Executive summary response was empty or malformed. "
            "The model did not return a text block."
        )

    return response.content[0].text.strip()


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _get_tool_input(response: anthropic.types.Message, expected_tool: str) -> dict:
    """
    Extract the tool input dict from a tool_use response block.

    Raises LLMError if no tool_use block is present (which means tool_choice
    wasn't respected — a programming error, not a transient failure).
    """
    for block in response.content:
        if hasattr(block, "type") and block.type == "tool_use":
            if block.name == expected_tool:
                return block.input  # type: ignore[return-value]
            # Wrong tool name returned — should not happen with tool_choice
            raise LLMError(
                f"Model returned tool '{block.name}' but expected '{expected_tool}'. "
                "This is a model behavior issue — check tool_choice parameter."
            )

    raise LLMError(
        f"No tool_use block found in model response (expected tool: '{expected_tool}'). "
        f"Stop reason: {response.stop_reason}. "
        "Ensure tool_choice is set to force tool use."
    )
