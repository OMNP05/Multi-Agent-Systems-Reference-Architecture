# Multi-Run Consistency Evaluation: Plan and Build Instructions for Claude

*Project: BOM_LOGICAL_AGENT | Scope: 5 cases x 5 runs, parallel judging, consistency metrics, report | extends `Evaluation/Evaluation Plan and Build Brief for Claude Logical BOM Agent.md` (the "base brief") | 2 Dec 2026*

**How to use:** tell Claude "Follow `Evaluation/Multi_Run_Consistency_Evaluation_Plan.md` from Stage 0". Claude does one stage at a time, shows the result, and waits for approval before the next stage. Everything not changed here stays as in the base brief (D1-D13, F1, J1-J5, V1, composite, grades, hard gates, never-crash rule, Windows-safe paths, no editing of the KnowledgeBase or inputs).

---

## 0. ABSOLUTE RULES (override everything below)

1. **The outputs are the agent's own JSON, nothing else.** Every `run_K.json` is exactly the dict returned by `logical_bom_agent.agent.generate_logical_bom(request)`, saved unmodified, in the same 18-key schema as `Evaluation/output_sample/sample_logical_bom_output.json` and `output_sample/.../output_01.json` (`schema_version`, `request_id`, `trace_id`, `status`, `versions`, `requirements`, `components` with `evidence` and `guardrail_results`, `rejected_components`, `needs_info`, `guardrail_summary`, `summary`, `catalog`, `dependency_rules`, ...). It is **not** a raw LLM reply and is never produced by calling a model directly, never hand-written, never post-edited or repaired by the runner.
2. The runner verifies this on every save: the top-level keys must equal the reference sample's keys. A mismatch is printed loudly and recorded in the manifest (`schema_ok: false`), and the file is still saved as the agent returned it (it then scores 0 on D1; it is not hidden).
3. The judge evaluates only these agent JSON files (plus the input and the KB). It never sees or calls the generator.
4. This plan and the base brief (`Evaluation/Evaluation Plan and Build Brief for Claude Logical BOM Agent.md`) are **one specification**: the metric catalogue D1-D13, F1, J1-J5, V1, composite, grades, hard gates, rubrics, caching and report from the base brief apply to every run here; this plan adds the multi-run generation, parallel judging, consistency family C and the aggregate. Where the two differ, this plan wins.

## 1. Why this study

The first evaluation produced one output per input, so it cannot say how consistent the agent is. This study runs the same input 5 times and measures variance, which adds the consistency metrics (family C) and a mean-of-runs score. It also fixes the earlier gap that model settings (temperature, reasoning effort) were never pinned or recorded.

## 2. Experiment definition

| Item | Value |
|---|---|
| Cases | `case_01_T1_hr`, `case_02_T1_legal`, `case_03_T1_saas`, `case_04_T1_retail`, `case_05_T1_education` (all tier T1) |
| Runs per case | 5, so **25 generations** and **25 judged outputs** |
| Agent LLM (generator) | `claude-sonnet-5-5`, run **exactly as the agent ships**: **temperature 0** (hard-coded in `logical_bom_agent/llm.py`), **no reasoning setting**. Nothing about how the agent generates output is changed |
| Judge LLM | `gpt-6.2-sol`, **temperature 0**, **reasoning on (effort high)** |
| KB used | `01`-`04` (04 = `04_L3_Logical_Component_Reference.md`, required, highest priority). Record the KB hash |
| Output folder | `Evaluation/output_sample/output_claude-sonnet_5-5_multirun/` |
| Results folder | `Evaluation/results/output_claude-sonnet_5-5_multirun/eval_gpt-6.2-sol/` |

**Note:** `.env` currently has `AGENT_GEN_MODEL=claude-opus-5-5`. For this study the generator must be `claude-sonnet-5-5`. Do not edit the shared `.env` default silently: the new runner takes `--model` and the settings flags below, and the values actually used are written into every manifest entry.

