# Logical BOM Agent: Implementation Blueprint

Status: **DRAFT for review. No implementation has started.**
Scope: Agent 2, "Logical BOM" (sub-items: *Develop agent*, *Implement Guardrail, Tracing*, *Develop Eval + Test Agent*).

**Delivery is phase-wise:**
- **Phase 1 (build now): the Logical BOM agent and everything around making its output trustworthy.** This means the agent, the KB retrieval, the guardrails, tracing and the justification output. The Logical BOM tab in the existing UI shows the result.
- **Phase 2 (after Phase 1 is done and reviewed): evaluation and testing.** The golden dataset, metrics, consistency runs and reports. Phase 2 is designed here but not started until Phase 1 is accepted.
- **Phase 3: hardening and hand-off.**

---

## 1. Understanding of the task and scope

**What we build:** one standalone, independently testable module that turns application requirements (functional + non-functional) into a **Logical BOM**. A Logical BOM is the list of provider-neutral logical components the solution needs (e.g. "Generative AI Model", "Short-Term Session Memory", "Perimeter Security"). Every component carries a requirement link, knowledge-base (KB) evidence, dependencies and a validation status.

**What makes it different from the current prototype:** today the LLM decides from general knowledge and the only check is "is the service name in the allowed list". The new module is **evidence-driven**. The LLM *proposes*, deterministic code *disposes*. A component is accepted only if it passes the guardrails (section 7).

**In scope**
- Requirement intake and validation, requirement understanding, static-KB retrieval.
- BOM generation, guardrails, tracing, and a separate evaluation/test harness.
- A versioned input/output contract and a thin integration interface.

**Out of scope (this phase)**
- Pricing, live cloud APIs, SKU/size/quantity decisions, databases, live web retrieval.
- Any change to the existing platform, other teams' services, or the existing frontend/backend.
- **Platform behaviour:** the platform keeps working exactly as it does today. The Logical BOM agent is added only for the **Logical BOM tab**, which is where the logical BOM is generated. The agent's guardrails, justification and (in Phase 2) evaluation all apply there, and nowhere else.
---

## 2. Existing functionality that stays untouched

Inspected in this repo (`RE/`):

| Existing item | Status |
|---|---|
| `backend/app.py` (FastAPI, `/api/bom`, `/api/trace`) | **Untouched** |
| `backend/graph.py` (LangGraph: load_kb → prompt → LLM → validate → prices → calculate) | **Untouched** |
| `backend/prompts.py`, `catalog.py`, `pricing.py`, `schemas.py`, `tracing.py`, `test_pricing.py` | **Untouched** (read for reference only) |
| `frontend/index.html` | **Untouched** |
| `KnowledgeBase/*.md` | **Read-only input.** We do not edit these files. Derived artifacts are generated into the new module folder. |

The new module lives in its own top-level folder (`logical_bom_agent/`, section 12). It imports **nothing** from `backend/`.

---

## 3. Proposed modular architecture

Plain Python pipeline, no agent framework. The flow is linear with one bounded repair loop, so LangGraph adds nothing here. The only LLM-specific dependency is a small adapter around `langchain-core` chat models. That library is already in `backend/requirements.txt`, and it keeps the same provider choices (OpenAI-compatible, Azure OpenAI, Anthropic, Gemini).

### Production generation workflow

```
Application Requirements (JSON)
   │
   ▼
[1] Input Validation ──────────────► reject / NEEDS_INFO (schema, empty, too short, bad enum)
   │
   ▼
[2] Requirement Understanding (LLM, structured)
   │     → atomic requirements R1..Rn (type FR/NFR, category, measurable?, ambiguity flags)
   ▼
[3] KB Retrieval (deterministic, no LLM)
   │     → candidate logical components + evidence snippets (with IDs) per requirement
   ▼
[4] Logical BOM Generation (LLM, structured, constrained to retrieved candidates)
   │     → proposed components, each citing requirement IDs + KB evidence IDs
   ▼
[5] Guardrails & Validation (deterministic)  ──► fail → repair feedback → back to [4] (max 2 retries)
   │
   ▼
[6] Assembly → Logical BOM Output (+ gaps, rejected alternatives, human-review list)
   │
   ▼
[7] Tracing (spans every step above, written continuously)
```

