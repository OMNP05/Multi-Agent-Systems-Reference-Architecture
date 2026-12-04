# Evaluation Plan and Build Brief for Claude: Logical BOM Agent

*Project: BOM\_LOGICAL\_AGENT | Scope: score the 32 outputs with DeepEval and custom checks, then build an HTML report | 1 Dec 2026*

Save this doc as `Evaluation/Evaluation_Metrics_Brief.md`, next to the two earlier briefs. The prompts in section 9 point to it.

## 1. Goal and deliverables

Score each agent output `Evaluation/output_sample/output_NN.json` against its input `Evaluation/Input_sample/case_NN_*.jsonld` and the KnowledgeBase, **one case at a time**, then generate `Evaluation/report/index.html` showing how every metric scored.

Deliverables:

1. An evaluation package `Evaluation/evals/` with deterministic checks and DeepEval metrics.
2. An entry point `Evaluation/run_evals.py` that evaluates the 32 cases one by one and saves one result file per case.
3. A report builder `Evaluation/build_report.py` that produces a self-contained `Evaluation/report/index.html`.

Out of scope: changing the agent, the inputs or the outputs; writing expected answers (the evaluation is reference-free); the Confident AI cloud.

## 2. Metric strategy

**Proposal:** yes, treat it as a partly-RAG, single-shot, structured-generation agent. Use custom deterministic checks, one DeepEval grounding metric, DeepEval G-Eval for subjective quality, and one DeepEval DAG metric for the status logic. The agent loads the whole KB rather than retrieving chunks, so the DeepEval *retrieval* metrics have nothing to judge. The *grounding* metrics do apply, because every component cites a KB line as evidence.

| Layer | Metrics | Tool | Why |
| --- | --- | --- | --- |
| Rules and structure | D1 to D13 | Plain Python | The agent already uses 15 rule-based guardrails. Code is free, repeatable and objective, and it also tests whether the agent's own guardrails are honest. |
| Grounding | F1 Faithfulness | DeepEval `FaithfulnessMetric` | Are the statements in each component's purpose and justification supported by the input requirements and the cited KB text? |
| Quality | J1 to J5 | DeepEval `GEval` | Qualities with no clean rule: coverage quality, NFR handling, scale fit, justification quality, selection quality. |
| Outcome logic | V1 Outcome gate | DeepEval `DAGMetric` | Branching decision on the final status: ACCEPTED, NEEDS\_INFO and so on. |
| Operations | in D13 | From `run_manifest.json` | Latency, attempts, retries. Informational, not scored. |

Not used, and why:

| Metric | Reason |
| --- | --- |
| ContextualPrecision, ContextualRecall, ContextualRelevancy | The whole KB is passed in, so there is no retrieval step to judge. |
| AnswerRelevancy | The output is structured JSON, not an answer to a question. J1 does this job better. |
| HallucinationMetric | Overlaps with Faithfulness. Keep one grounding metric as the primary. |
| Conversational metrics | One pass per case. The clarify-and-rerun loop is not used. |
| Reference-based precision and recall | There are no expected component lists. Add later for a reviewed subset if needed. |

Rule of thumb: an LLM judge is used only where code cannot decide.

## 3. Metric catalogue

Every metric returns a score from 0 to 1. IDs are D (deterministic), F (faithfulness), J (judge), V (verdict).

### 3.1 Deterministic checks (D1 to D13)

| ID | Metric | What is checked | Score | Gate |
| --- | --- | --- | --- | --- |
| D1 | Schema validity | All 18 top-level keys exist with the right types; `status` is one of the 5 allowed values; every `layer` is a valid KB layer | 1 or 0 | Hard |
| D2 | Evidence verification | Each evidence id is `file:line` (example `03:34` = KB file starting with `03_`, line 34). The cited line must contain the quote (compare after whitespace normalisation) | verified / total | Hard |
| D3 | KB membership | Every component id exists in the output `catalog` and in the KB | fraction | No |
| D4 | Requirement linkage | Every component has a non-empty `satisfies`; every id in it exists in the output `requirements`; every requirement with disposition `covered` is satisfied by at least one component | fraction | No |
| D5 | Coverage | `covered` / total requirements, and `unaddressed_requirements` is empty | ratio | No |
| D6 | Requirement fidelity | Every FR and NFR of the input appears in the output `requirements` (fuzzy text match). None dropped, none invented | matched / expected | No |
| D7 | Vendor neutrality | No cloud vendor or product names in `name`, `purpose`, `justification`, `constraints_assumptions`. **Do not scan `evidence.quote` or `catalog`**: they are verbatim KB text and legitimately contain product names | 1 or 0 | Hard |
| D8 | Unsupported numbers | Numbers in `purpose` and `justification` must appear in the input text or in the evidence quotes | 1 - invented / total | No |
| D9 | Dependency closure | Every `depends_on` target is a selected component; every `dependency_rules` entry whose subject is selected has its object selected | fraction | No |
| D10 | Redundancy | No duplicate names; no same-layer pair with near-identical purpose (text similarity) | 1 - flagged pairs / pairs | No |
| D11 | Status expectation | Inputs are complete, so ACCEPTED is expected | ACCEPTED 1, ACCEPTED\_WITH\_WARNINGS 0.75, NEEDS\_INFO 0.25, REJECTED or ERROR 0 | No |
| D12 | Guardrail agreement | Recompute D2, D3, D4, D5, D9 and D10 independently and compare with `guardrail_summary` (G3, G2, G5, G11, G8, G9) | agreement rate | No |
| D13 | Operational (info only) | `duration_seconds` and `attempts` from `run_manifest.json`, `summary.retries`, number of components and rejected components | not scored | No |

