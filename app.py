"""
Streamlit dashboard for the Contract Redlining & Risk Assessment Agent.

Design principles:
  - Human responsibilities are always at the TOP of the results page.
  - Gated clauses (liability, indemnification, etc.) use a visually distinct
    locked UI — not just a colored box, but explicit lock icons, explanation text,
    and action buttons that record human decisions with a justification field.
  - AI reasoning is always transparent: the human sees WHY, not just WHAT.
  - Every human action is logged immediately in session state (and to JSON export).
  - All errors from the parser and AI pipeline are caught and shown as
    Streamlit error banners — never raw Python tracebacks.

CRITICAL: load_dotenv() is called at the top of this file, BEFORE any imports
from core.* that might read environment variables.
"""

import json
import logging
import time
from datetime import datetime, timezone

import streamlit as st
from dotenv import load_dotenv

# MUST be first — loads ANTHROPIC_API_KEY into the environment before any
# core module reads os.environ. If this is moved below the core imports,
# the Anthropic client will see an empty API key and fail at the first call.
load_dotenv()

from core.analyzer import (
    ClauseAnalysis,
    LLMError,
    analyze_clause,
    extract_clauses,
    generate_executive_summary,
    generate_redline,
)
from core.gates import enforce_hard_gates, generate_audit_trail, record_human_decision
from core.parser import DocumentParseError, extract_text
from core.playbook import get_hard_gate_categories, get_standard_for_category, load_playbook

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Page configuration — must be the very first Streamlit call
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Contract Risk Analyzer",
    page_icon="📄",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Custom CSS — minimal, purposeful
# ---------------------------------------------------------------------------