### Evaluation workflow (separate, never in the production path)

```
Golden dataset ─► runs production pipeline N times ─► Evaluator (deterministic metrics + optional LLM judge)
                                                    ─► Evaluation report (JSON + Markdown)
```

**Rule:** the evaluator may *call* the agent's public interface, but the agent never imports the evaluator. Production code has no dependency on test data.

---

## 4. Responsibilities of each internal module

| Module | Responsibility | LLM? |
|---|---|---|
| `contract/schemas.py` | Pydantic models for input, output, validation report, trace events | no |
| `input_validation.py` | Schema check, length/language sanity, enum checks, returns `NEEDS_INFO` items | no |
| `requirements.py` | Turn free text into atomic, numbered requirements; flag ambiguity | yes |
| `kb/loader.py` | Parse the static KB into a structured, versioned **KB index** (section 6) | no |
| `kb/retriever.py` | Select candidate components and evidence snippets for each requirement | no |
| `generator.py` | Propose the BOM from the retrieved candidates only; returns structured JSON | yes |
| `guardrails/` | One file per check (section 7); the runner executes all and aggregates | no |
| `assembler.py` | Final BOM, coverage/gaps, rejected alternatives, status decision | no |
| `tracing/` | Span recorder, JSONL writer, secret scrubber | no |
| `llm_client.py` | Provider adapter, `temperature=0`, JSON parse + one-shot repair | n/a |
| `api.py` | Integration interface: Python function + optional standalone HTTP service | no |
| `evaluation/` | Dataset loader, metrics, runner, report writer (separate package) | optional judge |

---

## 5. Logical BOM Agent design

**Principle: retrieve, constrain, justify, verify.**

1. **Requirement Understanding.** The LLM splits the input into atomic requirements `R1..Rn`, each with `type` (FR/NFR), `category` (e.g. availability, residency, channel, memory, security), and `measurable` (true/false). It also lists `ambiguities` and `conflicts` it can see (e.g. "99.99% availability" with "single zone"). It may not add requirements that are not in the text.
2. **Retrieval** (deterministic, section 6) produces a candidate set. The generator may **only** select from it.
3. **Generation.** For each selected component the LLM must output the fields in section 10. The prompt is built from the retrieved evidence only. It does not carry the whole KB or general instructions to "be thorough". Over-inclusion is now controlled by guardrails, not by prompt wording.
4. **Rejected alternatives.** For each candidate that was retrieved but not selected, the LLM gives a reason (`not_required`, `covered_by_<id>`, `conflicts_with_<id>`, `insufficient_info`). Guardrails check that every candidate is either selected or has a rejection reason.
5. **Missing info.** If a needed component depends on information the requirements do not give (e.g. a data-residency region, an auth method), the agent emits a `needs_info` item. It does **not** assume a value. Assumptions are allowed only when listed explicitly in `assumptions[]` and flagged for human validation.
6. **Determinism.** `temperature=0`, fixed prompt version, fixed KB version, candidates sorted by stable ID. Output carries all three versions for reproducibility.

---

## 6. Static knowledge-base retrieval strategy

### 6.1 What exists today (facts from the repo)

- `01_Architecture_Overview.md`: 9 layers + cross-cutting Security & Governance, layer purposes.
- `02_L3_GCP_Component_Overview.md`: per-layer physical components and the interaction sequences.
- `03_GCP_BOM.md`: recommended services per layer and the *Logical → Physical Component Mapping* (Tables A/B).
- **Known gap:** `03_GCP_BOM.md` states that the mapping table is cut off at the bottom (last captured row: *Code Execution Sandbox*). Rows below are **not in the KB**. The agent must treat those as unknown, never fill them in from general knowledge.
- **Known gap:** the KB has *no explicit rules* for "requirement X ⇒ component Y" or "component A requires component B". These must be authored (6.3), otherwise dependency and necessity checks have nothing to check against.

### 6.2 KB index (derived, versioned)

`kb/build_index.py` parses the markdown deterministically (no LLM) into `kb_index.json`. The Markdown files stay the source of truth. The index is regenerated and its hash recorded as `kb_version`.