Each deterministic check returns `details` with the offending items (component ids, bad quotes, vendor terms found, dropped requirements) so the report can show exactly what failed.

### 3.2 Grounding (DeepEval)

| ID | Metric | Setup | Threshold |
| --- | --- | --- | --- |
| F1 | Faithfulness (`FaithfulnessMetric`) | Are the claims in each component's purpose and justification supported by the retrieval context? The context must contain **both** the input requirements block **and** the cited KB text. Justifications talk about the user's requirements as well as the KB, so a KB-only context would wrongly punish correct statements | 0.8 |

### 3.3 Quality (DeepEval G-Eval, one metric each)

| ID | Name | The judge answers | The rubric steps must test |
| --- | --- | --- | --- |
| J1 | Requirement Coverage Quality | Does each requirement get a component that genuinely addresses it, beyond a link in `satisfies`? | Each FR and NFR has a fitting component; no component is linked to requirements it does not serve; deferred or ambiguous dispositions are handled sensibly |
| J2 | NFR Alignment | Are the non-functional targets reflected in the BOM? | Availability, recovery (RPO and RTO), security, compliance, data residency, latency and scalability targets map to components with a sound rationale; stated numbers are respected, not invented |
| J3 | Scale Appropriateness | Does the BOM fit the organisation size? | Uses the scale tier and employee and user counts. T1 and T2 should not be over-engineered (no multi-region or DR extras unless required); T5 to T7 are expected to show HA, DR, scaling and observability. Penalise both over- and under-engineering |
| J4 | Justification Quality | Is each justification specific, logical and consistent with its evidence? | Names the actual requirement need; not generic; not a copy of the purpose; does not contradict the cited KB line |
| J5 | Component Selection Quality | Is the component set right? | No clearly needed component missing (identity and access, secrets, monitoring, backup when data or compliance needs them); no needless components; each rejected component has a valid reason |

Threshold for each J metric: 0.7.

### 3.4 Outcome logic (DeepEval DAG)

| ID | Metric | Decision tree (broad level) |
| --- | --- | --- |
| V1 | Outcome gate (`DAGMetric`) | Task node: summarise status, `needs_info` and `unaddressed_requirements` from the output. If status is ACCEPTED or ACCEPTED\_WITH\_WARNINGS: are all requirements covered with nothing unaddressed? Yes scores high, no scores medium. If status is NEEDS\_INFO, REJECTED or ERROR: the input was complete, so are the questions or reasons genuinely about something missing from the input? Yes scores low-medium, no scores 0 |

Threshold 0.7. Keep the tree small and the verdict scores explicit.

### 3.5 Scoring and grades

- Composite = 0.35 x mean(D1 to D12) + 0.20 x F1 + 0.35 x mean(J1 to J5) + 0.10 x V1.
- Grades: A at 0.85 or more, B at 0.70 or more, C at 0.50 or more, D below.
- Any failed hard gate (D1, D2, D7) gives the grade FAIL, whatever the composite is.
- With `--skip-llm` the composite uses D only and is marked partial.
- All weights, thresholds and grade cut-offs live in `evals/config.py`. They are proposals to tune after the first run.

## 4. Building the DeepEval test case

Build one `LLMTestCase` per case. Do not pass raw JSON to the judge: it is noisy (15 guardrail results per component) and expensive.