### 2.1 Agent settings stay as shipped; judge settings are verified

1. **The agent is NOT changed and NOT wrapped.** It keeps its own LLM path: `logical_bom_agent/llm.py` with `temperature=0`, no reasoning setting, `max_tokens=16000` for Anthropic. The runner calls `generate_logical_bom(request)` with the same kind of `llm` block the existing `run_agent_on_inputs.py` builds (provider, model, api_key, endpoint) and only swaps the model to `claude-sonnet-5-5`. Do **not** edit `llm.py`, the prompt, the KB loader or the guardrails, and do **not** add a generator wrapper client.
2. **What this means for the study.** At temperature 0 the 5 runs of one input may come out nearly identical. That is a valid result: it tells us how consistent the agent is **as shipped**. The report must say so and must not present a low variance as proof that the agent is robust under changed settings (see section 14).
3. **Record the settings the agent actually used** in the manifest: `temperature: 0 (agent default)`, `reasoning: none (agent default)`, `max_tokens`. One caveat to verify in Stage 0: `llm.py` silently retries without a temperature if the provider rejects it. The runner cannot see that retry, so Stage 0 checks once, with a read-only direct call, whether `claude-sonnet-5-5` accepts temperature 0 through the gateway. If it does not, tell the user (the agent would then be running at the provider default) before generating anything.
4. **Judge:** same rule. Temperature 0 and reasoning on (high). If the gateway rejects temperature for the reasoning model, record `temperature_effective: provider default` and tell the user. Do not hide it.
5. **Judge-stability check (Stage 3):** re-judge 2 chosen outputs 3 times each with the cache bypassed, so judge noise can be told apart from agent variance.

## 3. Folder layout

```
Evaluation/
├── Multi_Run_Consistency_Evaluation_Plan.md      <- this file
├── run_agent_multi.py                            <- NEW: stage 1 entry point (generation)
├── run_evals_multi.py                            <- NEW: stage 2 entry point (parallel judging + aggregation)
├── probe_models.py                               <- NEW: stage 0 settings probe
├── build_report.py                               <- UPDATED (stage 4): reads aggregate results
├── evals/
│   ├── consistency.py                            <- NEW: C1-C9, standard library only
│   ├── aggregate.py                              <- NEW: per-case aggregate, mean +/- std, pass@5
│   ├── judge_model.py                            <- UPDATED: settings, thread-safe stats, cache key
│   ├── io_utils.py                               <- UPDATED: load a case run from a run folder
│   └── config.py                                 <- UPDATED: new constants (section 9)
├── output_sample/output_claude-sonnet_5-5_multirun/
│   ├── case_01/run_1.json ... run_5.json
│   ├── ... case_05/
│   └── run_manifest.json                         <- one entry per run (section 4)
└── results/output_claude-sonnet_5-5_multirun/eval_gpt-6.2-sol/
    ├── case_01/eval_run_1.json ... eval_run_5.json
    ├── case_01/eval_case.json                    <- aggregate of the 5 runs + C metrics
    ├── ... case_05/
    ├── judge_stability.json
    └── eval_results.json                         <- all 5 cases (what index.html embeds)
```

The existing 32-output study and its `eval_NN.json` files stay untouched.

## 4. Manifest entry (one per run)

