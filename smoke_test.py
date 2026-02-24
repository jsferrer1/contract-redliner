"""Quick import and integration smoke test — run from contract-redliner/ directory."""
import sys
errors = []

# prompts
try:
    from prompts.system import (
        CLAUSE_EXTRACTION_PROMPT,
        CLAUSE_ANALYSIS_PROMPT,
        REDLINE_GENERATION_PROMPT,
        EXECUTIVE_SUMMARY_PROMPT,
    )
    assert len(CLAUSE_EXTRACTION_PROMPT) > 100
    assert "{standard_position}" in CLAUSE_ANALYSIS_PROMPT
    assert "{clause_text}" in REDLINE_GENERATION_PROMPT
    assert "{contract_name}" in EXECUTIVE_SUMMARY_PROMPT
    print("✅ prompts.system: OK")
except Exception as e:
    errors.append(f"❌ prompts.system: {e}")

# core.parser
try:
    from core.parser import extract_text, DocumentParseError, MAX_CONTRACT_CHARS
    assert MAX_CONTRACT_CHARS > 0
    # Test empty-file guard
    try:
        extract_text(b"", "docx")
        errors.append("❌ core.parser: empty guard did not raise")
    except DocumentParseError:
        pass  # expected
    print("✅ core.parser: OK")
except Exception as e:
    errors.append(f"❌ core.parser: {e}")

# core.playbook
try:
    from core.playbook import load_playbook, get_standard_for_category, get_hard_gate_categories, list_all_categories
    pb = load_playbook()
    assert "clause_standards" in pb
    gates = get_hard_gate_categories(pb)
    assert "liability_cap" in gates
    assert "indemnification" in gates
    entry = get_standard_for_category("liability_cap", pb)
    assert "standard_position" in entry
    unknown = get_standard_for_category("totally_unknown_clause_xyz", pb)
    assert "standard_position" in unknown  # fallback entry
    cats = list_all_categories(pb)
    assert len(cats) >= 5
    print(f"✅ core.playbook: OK — {len(cats)} categories, gates={gates}")
except Exception as e:
    errors.append(f"❌ core.playbook: {e}")

# core.analyzer (imports + data models only — no API call)
try:
    from core.analyzer import (
        ClauseSegment, ClauseAnalysis, LLMError,
        CLAUSE_EXTRACTION_TOOL, CLAUSE_ANALYSIS_TOOL, REDLINE_GENERATION_TOOL,
        MODEL, MAX_RETRIES,
    )
    seg = ClauseSegment(category="liability_cap", section_ref="Section 5", original_text="...", summary="cap clause")
    analysis = ClauseAnalysis(
        clause=seg,
        classification="MAJOR_DEVIATION",
        risk_explanation="3-month cap instead of 12",
        standard_position_ref="12 months of fees",
        confidence=0.92,
    )
    assert not analysis.requires_human_approval  # not set yet — gates do this
    assert analysis.human_decision is None
    # Verify tool schemas have required fields
    for tool, name in [(CLAUSE_EXTRACTION_TOOL, "extract_clauses"),
                       (CLAUSE_ANALYSIS_TOOL, "analyze_clause"),
                       (REDLINE_GENERATION_TOOL, "generate_redline")]:
        assert tool["name"] == name
        assert "input_schema" in tool
    print(f"✅ core.analyzer: OK — model={MODEL}, max_retries={MAX_RETRIES}")
except Exception as e:
    errors.append(f"❌ core.analyzer: {e}")

# core.gates (logic test — no playbook API call besides file read)
try:
    from core.gates import (
        enforce_hard_gates, record_human_decision, generate_audit_trail,
        is_gated, load_hard_gate_categories,
    )
    from core.analyzer import ClauseSegment, ClauseAnalysis

    gate_cats = load_hard_gate_categories()
    assert "liability_cap" in gate_cats
    assert "indemnification" in gate_cats

    # Test gate enforcement
    seg = ClauseSegment(
        category="liability_cap",
        section_ref="Section 5",
        original_text="Vendor liability capped at 3 months.",
        summary="3-month liability cap"
    )
    analysis = ClauseAnalysis(
        clause=seg,
        classification="MAJOR_DEVIATION",
        risk_explanation="Cap too low",
        standard_position_ref="12 months",
        confidence=0.95,
        requires_human_approval=False,  # AI didn't flag it — gate should catch it
    )
    updated, synthesized = enforce_hard_gates([analysis], [])
    assert updated[0].requires_human_approval is True, "Gate must set requires_human_approval=True"

    # Test missing gated clause synthesis
    _, synthesized_missing = enforce_hard_gates([], [{"category": "indemnification", "reason": "No indemnification clause found."}])
    assert len(synthesized_missing) == 1
    assert synthesized_missing[0].requires_human_approval is True
    assert synthesized_missing[0].classification == "MISSING"

    # Test decision recording
    result = record_human_decision(updated[0], "APPROVED", "Accepted after VP review")
    assert result.human_decision == "APPROVED"
    assert result.decision_timestamp is not None

    # Test invalid decision raises
    try:
        record_human_decision(updated[0], "MAYBE")
        errors.append("❌ core.gates: invalid decision did not raise ValueError")
    except ValueError:
        pass  # expected

    # Test audit trail
    trail = generate_audit_trail(updated)
    assert len(trail) >= 1  # at least the summary record
    assert "_audit_summary" in trail[0]

    # Test is_gated helper
    assert is_gated("liability_cap")
    assert is_gated("indemnification")
    assert not is_gated("governing_law")
    assert not is_gated("confidentiality")

    print("✅ core.gates: OK — gate enforcement, decision recording, audit trail all verified")
except Exception as e:
    import traceback; traceback.print_exc()
    errors.append(f"❌ core.gates: {e}")

# generate_test_contract — dry-run import check only (no file write)
try:
    import generate_test_contract
    assert hasattr(generate_test_contract, "generate_test_contract")
    print("✅ generate_test_contract: OK (import)")
except Exception as e:
    errors.append(f"❌ generate_test_contract: {e}")

# Summary
print()
if errors:
    for err in errors:
        print(err)
    print(f"\n{len(errors)} test(s) FAILED.")
    sys.exit(1)
else:
    print("All checks passed. Ready to run: streamlit run app.py")