st.markdown(
    """
    <style>
    /* Hard-gated clause panels get a distinct left border */
    .gate-required {
        border-left: 4px solid #ff4b4b;
        padding-left: 1rem;
        background-color: #fff0f0;
        border-radius: 4px;
    }
    /* Major deviation panels */
    .major-dev {
        border-left: 4px solid #ffa500;
        padding-left: 1rem;
    }
    /* Minor deviation panels */
    .minor-dev {
        border-left: 4px solid #ffd700;
        padding-left: 1rem;
    }
    /* Accepted panels */
    .acceptable {
        border-left: 4px solid #00c853;
        padding-left: 1rem;
    }
    /* Lock icon label */
    .lock-label {
        font-size: 0.85rem;
        color: #ff4b4b;
        font-weight: bold;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Session state initialization
#
# All mutable state lives in st.session_state to survive Streamlit reruns.
# Keys are initialized here so any part of the app can safely read them
# without a KeyError.
# ---------------------------------------------------------------------------

_DEFAULT_STATE = {
    "analyses": [],          # list[ClauseAnalysis] — filled after pipeline runs
    "missing_clauses": [],   # list[dict] — raw missing clause dicts from extract_clauses
    "executive_summary": "", # str — generated after gate enforcement
    "processing_complete": False,
    "contract_name": "",
    "pipeline_error": None,   # str | None — last pipeline error message, if any
}

for _key, _default in _DEFAULT_STATE.items():
    if _key not in st.session_state:
        st.session_state[_key] = _default

# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

st.title("📄 Contract Redlining & Risk Assessment Agent")
st.caption(
    "AI-powered first-pass contract review • "
    "AI parses, classifies, and drafts redlines • "
    "**You** make every approval decision • "
    "Gated clauses (liability, indemnification, etc.) cannot be auto-approved."
)

# ---------------------------------------------------------------------------
# Sidebar: Playbook configuration + file upload
# ---------------------------------------------------------------------------

with st.sidebar:
    st.header("⚙️ Configuration")

    try:
        playbook = load_playbook()
        st.write(f"**Company:** {playbook.get('company_name', 'N/A')}")
        st.write(f"**Playbook version:** {playbook.get('version', 'N/A')}")
        st.write(f"**Last updated:** {playbook.get('last_updated', 'N/A')}")
    except FileNotFoundError as exc:
        st.error(f"Playbook not found: {exc}")
        st.stop()
    except Exception as exc:
        st.error(f"Playbook load error: {exc}")
        st.stop()

    st.divider()

    hard_gate_cats = list(get_hard_gate_categories(playbook))
    st.subheader("🔒 Hard-Gated Categories")
    st.caption(
        "These clause types **always** require explicit human approval, "
        "regardless of AI confidence score."
    )
    for cat in hard_gate_cats:
        st.write(f"  🔒 `{cat}`")

    st.divider()

    st.subheader("📁 Upload Contract")
    uploaded_file = st.file_uploader(
        "Upload a contract (PDF or DOCX)",
        type=["pdf", "docx"],
        help="AI will parse, analyze, and generate a risk assessment. 2–5 min for a 20-page contract.",
    )

    if st.session_state.processing_complete:
        if st.button("🔄 Analyze Another Contract", use_container_width=True):
            for key in list(_DEFAULT_STATE.keys()):
                st.session_state[key] = _DEFAULT_STATE[key] if not isinstance(
                    _DEFAULT_STATE[key], list
                ) else []
            st.session_state["analyses"] = []
            st.session_state["missing_clauses"] = []
            st.rerun()

# ---------------------------------------------------------------------------
# Main processing pipeline
#
# Pipeline order (IMPORTANT — must not be reordered):
#   1. Parse document → plain text
#   2. Extract clauses → ClauseSegment list + raw missing list
#   3. Analyze each clause → ClauseAnalysis list
#   4. Generate redlines for deviating clauses
#   5. Enforce hard gates → flags requires_human_approval, synthesizes missing gated
#   6. Generate executive summary → AFTER gates so gated count is accurate
#
# All stages wrapped in try/except. Errors set st.session_state.pipeline_error
# and call st.stop() so no partial state is shown.
# ---------------------------------------------------------------------------

if uploaded_file and not st.session_state.processing_complete:
    st.session_state.pipeline_error = None
    st.session_state.contract_name = uploaded_file.name

    file_ext = (
        uploaded_file.name.rsplit(".", 1)[-1].lower()
        if "." in uploaded_file.name
        else ""
    )
    if file_ext not in ("pdf", "docx"):
        st.error(
            f"Unsupported file type: '.{file_ext}'. "
            "Please upload a PDF or DOCX file."
        )
        st.stop()

    file_bytes = uploaded_file.read()

    # -----------------------------------------------------------------------
    # Stage 1: Parse
    # -----------------------------------------------------------------------
    with st.status("🔍 Stage 1: Parsing document...", expanded=True) as status:
        try:
            contract_text = extract_text(file_bytes, file_ext)
            status.update(
                label=f"✅ Document parsed ({len(contract_text):,} characters)",
                state="complete",
            )
        except DocumentParseError as exc:
            status.update(label="❌ Parsing failed", state="error")
            st.error(f"**Document parsing failed:** {exc}")
            st.stop()
        except Exception as exc:
            status.update(label="❌ Unexpected error", state="error")
            st.error(f"**Unexpected error during parsing:** {exc}")
            logger.exception("Unexpected error in document parsing")
            st.stop()

    # -----------------------------------------------------------------------
    # Stage 2: Extract clauses
    # -----------------------------------------------------------------------
    with st.status("📋 Stage 2: Identifying clauses (AI)...", expanded=True) as status:
        try:
            clauses, missing = extract_clauses(contract_text)
            status.update(
                label=f"✅ {len(clauses)} clauses identified, {len(missing)} missing",
                state="complete",
            )
        except LLMError as exc:
            status.update(label="❌ Clause extraction failed", state="error")
            st.error(f"**AI clause extraction failed:** {exc}")
            st.stop()
        except Exception as exc:
            status.update(label="❌ Unexpected error", state="error")
            st.error(f"**Unexpected error during clause extraction:** {exc}")
            logger.exception("Unexpected error in clause extraction")
            st.stop()

    if not clauses and not missing:
        st.warning(
            "No clauses were identified in this document. "
            "The document may be too short, have no paragraph structure, "
            "or be in a format that couldn't be parsed correctly."
        )
        st.stop()

    # -----------------------------------------------------------------------
    # Stage 3: Analyze each clause
    # -----------------------------------------------------------------------
    analyses: list[ClauseAnalysis] = []
    with st.status(
        f"⚖️ Stage 3: Analyzing {len(clauses)} clauses against playbook...", expanded=True
    ) as status:
        progress_bar = st.progress(0)
        analysis_errors: list[str] = []

        for idx, clause in enumerate(clauses):
            try:
                playbook_entry = get_standard_for_category(clause.category, playbook)
                analysis = analyze_clause(clause, playbook_entry)
                analyses.append(analysis)
                st.write(
                    f"  {'🟢' if analysis.classification == 'ACCEPTABLE' else ('🟡' if analysis.classification == 'MINOR_DEVIATION' else '🔴')} "
                    f"[{analysis.classification}] {clause.section_ref} ({clause.category})"
                )
            except LLMError as exc:
                error_msg = (
                    f"Analysis failed for {clause.section_ref} ({clause.category}): {exc}"
                )
                analysis_errors.append(error_msg)
                logger.error(error_msg)
                # Continue analyzing remaining clauses rather than aborting.
                # A partial analysis is better than no analysis.
                st.warning(f"⚠️ Skipped: {error_msg}")

            progress_bar.progress((idx + 1) / len(clauses))

        if analysis_errors:
            st.warning(
                f"{len(analysis_errors)} clause(s) could not be analyzed due to API errors. "
                "These have been skipped. Retry or review manually."
            )
        status.update(
            label=f"✅ {len(analyses)} clauses analyzed ({len(analysis_errors)} skipped)",
            state="complete",
        )

    # -----------------------------------------------------------------------
    # Stage 4: Generate redlines for deviating clauses
    # -----------------------------------------------------------------------
    with st.status("✏️ Stage 4: Drafting redlines for deviations...", expanded=True) as status:
        redline_errors = 0
        deviation_count = sum(
            1 for a in analyses
            if a.classification in ("MINOR_DEVIATION", "MAJOR_DEVIATION")
        )

        for analysis in analyses:
            if analysis.classification not in ("MINOR_DEVIATION", "MAJOR_DEVIATION"):
                continue
            try:
                playbook_entry = get_standard_for_category(
                    analysis.clause.category, playbook
                )
                analysis.suggested_redline = generate_redline(analysis, playbook_entry)
            except LLMError as exc:
                logger.error("Redline generation failed for %s: %s", analysis.clause.section_ref, exc)
                analysis.suggested_redline = (
                    f"[Redline generation failed: {exc}. Draft replacement manually.]"
                )
                redline_errors += 1

        label = f"✅ Redlines drafted for {deviation_count} deviation(s)"
        if redline_errors:
            label += f" ({redline_errors} failed — see placeholders)"
        status.update(label=label, state="complete")

    # -----------------------------------------------------------------------
    # Stage 5: Enforce hard gates (THE BOUNDARY)
    # -----------------------------------------------------------------------
    with st.status("🔒 Stage 5: Enforcing approval gates...", expanded=True) as status:
        try:
            analyses, missing_gated = enforce_hard_gates(analyses, missing)
            # Append synthesized missing-gated items to the main analyses list
            analyses.extend(missing_gated)
            gated_count = sum(1 for a in analyses if a.requires_human_approval)
            status.update(
                label=f"🔒 {gated_count} item(s) gated for mandatory human review",
                state="complete",
            )
        except Exception as exc:
            status.update(label="❌ Gate enforcement failed", state="error")
            st.error(f"**Critical error in gate enforcement:** {exc}")
            logger.exception("Gate enforcement error")
            st.stop()

    # -----------------------------------------------------------------------
    # Stage 6: Executive summary (AFTER gates)
    # -----------------------------------------------------------------------
    with st.status("📝 Stage 6: Generating executive summary...", expanded=True) as status:
        try:
            executive_summary = generate_executive_summary(
                contract_name=uploaded_file.name,
                analyses=analyses,
                missing_clauses=missing,
            )
            status.update(label="✅ Executive summary generated", state="complete")
        except LLMError as exc:
            executive_summary = (
                f"Executive summary generation failed: {exc}. "
                "Review the detailed clause findings below."
            )
            status.update(label="⚠️ Summary generation failed (partial)", state="error")

    # Persist to session state. Then rerun so the upload widget clears.
    st.session_state.analyses = analyses
    st.session_state.missing_clauses = missing
    st.session_state.executive_summary = executive_summary
    st.session_state.processing_complete = True
    st.rerun()


# ---------------------------------------------------------------------------
# Results Dashboard
# ---------------------------------------------------------------------------

if st.session_state.processing_complete:
    analyses: list[ClauseAnalysis] = st.session_state.analyses
    missing: list[dict] = st.session_state.missing_clauses

    acceptable     = [a for a in analyses if a.classification == "ACCEPTABLE" and not a.requires_human_approval]
    minor          = [a for a in analyses if a.classification == "MINOR_DEVIATION" and not a.requires_human_approval]
    major          = [a for a in analyses if a.classification == "MAJOR_DEVIATION" and not a.requires_human_approval]
    gated          = [a for a in analyses if a.requires_human_approval]
    gated_cats     = get_hard_gate_categories(playbook)
    non_gated_miss = [m for m in missing if m.get("category") not in gated_cats]

    # -----------------------------------------------------------------------
    # Executive Summary
    # -----------------------------------------------------------------------
    st.header(f"📊 Risk Assessment: {st.session_state.contract_name}")
    st.info(st.session_state.executive_summary)

    # Score cards
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("🟢 Acceptable", len(acceptable))
    c2.metric("🟡 Minor Dev.", len(minor))
    c3.metric("🔴 Major Dev.", len(major))
    c4.metric("⬛ Missing", len(non_gated_miss))
    c5.metric("🔒 Needs Approval", len(gated))

    st.divider()

    # =======================================================================
    # SECTION 1: ACTION REQUIRED — gated clauses, always on top
    # =======================================================================
    if gated:
        st.header(f"🔒 ACTION REQUIRED — Mandatory Human Approval ({len(gated)} item(s))")
        st.markdown(
            "> **These clauses involve liability, indemnification, limitation of damages, "
            "or IP ownership. The AI's analysis is shown for reference, but NO approval "
            "decision has been made. These items cannot be auto-approved. "
            "You must explicitly Approve, Reject, or Escalate each one.**"
        )

        for i, analysis in enumerate(gated):
            key_prefix = f"gated_{i}"
            already_decided = analysis.human_decision is not None

            with st.container():
                st.markdown('<div class="gate-required">', unsafe_allow_html=True)

                # Header row
                col_icon, col_title, col_badge = st.columns([1, 8, 2])
                with col_icon:
                    st.markdown("## 🔒")
                with col_title:
                    st.markdown(
                        f"**{analysis.clause.section_ref}** — `{analysis.clause.category}`"
                    )
                    st.caption(analysis.clause.summary)
                with col_badge:
                    badge_color = {
                        "ACCEPTABLE": "🟢",
                        "MINOR_DEVIATION": "🟡",
                        "MAJOR_DEVIATION": "🔴",
                        "MISSING": "⬛",
                    }.get(analysis.classification, "❓")
                    st.markdown(f"{badge_color} **{analysis.classification}**")
                    st.caption(f"AI confidence: {analysis.confidence:.0%}")

                # AI reasoning
                with st.expander("🤖 AI Analysis (reference only — does not constitute approval)", expanded=True):
                    st.markdown(f"**Risk:** {analysis.risk_explanation}")
                    st.markdown(f"**Standard position:** {analysis.standard_position_ref}")

                    if analysis.clause.original_text:
                        st.markdown("**Original clause text:**")
                        st.code(analysis.clause.original_text, language=None)

                    if analysis.suggested_redline:
                        st.markdown("**AI suggested redline (draft — review before use):**")
                        st.code(analysis.suggested_redline, language=None)

                # Human decision UI
                if already_decided:
                    decision_color = {
                        "APPROVED": "✅", "REJECTED": "❌", "ESCALATED": "📤"
                    }.get(analysis.human_decision, "❓")
                    st.success(
                        f"{decision_color} **Decision recorded:** {analysis.human_decision} "
                        f"at {analysis.decision_timestamp}\n\n"
                        f"**Notes:** {analysis.human_notes or '(none)'}"
                    )
                else:
                    st.markdown('<p class="lock-label">🔒 APPROVAL REQUIRED — AI cannot act on this clause</p>', unsafe_allow_html=True)
                    st.warning(
                        "This clause has not been reviewed. "
                        "Select a decision and provide justification below."
                    )
                    notes_input = st.text_area(
                        "Justification / notes (required for audit trail):",
                        key=f"{key_prefix}_notes",
                        placeholder=(
                            "e.g., 'Accepted vendor position — strategic relationship, "
                            "risk accepted by VP Legal' or 'Rejected — escalated to outside counsel'"
                        ),
                        height=80,
                    )
                    col_a, col_r, col_e = st.columns(3)
                    with col_a:
                        if st.button("✅ Approve", key=f"{key_prefix}_approve", use_container_width=True):
                            record_human_decision(analysis, "APPROVED", notes_input)
                            st.session_state.analyses = analyses
                            st.rerun()
                    with col_r:
                        if st.button("❌ Reject", key=f"{key_prefix}_reject", use_container_width=True):
                            record_human_decision(analysis, "REJECTED", notes_input)
                            st.session_state.analyses = analyses
                            st.rerun()
                    with col_e:
                        if st.button("📤 Escalate to Counsel", key=f"{key_prefix}_escalate", use_container_width=True):
                            record_human_decision(analysis, "ESCALATED", notes_input)
                            st.session_state.analyses = analyses
                            st.rerun()

                st.markdown("</div>", unsafe_allow_html=True)
                st.divider()

    # =======================================================================
    # SECTION 2: MAJOR DEVIATIONS (non-gated)
    # =======================================================================
    if major:
        st.header(f"🔴 Major Deviations — Your Judgment Needed ({len(major)} item(s))")
        st.caption("👤 YOUR DECISION — AI surfaced these. You decide whether to negotiate.")

        for i, analysis in enumerate(major):
            with st.expander(
                f"🔴 {analysis.clause.section_ref} ({analysis.clause.category}) — "
                f"confidence {analysis.confidence:.0%}",
                expanded=False,
            ):
                st.markdown(f"**Summary:** {analysis.clause.summary}")
                st.markdown(f"**Risk:** {analysis.risk_explanation}")
                st.markdown(f"**Standard:** {analysis.standard_position_ref}")
                if analysis.clause.original_text:
                    st.markdown("**Original text:**")
                    st.code(analysis.clause.original_text, language=None)
                if analysis.suggested_redline:
                    st.markdown("**Suggested redline:**")
                    st.code(analysis.suggested_redline, language=None)

    # =======================================================================
    # SECTION 3: MINOR DEVIATIONS (non-gated)
    # =======================================================================
    if minor:
        st.header(f"🟡 Minor Deviations — Review If Time Permits ({len(minor)} item(s))")
        st.caption("🤖 AI Assessed — low risk, but deviates from standard.")

        for analysis in minor:
            with st.expander(
                f"🟡 {analysis.clause.section_ref} ({analysis.clause.category}) — "
                f"confidence {analysis.confidence:.0%}",
                expanded=False,
            ):
                st.markdown(f"**Summary:** {analysis.clause.summary}")
                st.markdown(f"**Risk:** {analysis.risk_explanation}")
                st.markdown(f"**Standard:** {analysis.standard_position_ref}")
                if analysis.clause.original_text:
                    st.code(analysis.clause.original_text, language=None)
                if analysis.suggested_redline:
                    st.markdown("**Suggested redline:**")
                    st.code(analysis.suggested_redline, language=None)

    # =======================================================================
    # SECTION 4: MISSING CLAUSES (non-gated missing — gated missing appear in §1)
    # =======================================================================
    if non_gated_miss:
        st.header(f"⬛ Missing Clauses ({len(non_gated_miss)} item(s))")
        st.caption("These standard provisions were not found in the contract.")

        for m in non_gated_miss:
            with st.expander(
                f"⬛ Missing: {m.get('category', 'unknown')}",
                expanded=False,
            ):
                st.markdown(f"**Why required:** {m.get('reason', 'Standard clause not present.')}")

    # =======================================================================
    # SECTION 5: ACCEPTABLE (collapsed — AI handled)
    # =======================================================================
    if acceptable:
        st.header(f"🟢 Acceptable Clauses — 🤖 AI Assessed ({len(acceptable)} item(s))")
        st.caption("No action needed. Expand to review AI reasoning.")

        for analysis in acceptable:
            with st.expander(
                f"🟢 {analysis.clause.section_ref} ({analysis.clause.category}) — "
                f"confidence {analysis.confidence:.0%}",
                expanded=False,
            ):
                st.markdown(f"**Summary:** {analysis.clause.summary}")
                st.markdown(f"**Why acceptable:** {analysis.risk_explanation}")
                if analysis.clause.original_text:
                    st.code(analysis.clause.original_text, language=None)

    # =======================================================================
    # EXPORT
    # =======================================================================
    st.divider()
    st.header("📥 Export")

    col_full, col_audit = st.columns(2)

    with col_full:
        # Full analysis dump — every clause, all fields
        full_export = {
            "contract_name": st.session_state.contract_name,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "executive_summary": st.session_state.executive_summary,
            "playbook_version": playbook.get("version", "unknown"),
            "metrics": {
                "total": len(analyses),
                "acceptable": len(acceptable),
                "minor_deviations": len(minor),
                "major_deviations": len(major),
                "missing": len(non_gated_miss),
                "gated_for_approval": len(gated),
            },
            "clauses": [
                {
                    "section_ref": a.clause.section_ref,
                    "category": a.clause.category,
                    "summary": a.clause.summary,
                    "original_text": a.clause.original_text,
                    "classification": a.classification,
                    "confidence": a.confidence,
                    "risk_explanation": a.risk_explanation,
                    "standard_position_ref": a.standard_position_ref,
                    "suggested_redline": a.suggested_redline,
                    "requires_human_approval": a.requires_human_approval,
                    "human_decision": a.human_decision,
                    "human_notes": a.human_notes,
                    "decision_timestamp": a.decision_timestamp,
                }
                for a in analyses
            ],
        }
        st.download_button(
            label="📄 Download Full Analysis (JSON)",
            data=json.dumps(full_export, indent=2, default=str),
            file_name=f"contract_analysis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            mime="application/json",
            use_container_width=True,
            help="Complete analysis of all clauses including AI reasoning and redlines.",
        )

    with col_audit:
        # Audit trail — focused on decisions that required human attention
        audit_trail = generate_audit_trail(analyses)
        st.download_button(
            label="🔍 Download Audit Trail (JSON)",
            data=json.dumps(audit_trail, indent=2, default=str),
            file_name=f"audit_trail_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            mime="application/json",
            use_container_width=True,
            help="Audit record: gated clauses, major deviations, human decisions, timestamps.",
        )

    # Pending approvals warning
    pending_approval = [a for a in gated if a.human_decision is None]
    if pending_approval:
        st.warning(
            f"⚠️ {len(pending_approval)} gated clause(s) have not yet received a human decision. "
            "Scroll to the ACTION REQUIRED section above to review and approve/reject/escalate."
        )
    else:
        if gated:
            st.success("✅ All gated clauses have received human decisions.")