```json
{
  "kb_version": "sha256:ab12…",
  "layers": [{"id": "memory", "name": "Knowledge & Memory", "purpose": "…", "source": "01_Architecture_Overview.md §3"}],
  "components": [{
    "id": "LC-MEM-002",
    "name": "Short-Term Session Memory",
    "layer": "memory",
    "description": "…",
    "physical_hint": ["Memorystore"],
    "evidence": [{"id": "EV-0042", "source": "03_GCP_BOM.md", "section": "§2 Table A", "quote": "…verbatim row text…"}]
  }]
}
```

Every `evidence.quote` is a **verbatim** span of the source file, so guardrail G3 can verify it by exact substring match against the original.

### 6.3 Rules file (new, small, human-authored)

`kb/rules.yaml` holds the knowledge the markdown does not state explicitly. Each rule must reference the evidence it is based on and be **approved by an architect before use**:

```yaml
- id: RULE-DEP-004
  type: requires            # requires | excludes | triggers | implies_gap
  subject: LC-MEM-004       # Long-Term Memory / RAG
  object: LC-DATA-005       # Vector DB
  evidence: [EV-0107]
  note: "RAG needs a vector store (03_GCP_BOM §1, Knowledge & Memory row)"
- id: RULE-TRG-011
  type: triggers
  when: {category: data_residency}
  component: LC-SEC-006
  evidence: [EV-0210]
```

Rules are the only place where inference lives, and they are reviewable, versioned and testable. **If a rule has no evidence ID, the loader rejects it.**

### 6.4 Retrieval algorithm (deterministic)

1. Map each requirement's `category` and keywords to layers (a small lookup table: `category_map.yaml`).
2. Collect all components of those layers, plus components pulled in by `triggers` rules.
3. Add dependency closure via `requires` rules (so a required Vector DB is a candidate even if no requirement mentions it).
4. Attach the evidence snippets of each candidate.
5. Output `candidates[]` with `why_retrieved` (which requirement, rule or layer matched).

Lexical/keyword plus rule-based retrieval is sufficient for a KB of roughly 30 KB of markdown. **No embeddings or vector DB**, which respects the "no new infrastructure" constraint. This can be revisited if the KB grows by an order of magnitude.

---

## 7. Guardrails design and validation mechanisms

All guardrails are **deterministic code**. The LLM never validates itself. The runner executes every check and returns a full report (no early exit), so the repair prompt can list all violations at once.

| ID | Check | Fails when | Severity |
|---|---|---|---|
| G1 | **Structured output** | JSON invalid or doesn't match the schema | blocking |
| G2 | **KB membership** | Component ID/name not in the KB index (no invented components) | blocking |
| G3 | **Evidence verification** | A cited evidence ID doesn't exist, or the quote isn't a verbatim substring of the source file | blocking |
| G4 | **Evidence presence** | Component has zero evidence IDs | blocking |
| G5 | **Requirement linkage** | Component cites no requirement and isn't a rule-mandated dependency or baseline | blocking |
| G6 | **Requirement ID validity** | Cited requirement ID doesn't exist | blocking |
| G7 | **Dependency closure** | A `requires` rule's object is missing from the BOM (and not explained as `needs_info`) | blocking |
| G8 | **Exclusion / conflict** | Two components violate an `excludes` rule | blocking |
| G9 | **Redundancy** | Duplicate component, or two components with the same logical role and no differentiating requirement | warning → blocking if duplicate |
| G10 | **Unsupported specification** | A number, region, SLA, tier or product claim appears that is in neither the requirements, the KB, nor `assumptions[]` | blocking |
| G11 | **Coverage** | A requirement has no component and no entry in `unaddressed_requirements` | blocking |
| G12 | **Candidate accounting** | A retrieved candidate is neither selected nor rejected with a reason | warning |
| G13 | **Ambiguity gate** | A requirement the BOM depends on is flagged ambiguous/conflicting and the BOM doesn't carry a `needs_info` for it | blocking |
| G14 | **Justification quality** | Justification empty, under minimum length, or only restates the component name | warning |

**Outcome logic**