- **input:** readable text of the input file: provider, region and environments; scale tier, employee count and end-user count from `Evaluation/scenarios.json`; then every FR, NFR, constraint, dependency and assumption as `ID (priority): text`.
- **actual\_output:** readable text of the BOM: status; each component as `name (layer): purpose. Justification. Satisfies: R-ids`; a map of every output requirement id to its text (the output uses ids like R1, the input uses FR-1, so the judge needs the text); rejected components with reasons; `needs_info` questions if any.
- **retrieval\_context:** a list of strings: the input requirements block, then for each cited evidence the KB file, section and line text (with the table header row if the line is a table row). Cap the size.
- **metadata:** tier, industry, case id (used for reporting only).

## 5. Directory structure and files to create

```
BOM_LOGICAL_AGENT/
├── Evaluation/
│   ├── Input_sample/                 <- inputs (read)
│   ├── output_sample/                <- agent outputs (read)
│   ├── scenarios.json                <- tier, industry, employees (read)
│   ├── run_manifest.json             <- run status and duration (read)
│   ├── evals/                        <- NEW package
│   │   ├── __init__.py
│   │   ├── config.py                 <- paths, weights, thresholds, judge settings
│   │   ├── io_utils.py               <- load one case bundle (input, output, KB, scenario, manifest)
│   │   ├── kb_loader.py              <- read KB files, resolve file:line evidence
│   │   ├── deterministic_checks.py   <- D1 to D13
│   │   ├── vendor_terms.txt          <- vendor and product names for D7
│   │   ├── judge_model.py            <- the single judge LLM wrapper for DeepEval
│   │   ├── rubrics.py                <- evaluation steps for J1 to J5 (editable text)
│   │   ├── deepeval_metrics.py       <- F1, J1 to J5, V1 and the test case builder
│   │   └── scoring.py                <- composite, gates, grades
│   ├── run_evals.py                  <- NEW entry point
│   ├── build_report.py               <- NEW report builder
│   ├── results/                      <- NEW
│   │   ├── eval_01.json ... eval_32.json
│   │   ├── eval_results.json         <- all cases combined
│   │   └── .cache/                   <- judge cache
│   └── report/
│       └── index.html                <- NEW generated report
├── KnowledgeBase/                    <- read (evidence checks)
├── logical_bom_agent/                <- read only (learn conventions, never edit)
└── .env                              <- add EVAL_JUDGE_* variables
```

Naming: input `case_NN_<tier>_<industry>.jsonld`, output `output_NN.json`, result `eval_NN.json`. The number `NN` links all three.

## 6. Result format

Each `results/eval_NN.json` holds:

- Case info: `case_id`, `input_file`, `output_file`, `tier`, `industry`, `employee_count`, `agent_status`.
- Run info: `judge` (provider and model), `agent_model`, `evaluated_at`, `partial` (true if LLM metrics were skipped).
- `metrics`: a list with one object per metric: `id`, `name`, `type` (deterministic or deepeval), `score` (0 to 1, or null on error), `threshold`, `passed`, `gate` (true for hard gates), `reason` (judge reason or a one-line summary), `details` (offending items for deterministic checks), `error` (empty if none).
- Result: `composite`, `grade`, `hard_fail` (list of failed gate ids).

`results/eval_results.json` combines all cases plus the config used (weights, thresholds, judge) so the report is reproducible.

## 7. Coding rules for Claude

