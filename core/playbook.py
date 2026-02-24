"""
Playbook loading and clause-standard lookup.

This module is the thin adapter between the YAML config file and the AI
analysis pipeline. It deliberately owns all path resolution so that no other
module needs to know where playbook.yaml lives or how to parse YAML.

Design rationale: paths are resolved relative to THIS FILE's directory (the
project root), not the current working directory. This prevents FileNotFoundError
when Streamlit is launched from a parent directory or an IDE's working directory.
"""

import logging
from functools import lru_cache
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)

# Project root is one level above this file (contract-redliner/)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def load_playbook(path: str = "playbook.yaml") -> dict:
    """
    Load and parse the company playbook YAML file.

    Uses lru_cache implicitly via _cached_load_playbook below so repeated
    calls within a Streamlit session don't re-read the file from disk on
    every rerun. The cache is process-scoped, not session-scoped — acceptable
    since the playbook rarely changes during a demo session.

    Args:
        path: Path to the playbook YAML, relative to the project root.

    Returns:
        Parsed playbook dict with keys: company_name, version, last_updated,
        hard_gate_categories, clause_standards.

    Raises:
        FileNotFoundError: If the playbook file doesn't exist at the resolved path.
        yaml.YAMLError: If the file is not valid YAML.
    """
    return _cached_load_playbook(path)


def get_standard_for_category(category: str, playbook: dict) -> dict:
    """
    Retrieve the company's standard position for a given clause category.

    Returns the full playbook entry (standard_position, acceptable_variations,
    red_flags, requires_human_approval). Falls back to a generic 'no standard
    defined' entry for clause types that aren't in the playbook — because vendors
    will include clauses we haven't templated, and we'd rather surface them than
    silently skip them.

    Args:
        category: Clause category string matching a key in clause_standards.
        playbook:  Loaded playbook dict (from load_playbook()).

    Returns:
        Dict with keys: standard_position, acceptable_variations, red_flags,
        requires_human_approval. Always returns a dict — never None.
    """
    standards = playbook.get("clause_standards", {})

    if category in standards:
        entry = standards[category]
        # Normalize list fields — YAML might give us None if the key is present but empty
        entry.setdefault("acceptable_variations", [])
        entry.setdefault("red_flags", [])
        entry.setdefault("requires_human_approval", False)
        return entry

    # Fallback for clause types not in our playbook
    logger.warning(
        "Category '%s' not found in playbook — using generic fallback. "
        "Consider adding a standard position for this clause type.",
        category,
    )
    return {
        "standard_position": (
            f"No company standard defined for clause type '{category}'. "
            "This clause requires manual review by the contracts team."
        ),
        "acceptable_variations": [],
        "red_flags": [],
        "requires_human_approval": False,
    }


def get_hard_gate_categories(playbook: dict) -> set[str]:
    """
    Return the set of clause categories that require mandatory human approval.

    Extracted here (not in gates.py) because the UI also needs this set to
    render the sidebar config panel without importing the gates module.

    Args:
        playbook: Loaded playbook dict.

    Returns:
        Set of category strings. Empty set if playbook has no hard_gate_categories.
    """
    return set(playbook.get("hard_gate_categories", []))


def list_all_categories(playbook: dict) -> list[str]:
    """
    Return all clause categories defined in the playbook.

    Used by the UI to build filter dropdowns and by tests to verify coverage.
    """
    return list(playbook.get("clause_standards", {}).keys())


# ---------------------------------------------------------------------------
# Internal — cached loader
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4)
def _cached_load_playbook(path: str) -> dict:
    """
    Cached YAML load. Keyed on the path string so different playbook files
    (e.g., test vs. production) produce separate cache entries.

    lru_cache requires hashable args — str is hashable, dict is not, so we
    cache the raw load here and expose the dict through load_playbook().
    """
    resolved = _PROJECT_ROOT / path
    if not resolved.exists():
        raise FileNotFoundError(
            f"Playbook file not found: {resolved}\n"
            "Expected a 'playbook.yaml' in the contract-redliner/ directory. "
            "Run from inside contract-redliner/ or set the correct path."
        )

    with open(resolved, encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict):
        raise ValueError(
            f"Playbook at '{resolved}' did not parse to a dict. "
            "Check that the YAML is correctly formatted."
        )

    logger.info(
        "Playbook loaded: company=%s version=%s categories=%d",
        data.get("company_name", "unknown"),
        data.get("version", "unknown"),
        len(data.get("clause_standards", {})),
    )
    return data