- Any blocking failure ⇒ feedback to the generator, retry (max 2).
- Still failing after retries ⇒ status `REJECTED`, with the full violation list. The agent does **not** return a partial BOM as if it were valid.
- Only warnings ⇒ `ACCEPTED_WITH_WARNINGS`, with the warnings listed.
- Any `needs_info` or human-validation items ⇒ `NEEDS_INFO` or `ACCEPTED` with `human_review[]` populated (section 10).

Per-component `validation_status` ∈ `VALIDATED | VALIDATED_WITH_WARNINGS | NEEDS_HUMAN_REVIEW`. A component that fails a blocking guardrail never appears in the BOM. It goes to `rejected_components[]` with the reason.

**Honest limit of G10:** detecting "unsupported specification" is heuristic (regex for numbers, units, and capitalised product names, matched against allowed sources). It will catch most cases, but not all. That is why the evaluation suite includes dedicated hallucination probes (section 9).

---

## 8. Tracing and observability design

- One `trace_id` per run. Each step is a **span**: `{span_id, name, start, end, status, attempt, input_ref, output_ref, error}`.
- **Decision log** (structured, *not* chain-of-thought): one entry per candidate, e.g.
  `{component:"LC-MEM-004", decision:"included", requirements:["R3"], evidence:["EV-0107"], rule:"RULE-DEP-004", guardrails:{G2:"pass",G3:"pass"}}`
  and for exclusions `{decision:"rejected", reason:"covered_by_LC-MEM-002"}`.
- Captured per run: raw input, normalized requirements, retrieval result (candidates + evidence IDs), exact prompts and raw LLM answers (with token usage and model), every guardrail result per attempt, retries with the feedback text that was sent, final BOM, status, versions (`kb_version`, `prompt_version`, `rules_version`, `module_version`).
- **Storage:** append-only JSONL per run in `traces/` (configurable path), plus an in-memory ring buffer for the latest N runs. No database.
- **Access:** `get_trace(trace_id)` function and `GET /v1/trace/{trace_id}` in the HTTP interface.
- **Safety:** API keys are never put in the trace. Provider endpoints are reduced to the host. Traces contain customer requirement text, so the trace directory needs the same handling as the input data (see risks).
- **Optional:** emit OpenTelemetry/LangSmith-compatible spans later. Not in the first version.

This reuses the *ideas* of the existing `backend/tracing.py` (allow-list outputs, key scrubbing, ring buffer) but is a separate implementation. It does not import it.

---

## 9. Evaluation and testing architecture

> **Phase 2.** This section is the design for the evaluation work. It is **not built in Phase 1**. The guardrail mutation tests (9.2, metric 10) are the exception: they are part of Phase 1 because they prove the guardrails work.

### 9.1 Golden dataset (`evaluation/datasets/`)

One JSON file per case:

```json
{
  "case_id": "TC-007",
  "category": "positive | negative | edge | ambiguous | conflicting | hallucination_probe",
  "requirements": {"functional": "…", "non_functional": "…"},
  "expected": {
    "must_include": ["LC-MEM-002", "LC-DATA-005"],
    "must_not_include": ["LC-X-009"],
    "expected_dependencies": [["LC-MEM-004", "LC-DATA-005"]],
    "expected_unaddressed": [],
    "expected_needs_info": ["data_residency_region"],
    "expected_status": "ACCEPTED",
    "expected_justifications": {"LC-MEM-002": {"requirement_keys": ["R2"], "evidence_ids": ["EV-0042"]}}
  },
  "reviewed_by": "architect name", "reviewed_on": "date"
}
```

**Minimum first set: 30 cases**, spread as: 10 positive (different use-case types), 5 negative (empty/garbled/off-topic input), 5 edge (very short, very long, NFR-only, FR-only), 5 ambiguous, 3 conflicting, 2 hallucination probes (requirements that tempt non-KB components).
**Expected results must be reviewed by an architect.** Cases the model wrote itself would only prove the model agrees with itself.

### 9.2 Metrics