1. **One case at a time.** Loop sequentially, save `eval_NN.json` after each case, skip cases that already have a result. Flags: `--only 05 07`, `--force`, `--skip-llm` (deterministic only, free), `--run-subdir NAME` (matches the runner's `--out-subdir`, for comparing models later).
2. **One interface for all metrics.** Each metric is a function that takes a case bundle and returns a result object with the fields in section 6. Add a new metric by adding one function and one registry entry.
3. **Never crash a run.** Wrap each metric in try/except. On error store `score: null` and the error text. Errored metrics are excluded from the composite and shown in the report.
4. **Deterministic checks:** standard library only (`re`, `difflib`, `json`), no network. Read `logical_bom_agent/` (read only) to learn conventions such as how evidence lines are counted, but implement the checks independently. Do not import the agent's guardrail code: independence is the point of D12.
5. **DeepEval:** `pip install deepeval`. Check the API against the installed version (`pip show deepeval` and the official docs) before writing code. Set `DEEPEVAL_TELEMETRY_OPT_OUT=YES`. Call `metric.measure(test_case)` directly in our own loop and read `.score`, `.reason` and `.success`. Do not use pytest, the deepeval CLI or Confident AI.
6. **Judge model:** one fixed model for every metric, wrapped in a `DeepEvalBaseLLM` subclass in `judge_model.py`. Settings from new `.env` variables `EVAL_JUDGE_PROVIDER`, `EVAL_JUDGE_MODEL`, `EVAL_JUDGE_API_KEY`. Temperature 0 where supported. The judge must not be the model that generated the outputs (read it from `run_manifest.json`); warn if it is. Never print or commit keys.
7. **G-Eval rubrics** are explicit `evaluation_steps` lists in `rubrics.py`, not one-line criteria. This is more stable and lets humans edit the rubric without touching code. Use INPUT and ACTUAL\_OUTPUT as evaluation params, and add RETRIEVAL\_CONTEXT where KB text is needed.
8. **Cache** judge calls under `results/.cache/` with a key made from the metric id, test case text, rubric and judge model. Re-runs must not pay twice.
9. **Always capture the reason** from DeepEval so the report can show why a score was given.
10. **Retries:** up to 3 with back-off on rate limits and timeouts.
11. **Windows-safe:** use `pathlib` and open every file with `encoding='utf-8'`.
12. **No magic numbers** in code: thresholds, weights, similarity cut-offs and paths live in `config.py`.
13. Never modify the agent, the KnowledgeBase, the inputs or the outputs.

## 8. Report: `Evaluation/report/index.html`

`build_report.py` reads `results/eval_results.json` and writes one **self-contained** HTML file that works by double-click: embed the data inline as JSON in the page, no CDN, no network, vanilla JS and inline SVG only. Escape any closing script tag sequence inside the embedded JSON. Light and dark theme through CSS variables, responsive, clean typography.

Content:

1. **Header:** title, run date, agent model, judge model, number of cases, a note if the run is partial.
2. **KPI cards:** average composite, grade counts (A, B, C, D, FAIL), hard-gate failures, status distribution (ACCEPTED, ACCEPTED\_WITH\_WARNINGS, NEEDS\_INFO, REJECTED, ERROR).
3. **Metric overview:** one horizontal bar per metric with average score, pass rate and threshold marker, grouped by layer (Rules, Grounding, Quality, Outcome).
4. **Heatmap:** cases as rows, metrics as columns, colour from red to green with the number printed in each cell (never colour alone). Click a cell or row to open the case detail.
5. **Scale view:** average score per tier T1 to T7 for each layer, as a small chart.
6. **Case table:** sortable and filterable by tier, industry, status, grade, and a search box. Columns: case, tier, industry, status, composite, grade, failed metrics.
7. **Case detail drawer:** every metric with score, threshold, pass or fail, the judge reason, and the offending items for deterministic checks. Also the component list (name, layer, satisfies), the needs\_info questions, and the input and output file names.
8. **Methodology tab:** the metric catalogue from section 3 (what each metric measures, how it is scored, its threshold) and the grade rules.
9. **Robustness:** metrics with a null score show as N/A, not as zero. Optional: a run selector when several run subfolders exist.

## 9. Prompts for Claude (run in order, one at a time)

Paste each into Claude Code with the project open. Each ends with a test on one case so you can review before the next step.

### Prompt 1 of 3: foundation and deterministic checks

```
You are working in the project BOM_LOGICAL_AGENT. First read Evaluation/Evaluation_Metrics_Brief.md fully (sections 2 to 7).

TASK 1 OF 3: foundation and deterministic checks. No LLM calls and no DeepEval yet.

STEP 0: read-only investigation, before any code. Read Evaluation/output_sample/sample_logical_bom_output.json, one file from Evaluation/Input_sample/, Evaluation/scenarios.json, Evaluation/run_manifest.json, the KnowledgeBase/ files, and the guardrail and evidence-verification code in logical_bom_agent/. Report in 8 to 12 lines: how evidence ids like 03:34 map to a KB file and line (and whether line numbers start at 1), the list of valid layers, how the catalog and dependency_rules are produced, and anything in the brief that does not match the real data. Ask me if anything is unclear. Do not guess.

BUILD (after Step 0):
- Evaluation/evals/: __init__.py, config.py, io_utils.py, kb_loader.py, deterministic_checks.py (D1 to D13 exactly as in section 3.1), vendor_terms.txt, scoring.py (deterministic part: composite, gates, grade).
- Evaluation/run_evals.py with --only, --force, --skip-llm and --run-subdir. In this task only the deterministic layer runs.
- Per case save Evaluation/results/eval_<NN>.json (format in section 6) and keep Evaluation/results/eval_results.json (all cases).
Follow section 7. Test with: python Evaluation/run_evals.py --only 01 --skip-llm. Show me the printed result and eval_01.json, then wait. Do not run all 32 cases.
```

### Prompt 2 of 3: DeepEval metrics

```
You are working in the project BOM_LOGICAL_AGENT. Read Evaluation/Evaluation_Metrics_Brief.md again (sections 2 to 4 and 7). Task 1 is done and reviewed.

TASK 2 OF 3: the DeepEval layer.

STEP 0: pip install deepeval, then check the API of the installed version (pip show deepeval and the official docs) for LLMTestCase, FaithfulnessMetric, GEval, DAGMetric and DeepEvalBaseLLM. Tell me in 5 to 8 lines what you will use and anything in the brief that the installed version does not support. Ask me if unclear.

BUILD:
- Evaluation/evals/judge_model.py: one judge model class for DeepEval, configured from EVAL_JUDGE_PROVIDER, EVAL_JUDGE_MODEL and EVAL_JUDGE_API_KEY in .env (tell me what to add to .env; do not print keys). Warn if the judge equals the model that generated the outputs.
- Evaluation/evals/rubrics.py: evaluation_steps for J1 to J5 following section 3.3.
- Evaluation/evals/deepeval_metrics.py: the test case builder from section 4, plus F1, J1 to J5 and V1 from sections 3.2 to 3.4, each returning the common result object. Add judge caching under Evaluation/results/.cache/.
- Update scoring.py and run_evals.py so that, without --skip-llm, all layers run and the full composite, gates and grade are computed.
Follow section 7. Test with: python Evaluation/run_evals.py --only 01 --force. Show me every metric score and reason for case 01, then wait. Do not run all 32 cases.
```

### Prompt 3 of 3: HTML report

```
You are working in the project BOM_LOGICAL_AGENT. Read Evaluation/Evaluation_Metrics_Brief.md (sections 3, 6 and 8). Tasks 1 and 2 are done and Evaluation/results/eval_results.json exists.

TASK 3 OF 3: the report.
Write Evaluation/build_report.py, which reads Evaluation/results/eval_results.json and writes Evaluation/report/index.html exactly as specified in section 8: self-contained (data embedded inline, no CDN, no network), vanilla JS and inline SVG, light and dark theme, heatmap with numbers in the cells, filters, sortable table, case detail drawer with judge reasons and offending items, and a methodology tab. Handle null scores as N/A and partial runs gracefully.
Test it on the current results, tell me the command to rebuild the report, and wait.
```

## 10. How to run and check

1. Run Prompt 1. Review the Step 0 findings and the `eval_01.json` it shows. Check that D2 really verifies evidence against the KB lines.
2. Add the `EVAL_JUDGE_*` variables to `.env`, then run Prompt 2 and review the scores and reasons for case 01.
3. Run all cases: `python Evaluation/run_evals.py` (add `--skip-llm` first for a free deterministic pass). Re-run failures with `--only 12 19`.
4. Run Prompt 3, then `python Evaluation/build_report.py` and open `Evaluation/report/index.html`.
5. **Calibrate the judge:** read the BOM and judge reasons for about 5 cases per J metric. If the judge is too strict or too lenient, edit `rubrics.py` and re-run those cases with `--force`.

## 11. Open items to confirm

- **Evidence ids:** `file:line` is inferred from the sample (`03:34`). Prompt 1 verifies the line numbering against the agent code.
- **Vendor term list (D7):** needs a human review for completeness, including product names of AWS, Azure and GCP.
- **Fuzzy match cut-offs (D6, D10):** tune on the first 3 cases, then fix them in `config.py`.
- **Weights and thresholds:** proposals only. Adjust after seeing the first full report.
- **D11 assumption:** all 32 inputs are complete, so NEEDS\_INFO counts against the agent. If the agent legitimately asks about something truly absent, V1 captures that nuance.
- **Judge choice and cost:** pick one strong judge from a different model family than the agent's model. Each case makes about 7 judge metrics, each with several internal calls. Use the cache and `--skip-llm` while developing.
- **Model comparison later:** run the runner with `--out-subdir MODEL`, evaluate with `--run-subdir MODEL`, and add the run selector to the report.

## 12. Change log

- **V1 removed (2026-12-04).** V1 (Outcome gate, DeepEval DAGMetric) was removed. Every agent output has status NEEDS_INFO, so the decision tree always ended at its last question and could only return 0.0 or 0.4 (never 0.6 or 1.0). It was therefore a binary check, not a graded score: it did not show how far a case is from its target or where to improve, and it largely repeated D11, which already penalises NEEDS_INFO. The graded metrics (D1-D12, F1, J1-J5) carry the quality signal. The composite is now 0.35 x mean(D1 to D12) + 0.20 x F1 + 0.35 x mean(J1 to J5), with the weights renormalised over the groups present (effective D 0.389, F 0.222, J 0.389). D11 is kept unchanged. Sections 2, 3.4, 3.5 and 9 above describe the original design including V1.
