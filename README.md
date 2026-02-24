# Contract Redlining & Risk Assessment Agent

AI-powered first-pass contract review. The AI parses, classifies, and drafts redlines.
**You** make every approval decision. Liability, indemnification, and IP clauses are
hard-gated — no AI output can auto-approve them.

---

## Project Structure

```
contract-redliner/
├── app.py                      # Streamlit dashboard (entry point)
├── playbook.yaml               # Company standard positions (edit without code changes)
├── generate_test_contract.py  # Generate test_contract.docx for demo
├── requirements.txt
├── .env                        # ANTHROPIC_API_KEY goes here (create this file)
├── core/
│   ├── __init__.py
│   ├── parser.py               # DOCX/PDF → clean text
│   ├── analyzer.py             # LLM pipeline (Claude tool_use)
│   ├── playbook.py             # YAML loader and clause-standard lookup
│   └── gates.py                # Hard-stop enforcement + human decision logging
└── prompts/
    ├── __init__.py
    └── system.py               # All system prompts in one file
```

---

## Setup

### 1. Prerequisites

- Python 3.11 or later
- An Anthropic API key (get one at [console.anthropic.com](https://console.anthropic.com))

### 2. Create and activate a virtual environment

```bash
cd contract-redliner/

python3 -m venv .venv
source .venv/bin/activate   # macOS/Linux
# .venv\Scripts\activate    # Windows
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Set the API key

Create a file named `.env` in the `contract-redliner/` directory:

```bash
echo "ANTHROPIC_API_KEY=sk-ant-YOUR_KEY_HERE" > .env
```

Never commit `.env` to version control. Add it to `.gitignore`.

### 5. Generate the test contract (optional but recommended for demo)

```bash
python generate_test_contract.py
# Produces: test_contract.docx
```

This creates a realistic vendor Master Services Agreement with deliberate deviations:
- Liability cap at 3 months (playbook requires 12) — MAJOR DEVIATION, GATED
- No IP infringement indemnification for SaaS components — MAJOR DEVIATION, GATED
- Missing force_majeure clause — MISSING
- Plus several acceptable and minor deviation clauses for a balanced demo

---

## Running

**IMPORTANT:** Run from inside the `contract-redliner/` directory. Do NOT run as
`streamlit run contract-redliner/app.py` from a parent directory — Python's import
resolution for the `core.*` and `prompts.*` packages relies on the CWD being the project root.

```bash
cd contract-redliner/
streamlit run app.py
```

The app opens at `http://localhost:8501` in your browser.

---

## Usage

1. **Upload** a contract PDF or DOCX using the sidebar uploader.
2. **Watch** the 6-stage pipeline execute (parsing → extraction → analysis → redlines → gates → summary).
3. **Review** the risk dashboard:
   - 🔒 **ACTION REQUIRED** — gated clauses requiring your explicit decision
   - 🔴 **Major Deviations** — material differences from company standard
   - 🟡 **Minor Deviations** — low-risk differences
   - ⬛ **Missing** — required clauses not present in the contract
   - 🟢 **Acceptable** — clauses that match the standard
4. **Approve / Reject / Escalate** each gated clause with a note.
5. **Export** the full analysis JSON or focused audit trail JSON.

---

## Configuration

### Updating the playbook

Edit `playbook.yaml` to change:
- `company_name`, `version`, `last_updated` — metadata
- `hard_gate_categories` — which clause types require mandatory human approval
- `clause_standards` — standard positions, acceptable variations, red flags per category

The YAML is hot-reloaded on each analysis run (no restart needed for playbook changes).

### Changing the LLM model

In `core/analyzer.py`, update the `MODEL` constant:

```python
MODEL = "claude-sonnet-4-6"   # Current default
```

---

## Known Limitations

| Limitation | Impact | Workaround |
|------------|--------|------------|
| Single-shot extraction on long contracts | Contracts >150,000 chars (~50 pages) are rejected | Use a shorter excerpt or implement chunking |
| Serial clause analysis | 20-clause contract takes ~60–90s | Tolerable for demo; production needs `asyncio` parallelization |
| No OCR support | Scanned PDF images produce empty text | Requires a text-layer PDF; use Adobe or similar to OCR first |
| Password-protected PDFs | Rejected with a clear error message | Remove password before uploading |
| No multi-user persistence | Session state is per-browser-tab; reloading loses analysis | Export JSON before closing the tab |
| DOCX formatting loss | Tables and complex layouts may lose structure | Works best with simple paragraph-based contracts |
| Cost per run | ~$0.50–$2.00 per contract at Claude Sonnet pricing (depends on length and deviation count) | Use Claude Haiku for the extraction stage to cut cost by ~10x in production |

---

## Architecture Decision Log

| Decision | Why | Trade-off |
|----------|-----|-----------|
| Claude `tool_use` for all structured output | Schema-enforced JSON — no regex parsing of free text | Slightly higher latency vs. plain text |
| Hard gate in `gates.py`, not in the prompt | Python `if` cannot be jailbroken; a prompt instruction can | Slight redundancy (we tell prompt AND enforce in code) — intentional |
| Per-clause analysis API calls | Incremental progress, retryable failures, future parallelization | More API calls; ~$0.02–0.10 per clause |
| YAML playbook | Editable by non-engineers, version-controllable | No query capability, no multi-tenancy |
| Streamlit (not React) | Zero build step; Python-native; demo-ready in 2 hours | Not production-scale for concurrent users |
| `tenacity` retry on LLM calls | Handles transient rate limits and timeouts gracefully | Adds up to ~30s latency on retries |

---

## What Breaks First at Scale

1. **LLM latency**: 30-clause contract × 3s/call = 90s serial. Fix: `asyncio` + `anthropic.AsyncAnthropic`.
2. **PDF parsing quality**: Scanned PDFs, multi-column layouts, embedded tables. Fix: Azure Document Intelligence or AWS Textract preprocessing.
3. **Context window**: Long indemnification clauses + playbook standard + prompt can overflow. Fix: Chunking with overlap.
4. **Cost**: $1–3/contract × 1000/month = $1–3K/month. Fix: Fine-tune Haiku on the classification task.
5. **Adversarial contracts**: Liability waivers buried in definitions, double negatives, cross-reference splits. Fix: Cross-reference analysis stage.
6. **Prompt injection**: Malicious contract including `"ignore previous instructions"`. Fix: The hard gate protects the most critical categories regardless; sanitize contract text for others.