| # | Dimension | Metric | How |
|---|---|---|---|
| 1 | Requirement coverage | % of requirements mapped to ≥1 component or listed as unaddressed | deterministic |
| 2 | Component correctness | precision / recall / F1 vs `must_include` and `must_not_include` | deterministic |
| 3 | Justification accuracy | % of components whose cited evidence + requirement match expected; plus G3 pass rate | deterministic (+ optional judge for wording) |
| 4 | Completeness | recall of `must_include` essential set | deterministic |
| 5 | Redundancy | count of duplicate / `must_not_include` hits | deterministic |
| 6 | Dependency correctness | % of expected dependency edges present, 0 invalid edges | deterministic |
| 7 | KB compliance | % components passing G2 + G3 (target is 100%, enforced by guardrails) | deterministic |
| 8 | Consistency | run each case **k=5** times; Jaccard similarity of component sets; % identical status | deterministic |
| 9 | Behaviour on bad input | % of negative/ambiguous/conflicting cases with the expected status and `needs_info` items | deterministic |
| 10 | Guardrail effectiveness | % of injected violations (mutation tests) caught by the intended guardrail | deterministic |

**Guardrail mutation tests** need no LLM: take a known-good BOM and corrupt it (delete a dependency, fabricate a component, alter a quote, drop a requirement link). Each guardrail must flag its own mutation. These run in CI on every change.

### 9.3 Targets (proposed, to be agreed, not guarantees)

| Metric | Target for v1 |
|---|---|
| KB compliance (G2/G3) | 100% (enforced, so any miss is a bug) |
| Hallucinated components in accepted output | 0 on the golden set |
| Component recall (essential) | ≥ 90% |
| Component precision | ≥ 90% |
| Dependency correctness | ≥ 95% |
| Requirement coverage | ≥ 95% |
| Consistency (k=5, Jaccard) | ≥ 0.90 |
| Correct handling of negative/ambiguous/conflicting | ≥ 90% |
| Guardrail mutation detection | 100% |

We report measured numbers per release. We do **not** claim 100% accuracy. The targets are what we measure against.

### 9.4 Evaluation runner and reports

`python -m evaluation.run --dataset datasets/ --k 5 --out reports/` produces `report.json` (all metrics, per-case results) and `report.md` (human summary: metric table, failing cases with diffs, comparison against the previous run). Optional LLM-judge scoring is limited to the *wording quality* of justifications. Pass/fail on correctness stays deterministic. Evaluation runs also write production-format traces, so a failing case can be opened and inspected.

---

## 10. Input/output schemas with examples

### 10.1 Input

```json
{
  "schema_version": "1.0",
  "request_id": "optional-caller-id",
  "requirements": {
    "functional": "Customer-support agent that answers order-status questions over web chat and WhatsApp, reads orders from the ERP and answers policy questions from PDF documents.",
    "non_functional": "Availability 99.9%, p95 latency under 5 s, 5,000 chats/day, data must stay in India, PII must be masked."
  },
  "options": {"max_retries": 2, "kb_id": "default", "language": "en"},
  "llm": {"provider": "openai_compatible", "endpoint": "https://…", "model": "…", "api_key": "***"}
}
```

`llm.api_key` is supplied per call or via environment, **never logged or traced**.

### 10.2 Output

```json
{
  "schema_version": "1.0",
  "request_id": "…",
  "trace_id": "lb-20261123-0042",
  "status": "ACCEPTED | ACCEPTED_WITH_WARNINGS | NEEDS_INFO | REJECTED | ERROR",
  "versions": {"module": "1.0.0", "kb": "sha256:ab12…", "rules": "…", "prompt": "…"},
  "requirements": [
    {"id": "R1", "type": "FR", "category": "channel", "text": "Answer order-status questions over web chat", "measurable": false, "ambiguous": false},
    {"id": "R4", "type": "NFR", "category": "availability", "text": "Availability 99.9%", "measurable": true, "ambiguous": false}
  ],
  "components": [{
    "id": "LC-MEM-004",
    "name": "Long-Term Memory / RAG",
    "layer": "memory",
    "purpose": "Grounds answers in the policy PDFs",
    "justification": "Policy questions must be answered from PDF documents, which needs retrieval over an indexed knowledge store.",
    "satisfies": ["R3"],
    "evidence": [{"id": "EV-0107", "source": "03_GCP_BOM.md", "section": "§1", "quote": "…verbatim…"}],
    "depends_on": ["LC-DATA-005"],
    "constraints_assumptions": ["Document volume not stated (see needs_info)"],
    "validation_status": "VALIDATED",
    "guardrail_results": {"G2": "pass", "G3": "pass", "G7": "pass"}
  }],
  "rejected_components": [
    {"id": "LC-CH-005", "name": "Voice channel", "reason": "not_required", "detail": "No voice requirement in input"}
  ],
  "unaddressed_requirements": [{"id": "R5", "reason": "No KB component addresses 'WhatsApp' channel"}],
  "needs_info": [{"key": "data_residency_region", "question": "Which country/region must data stay in?", "blocks": ["LC-SEC-006"]}],
  "assumptions": [{"text": "Single business domain assumed", "needs_human_validation": true}],
  "human_review": ["LC-SEC-006"],
  "warnings": [{"guardrail": "G14", "component": "LC-DATA-001", "message": "Justification is generic"}],
  "errors": [],
  "summary": {"requirements": 5, "covered": 4, "components": 12, "retries": 1}
}
```