`case_id`, `run`, `input_file`, `output_file`, `agent_status`, `trace_id`, `provider`, `model`, `temperature` (0, agent default), `reasoning` (none, agent default), `max_tokens`, `kb_version` (the agent's `versions.kb` hash), `prompt_version`, `attempts`, `duration_seconds`, `input_tokens`, `output_tokens`, `started_at`, `error`.

## 5. Stage 0: preflight (read-only plus 2 probe calls)

Create `Evaluation/probe_models.py`.

```
python Evaluation/probe_models.py
```

It loads `.env` and makes two tiny calls:
- **Generator (read-only check of the agent as shipped):** call `claude-sonnet-5-5` through the agent's own model builder (`logical_bom_agent.llm._chat_model(cfg)`, which uses temperature 0) and report whether the gateway accepts it. Do not change anything in the agent.
- **Judge:** call `gpt-6.2-sol` with temperature 0 and reasoning effort high, and report accepted or rejected, the exact error text if rejected, and the effective settings. Also print how reasoning is passed (parameter name) so the judge wrapper uses the right one.

Never print keys.

**Gate:** if the generator rejects temperature 0 (the agent would silently run at the provider default) or the judge rejects a requested setting, stop and ask the user. Do not continue.
Also confirm `pip show deepeval`, and that 4 parallel calls to the gateway work (rate limits).

## 6. Stage 1: generation (the 25 outputs)

**Script:** `Evaluation/run_agent_multi.py` (new). It reuses `build_request`, `load_manifest`, `save_manifest`, `TRANSIENT` and `MAX_ATTEMPTS` from `run_agent_on_inputs.py` by import. It does not modify that file.

```
python Evaluation/run_agent_multi.py --model claude-sonnet-5-5 --runs 5 --only 01 02 03 04 05 --workers 4
```

Flags: `--only`, `--runs` (default 5), `--workers` (default 4), `--force`, `--model`, `--out-subdir` (default `output_<model>_multirun`). There are deliberately **no** temperature or reasoning flags: the agent's own settings apply.

Behaviour:
1. Build the job list `(case, run)` for the 5 cases x 5 runs. Skip jobs whose `case_NN/run_K.json` exists unless `--force`.
2. Run jobs with `concurrent.futures.ThreadPoolExecutor(max_workers=workers)`. Each job calls `generate_logical_bom(request)` exactly as `run_agent_on_inputs.py` does (the `llm` block inside the request, no custom client). Keep the existing retry-up-to-3 rule for transient errors.
3. **The manifest and files are written under a lock** (`threading.Lock`), because the current script is sequential and unsafe for threads. Write each output file as soon as its job finishes.
4. **Do not re-roll results to look better.** A run that ends `ERROR` or `NEEDS_INFO` after retries is saved as it is and counted later in C9. Only transient infrastructure failures (`LLM_UNAVAILABLE`, `LLM_BAD_OUTPUT`, `INTERNAL`) are retried, and the attempts are recorded.
5. Print one line per finished job and a summary: status counts, failures, total time.

Each run must have a fresh trace; runs must not share state. Check that the agent's `traces/` writes are not a problem with parallel runs (separate trace ids).

## 7. Stage 2: parallel judging (after all 25 outputs exist)

**Script:** `Evaluation/run_evals_multi.py` (new). It reuses `evaluate_case`, `run_metric` and the metric registries from `run_evals.py` and `evals/`. It does not modify `run_evals.py`.

```
python Evaluation/run_evals_multi.py --run-subdir output_claude-sonnet_5-5_multirun --workers 4
python Evaluation/run_evals_multi.py --run-subdir output_claude-sonnet_5-5_multirun --skip-llm     # free deterministic pass
```

Flags: `--run-subdir`, `--only`, `--runs`, `--workers` (default 4), `--force`, `--skip-llm`, `--judge-stability`.

Required changes so judging can run in parallel safely:
1. **`io_utils.load_case`** gets an optional `run` argument and reads `<run-subdir>/case_NN/run_K.json`. The existing single-file path keeps working for the old study.
2. **`judge_model.py`:**
   - `_STATS` updates go under a lock.
   - Cache writes are atomic (write to a temp file, then `os.replace`). Concurrent writers must not corrupt a cache file.
   - The cache key includes the metric id, test case text, rubric, judge model, judge temperature and reasoning effort. Different runs of the same case have different text, so they get different keys.
   - Send `reasoning_effort` in the request using the parameter name Stage 0 found. Send `temperature=0` only if accepted. Never silently pop either setting. Record the effective ones in `judge_description()`.
   - Add a `no_cache` option for the judge-stability check.
3. **Concurrency:** use a `ThreadPoolExecutor` over the 25 run-evaluations (workers 4). Inside one run the 7 DeepEval metrics stay sequential, to limit rate-limit pressure. DeepEval's own async mode stays off.
4. Each run-evaluation writes `case_NN/eval_run_K.json` as soon as it finishes (format of base brief section 6, plus `run`, `generator_settings` and `judge_settings`). Existing results are skipped unless `--force`.
5. After all runs finish, run the aggregation (section 8) and write `eval_case.json` for every case and the combined `eval_results.json`.

## 8. Consistency metrics and aggregation

Implement in `evals/consistency.py` and `evals/aggregate.py`, standard library only (`itertools`, `statistics`, `difflib`, `json`), no network.

| ID | Metric | Definition | Score |
|---|---|---|---|
| C1 | Status agreement | Share of runs with the most common status | 0-1 |
| C2 | Component-set stability | Mean pairwise Jaccard of selected component ids. Also list core (5/5), common (4/5) and flickering (1-2/5) components | 0-1 |
| C3 | Rejected-set stability | Mean pairwise Jaccard of rejected component ids | 0-1 |
| C4 | Count stability | Mean, std and coefficient of variation (CV) of the component count | 1 - CV, clamped to 0-1 |
| C5 | Requirement extraction stability | Agreement on requirement count, on the set of ambiguous requirements and on `needs_info` keys | 0-1 |
| C6 | Evidence stability | For components selected in all runs, share of runs citing the same KB line. Also report the share of citations that point to file `04` | 0-1 |
| C7 | Text stability | Mean pairwise `difflib` similarity of the justification of the same component across runs | 0-1 |
| C8 | Score stability | For each D, F, J and V metric and the composite: mean, std, min, max. **pass@5** = all 5 runs pass the threshold | info + pass@5 |
| C9 | Reliability | Count of runs that ended ERROR, needed retries, or failed a hard gate (out of 5) | info |

**Consistency score** = weighted mean of C1-C7 (weights in `config.py`: C2 0.30, C1 0.15, C3 0.10, C4 0.10, C5 0.15, C6 0.10, C7 0.10). It is shown **next to** the grade and is not blended into it.

**Per-case aggregate (`eval_case.json`):** per-run results (summary), mean and std of every metric, mean composite, std, min-max, `grade` from the **mean** composite using the base brief's grade cut-offs, `hard_fail_runs` (for example "2/5 runs failed D2"), C1-C9, consistency score, pass@5 per metric. A hard-gate failure in any run is always shown, never averaged away. Errored metrics are excluded from means and counted. With `--skip-llm` the aggregate is marked partial.

**Final output for `index.html`:** `eval_results.json` = `{config (incl. generator and judge settings, KB hash), generated_at, cases: [eval_case x 5]}` plus an overall block (mean composite across the 5 cases, mean consistency, grade counts, hard-fail run count).

## 9. Config additions (`evals/config.py`, no magic numbers in code)

`RUNS_PER_CASE = 5`, `WORKERS = 4`, `GEN_SETTINGS = {model: 'claude-sonnet-5-5', temperature: 0, reasoning: None}` (documentation only: the agent applies its own settings, config never overrides them), `JUDGE_SETTINGS = {model: 'gpt-6.2-sol', temperature: 0, reasoning_effort: 'high'}`, `CONSISTENCY_WEIGHTS`, `CORE_THRESHOLD = 5`, `FLICKER_MAX = 2`, `JUDGE_STABILITY = {'outputs': 2, 'repeats': 3}`, `MULTI_RUN_CASES = ['01','02','03','04','05']`.

## 10. Stage 3: judge-stability check

```
python Evaluation/run_evals_multi.py --run-subdir output_claude-sonnet_5-5_multirun --judge-stability
```

Re-judge 2 outputs (case_01 run_1 and case_05 run_1) 3 times each, cache bypassed. Write `judge_stability.json` with the std of each metric across the 3 repeats. Report it as "judge noise", so it can be subtracted from the agent's run-to-run variance when interpreting C8.

## 11. Stage 4: report

Update `Evaluation/build_report.py` (still one self-contained `Evaluation/report/index.html`: data embedded inline, no CDN, vanilla JS, inline SVG, light and dark themes, null scores as N/A). Keep the base brief's sections 8.1-8.9 and add:

1. Header shows generator settings (model, temperature, reasoning effort), judge settings, KB hash and the number of runs.
2. **Consistency tab:** per case, C1-C9 and the consistency score. A strip plot of the 5 composite scores per case. A component stability table (core, common, flickering, with the run count for each).
3. **Case drawer:** tabs Run 1-5 plus an Aggregate tab. Each run shows its metrics, reasons and offending items.
4. **KPI cards:** mean composite across the 5 cases, mean consistency, hard-fail runs, pass@5 count, judge-noise note.
5. Metric overview shows mean +/- std. The heatmap is cases x metrics using the mean, with the std in the tooltip and printed in the cell.

Command to rebuild: `python Evaluation/build_report.py --results Evaluation/results/output_claude-sonnet_5-5_multirun/eval_gpt-6.2-sol/eval_results.json`

## 12. Order of work (stop for approval after each stage)

| Stage | Claude does | Shows the user |
|---|---|---|
| 0 | `probe_models.py`, deepeval check, rate-limit check | Whether the generator accepts temperature 0, and the judge's accepted settings. **Stops if any setting is rejected** |
| 1 | `run_agent_multi.py`. First test: `--only 01 --runs 2` | The 2 outputs and manifest entries (effective settings, hashes). Then, after approval, the full 25 |
| 2 | `io_utils`, `judge_model` changes, `run_evals_multi.py`. First test: `--only 01 --runs 2` | The 2 eval files, with every metric score and reason. Then the full 25 in parallel |
| 3 | `consistency.py`, `aggregate.py`, judge-stability run | `eval_case.json` for one case, C1-C9, `judge_stability.json` |
| 4 | `build_report.py` | The rebuilt `index.html` and the rebuild command |

## 13. Rules for Claude

1. Never modify `logical_bom_agent/`, `KnowledgeBase/`, `Evaluation/Input_sample/`, or the existing 32-output results. New code goes in the files listed above.
2. Never print or commit API keys. Never write keys into manifests or results.
3. Never change how the agent generates output: no wrapper client, no temperature or reasoning override, no edits to `llm.py`. For the **judge**, never silently drop a setting: record requested and effective values.
4. Do not re-roll or hide bad runs. Count them (C9).
5. All parallel writes (manifest, cache, result files) must be thread-safe: a lock for the manifest, atomic writes for files.
6. Keep deterministic code standard-library only. Open every file with `encoding='utf-8'`, use `pathlib`.
7. Wrap every metric in try/except: errors become `score: null` with the error text. A crashed run never stops the others.
8. After each stage, show the result and wait. Do not start the next stage without an explicit go-ahead.
9. Tell the user if anything in this plan does not match the real code or data. Ask, do not guess.

## 14. Known limits (state them in the report's methodology tab)

- All 5 cases are tier T1, so scale appropriateness (J3) cannot be compared across tiers.
- n = 5 runs per case gives a rough standard deviation, so treat variance figures as indicative.
- The agent runs as shipped (temperature 0, no reasoning), so run-to-run variance may be small. That measures residual non-determinism of the shipped system, not its sensitivity to changed settings. A higher-temperature or reasoning arm is out of scope here and would need a deliberate, separate decision about changing the agent's LLM settings.
- Cost: 25 generations plus 25 judged outputs of about 7 metrics each. Use the cache and `--skip-llm` while developing.