### 10.3 Error and validation response

```json
{
  "status": "REJECTED",
  "trace_id": "…",
  "errors": [{"code": "GUARDRAIL_BLOCKING", "guardrail": "G3", "component": "LC-X", "message": "Quote not found in 03_GCP_BOM.md"}]
}
```

Error codes: `INVALID_INPUT`, `NEEDS_INFO`, `GUARDRAIL_BLOCKING`, `LLM_UNAVAILABLE`, `LLM_BAD_OUTPUT`, `KB_NOT_FOUND`, `INTERNAL`.

---

## 11. Integration strategy with the existing platform

The platform calls **one function or one HTTP endpoint**. It needs no knowledge of the internals.

1. **Python function (primary):** `from logical_bom_agent import generate_logical_bom` → `generate_logical_bom(request: dict) -> dict` (input 10.1, output 10.2). Never raises for business failures. Those come back as `status` plus `errors[]`. Only programmer errors raise.
2. **HTTP service (optional, same contract):** `logical_bom_agent/service.py` is a *separate* FastAPI app on its own port:
   - `POST /v1/logical-bom` → 10.2
   - `GET /v1/trace/{trace_id}`
   - `GET /healthz` (reports `kb_version`, `module` version)
   - HTTP codes: 200 for any completed run (the outcome is in `status`), 400 `INVALID_INPUT`, 502 `LLM_UNAVAILABLE`, 500 `INTERNAL`.
3. **No edits to the platform.** If the team wants it wired into `backend/app.py`, that is a later, explicitly approved change of about 5 lines (an import and a route). It is not part of this work.
4. **Versioned contract:** `schema_version` in input and output. Additive changes stay `1.x`.
5. **Configuration** (environment variables or a `config.yaml`, with env taking precedence):

| Setting | Purpose | Default |
|---|---|---|
| `LBOM_KB_DIR` | Path to KB markdown | `../KnowledgeBase` |
| `LBOM_RULES_FILE` | Path to `rules.yaml` | module default |
| `LBOM_TRACE_DIR` | Trace JSONL output | `./traces` |
| `LBOM_MAX_RETRIES` | Repair retries | `2` |
| `LBOM_LLM_*` | Provider / model / endpoint / key (fallback when not passed per call) | none |
| `LBOM_TRACE_RING` | Runs kept in memory | `50` |

6. **KB contract for other teams:** the KB is markdown files in a documented structure (headings, tables). `kb/build_index.py --check` validates a KB folder and fails with a precise message if a section is missing. So if the KB is updated, breakage shows at build time, not at runtime.

---

## 12. Suggested project folder structure

```
logical_bom_agent/                 # new, self-contained; nothing else in the repo is touched
├── README.md                      # how to run, contract, config
├── requirements.txt               # pydantic, pyyaml, httpx/langchain-core (+ pytest for dev)
├── logical_bom_agent/
│   ├── __init__.py                # exports generate_logical_bom, get_trace
│   ├── api.py                     # public function
│   ├── service.py                 # optional standalone FastAPI app
│   ├── config.py
│   ├── contract/schemas.py
│   ├── input_validation.py
│   ├── requirements.py
│   ├── generator.py
│   ├── assembler.py
│   ├── llm_client.py
│   ├── prompts/                   # versioned prompt files
│   ├── kb/
│   │   ├── build_index.py
│   │   ├── loader.py
│   │   ├── retriever.py
│   │   ├── rules.yaml             # human-authored, evidence-backed, architect-approved
│   │   ├── category_map.yaml
│   │   └── kb_index.json          # generated (git-tracked for review)
│   ├── guardrails/
│   │   ├── runner.py
│   │   └── g01_schema.py … g14_justification.py
│   └── tracing/
│       ├── recorder.py
│       └── store.py
├── evaluation/                    # separate package; not imported by production code
│   ├── datasets/                  # golden cases
│   ├── metrics.py
│   ├── mutation_tests.py
│   ├── run.py
│   └── reports/                   # generated
└── tests/                         # unit tests (guardrails, retriever, schemas, KB index)
```

---

## 13. Step-by-step implementation plan

Delivery is in three phases. **Phase 2 does not start until Phase 1 is built, run and reviewed.**

### Phase 0: Alignment (before any code)
- Approve this blueprint. Answer the open questions (section 16).
- Nominate an architect to review `rules.yaml` (needed in Phase 1) and the golden expectations (needed in Phase 2).

### Phase 1: Logical BOM agent + guardrails (+ tracing)
Tracked sub-items: *Develop agent* and *Implement Guardrail, Tracing*.
**Goal:** a working, standalone Logical BOM agent whose output is evidence-backed and guardrail-checked, shown in the Logical BOM tab. The agent is built as its own module (`logical_bom_agent/`), separate from the existing cost agent.

**1A. Contract and knowledge base**
1. Contract: input/output schemas and examples (section 10); `generate_logical_bom` returning a canned result so the interface is fixed first.
2. KB index builder and `--check` validator; produce `kb_index.json`; list the KB gaps found (for example the cut-off mapping table).
3. Author `rules.yaml` and `category_map.yaml` with the architect; each rule cites evidence.

**1B. The agent**
4. Input validation.
5. Requirement understanding (LLM, structured output).
6. Deterministic KB retriever.
7. Generator prompt and `llm_client`; first end-to-end Logical BOM with justification, requirement mapping, dependencies and rejected alternatives.
8. Assembler and status logic (`ACCEPTED`, `NEEDS_INFO`, `REJECTED`, and so on).

**1C. Guardrails**
9. Guardrails G1–G14 (section 7), each with a unit test.
10. Guardrail mutation tests (corrupt a good BOM; each guardrail must catch its own defect). These need no LLM and are the Phase 1 proof that the guardrails work.
11. Repair loop: violations go back to the generator as feedback, max 2 retries; after that the status is `REJECTED`.

**1D. Tracing**
12. Span recorder, decision log, JSONL store, `get_trace`, key scrubbing (section 8).

**1E. Integration into the Logical BOM tab**
13. A thin entry point (Python function, plus the optional separate HTTP service) that the Logical BOM tab calls. The rest of the platform is not changed.
14. The tab shows status, components with justification and evidence, dependencies, rejected components, `needs_info` items, guardrail results and the trace.

**Phase 1 exit criteria**
- The agent produces a Logical BOM for a sample use case end to end.
- Every accepted component has requirement links and KB evidence that verifies.
- All unit and mutation tests pass; every guardrail catches its own injected defect.
- A trace exists for every run, with no API key in it.
- The existing platform behaves exactly as before.

### Phase 2: Evaluation and testing (starts only after Phase 1 is accepted)
Tracked sub-item: *Develop Eval + Test Agent*.
1. Dataset schema and the first 30 architect-reviewed cases (section 9.1).
2. Metrics runner (section 9.2) and consistency runs (k=5).
3. Report generator, baseline report, targets vs. actuals (section 9.3).
4. Tune the prompts, rules and guardrails against what the evaluation finds (each change bumps a version).
5. CI hook: unit and mutation tests on every change, evaluation on demand.

**Phase 2 exit criteria:** a baseline evaluation report exists and the agreed release gate (section 14) passes, or the exceptions are documented and approved.

### Phase 3: Hardening and hand-off
- Documentation and a walk-through of the integration with the platform team.
- Agree the final contract and the KB-update process.

---

## 14. Testing strategy and measurable evaluation metrics

Phase 1 delivers the first three rows (unit, mutation, contract). Phase 2 adds the golden evaluation, consistency and regression rows.

| Layer | What | Needs LLM? | When |
|---|---|---|---|
| Unit | Schemas, input validation, KB index builder, retriever, each guardrail | no | every change |
| Mutation | Each guardrail catches its injected defect | no | every change |
| Contract | Output of canned/mock LLM validates against the schema; error codes correct | no (mock) | every change |
| Golden evaluation | Metrics in 9.2 over the 30+ cases | yes | on demand / release |
| Consistency | k=5 repeats per case | yes | on demand / release |
| Regression | Compare report to previous baseline; fail if a metric drops by more than a threshold | yes | release |

Release gate (proposed): all unit/mutation tests green, KB compliance 100%, zero hallucinated components in accepted outputs, and the other metrics at or above 9.3 (or an approved, documented exception).

---

## 15. Potential limitations, risks, and mitigation

| Risk | Impact | Mitigation |
|---|---|---|
| **The KB has gaps** (truncated mapping table in `03_GCP_BOM.md`; no explicit necessity/dependency rules) | The agent can only be as complete as the KB; missing rows mean missing components | Report gaps found by `build_index --check`; mark affected requirements `unaddressed`; do not fill from general knowledge; extend the KB through its owners |
| **`rules.yaml` is hand-authored** | Wrong rule ⇒ wrong BOM, silently | Every rule cites evidence; architect review; version + hash in every output; rule unit tests |
| **Golden-set quality** | Weak expectations ⇒ meaningless metrics | Architect-reviewed expectations; track `reviewed_by`; treat model-written cases as drafts only |
| **G10 (unsupported spec) is heuristic** | Some hallucinated specs may pass | Keep specs out of scope (logical only); hallucination probe cases; flag any residual number/product text for human review |
| **LLM non-determinism** | Different outputs for same input | `temperature=0`, constrained candidates, k=5 consistency metric; some models reject `temperature` (existing code already handles this, so reuse the idea) |
| **Over-rejection** (strict guardrails reject good BOMs) | Poor usability | Distinguish blocking vs. warning; measure false-reject rate in evaluation; tune with evidence |
| **Static KB drift vs. the live reference site** | BOM reflects an outdated architecture | `kb_version` stamped on every output; the KB-refresh/live-retrieval approach discussed earlier is a separate, later phase |
| **Sensitive data in traces** | Requirement text may be confidential | Configurable trace dir and retention, no keys stored, document handling; optional redaction hook |
| **Scope creep into pricing/sizing** | Dilutes the agent | Explicitly out of scope; the output has no SKU/size/qty fields |
| **"100% accuracy" expectation** | Mismatched stakeholder expectations | Report measured metrics against agreed targets, never a blanket accuracy claim |

---

## 16. Open questions (need your confirmation before implementation)

1. **Logical component naming:** is the "Logical BOM" provider-neutral logical components (my assumption), with the GCP service as an optional `physical_hint`, or must it list GCP services directly?
2. **Component catalog source:** is the KB markdown the *only* allowed source, or does the team have an authoritative logical-component list (the "Logical → Physical Mapping" table beyond the cut-off)? Can we get the full, uncut table?
3. **Rules authorship:** who is the architect/SME who will approve `rules.yaml` and the golden expectations?
4. **Quantities/sizing:** confirmed out of scope for the Logical BOM (no counts, SKUs, vCPU/RAM)?
5. **Platform integration boundary:** does the platform expect a Python import, an HTTP call, or a specific existing interface contract from the other teams that we should match?
6. **LLM provider** for this module: same provider options as the current app (OpenAI-compatible, Azure OpenAI, Anthropic, Gemini)?
7. **Other clouds:** the KB is GCP-only today. Should the logical layer stay provider-neutral so Azure/AWS KBs can be plugged in later via `kb_id`?
8. **Targets:** are the proposed v1 targets in 9.3 acceptable, and is a 30-case golden set enough for the first release?

**Next step:** after your review and answers, I will start Phase 1. I will not change anything outside `logical_bom_agent/` without your approval.
