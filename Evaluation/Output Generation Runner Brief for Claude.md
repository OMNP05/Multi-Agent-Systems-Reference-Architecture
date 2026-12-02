# Output Generation Runner: Brief for Claude

*Project: BOM\_LOGICAL\_AGENT | Scope: run the agent on the 32 golden inputs and store the outputs | 30 Nov 2026*

## 1. Goal and scope

The 32 golden input files already exist in `Evaluation/Input_sample/`. This brief asks Claude to write **one script** that feeds each input file, one at a time, to the existing Logical BOM agent and stores what the agent returns in `Evaluation/output_sample/`, with a clear 1-to-1 name mapping (`case_01...` becomes `output_01.json`).

- **The agent does the work.** The script only calls the agent and saves its result. It never produces a BOM itself.
- **In scope:** the runner script, the output files and a small run manifest.
- **Out of scope:** changing the agent, the KnowledgeBase or the inputs; scoring and evals; answering the agent's clarifying questions.
- **Format reference:** `Evaluation/output_sample/sample_logical_bom_output.json`. Every output must have the same schema as this file.

## 2. Folder structure

```
BOM_LOGICAL_AGENT/
├── Evaluation/
│   ├── Input_sample/
│   │   ├── samaple_0.jsonld                 <- original reference input (never touched)
│   │   ├── case_01_T1_hr.jsonld             <- INPUT (read)
│   │   ├── case_02_T1_legal.jsonld
│   │   └── ... up to case_32_...jsonld
│   ├── output_sample/
│   │   ├── sample_logical_bom_output.json   <- format reference (never touched)
│   │   ├── output_01.json                   <- OUTPUT (written by the script)
│   │   ├── output_02.json
│   │   └── ... up to output_32.json
│   ├── run_agent_on_inputs.py               <- NEW: the script
│   └── run_manifest.json                    <- NEW: input-to-output mapping and run status
├── logical_bom_agent/                       <- the agent (read only, do not modify)
├── KnowledgeBase/                           <- used by the agent (do not modify)
├── app.py                                   <- web app and API of the agent (do not modify)
├── .env                                     <- provider, model and API key settings (already created)
└── .gitignore
```

| Path | Role | Access for the script |
| --- | --- | --- |
| `Evaluation/Input_sample/case_*.jsonld` | Inputs | Read |
| `Evaluation/output_sample/output_NN.json` | Outputs | Write |
| `Evaluation/output_sample/sample_logical_bom_output.json` | Format reference | Read only |
| `Evaluation/run_manifest.json` | Mapping and status log | Write |
| `app.py`, `logical_bom_agent/`, `KnowledgeBase/` | The agent | Call it, never edit it |

## 3. Naming and mapping

The output number is the `NN` from the input file name. One input gives exactly one output.

| Input file | Output file |
| --- | --- |
| `case_01_T1_hr.jsonld` | `output_01.json` |
| `case_08_T2_logistics.jsonld` | `output_08.json` |
| `case_17_T4_public_sector.jsonld` | `output_17.json` |
| `case_32_..._.jsonld` | `output_32.json` |

The reference output is a plain JSON file with no `@context`, so outputs use the extension `.json`. If you prefer `.jsonld`, change the extension in the prompt in section 5.

## 4. Output format (from the reference file)

Each output is the agent's final result with these 18 top-level keys, in the same schema as `sample_logical_bom_output.json`:

`schema_version`, `request_id`, `trace_id`, `status`, `versions`, `requirements`, `components`, `rejected_components`, `unaddressed_requirements`, `needs_info`, `assumptions`, `human_review`, `warnings`, `errors`, `guardrail_summary`, `summary`, `catalog`, `dependency_rules`.

`status` is one of `ACCEPTED`, `ACCEPTED_WITH_WARNINGS`, `NEEDS_INFO`, `REJECTED` or `ERROR`. The script saves the output whatever the status is. The script does not edit, repair or filter the agent's JSON.

## 5. Prompt for Claude: create the runner script

Paste this into Claude (Claude Code in VS Code, with the project open).

```
You are working inside the project BOM_LOGICAL_AGENT. Write ONE Python script, Evaluation/run_agent_on_inputs.py, that feeds each of my 32 golden input files to my existing Logical BOM agent and saves what the agent returns. The agent does the work. The script only calls it and stores the result.

STEP 0: UNDERSTAND THE AGENT (do this first, before writing any code)
Read app.py and the logical_bom_agent/ package (read only). Find how one run is triggered programmatically: either a Python function that takes the requirements and returns the final result, or the HTTP endpoint behind the Generate button. Tell me in 5 to 10 lines: the entry point you will call, what input it expects and how an Agent1Output .jsonld file maps onto it, which provider, model and API key settings it needs and where they come from (.env), and what it returns. Prefer calling a Python entry point directly over HTTP if a clean one exists. If anything is unclear, ask me before coding. Do not guess endpoints, parameters or field names.

INPUT
- Folder: Evaluation/Input_sample/
- Files: case_<NN>_<tier>_<industry>.jsonld, for example case_01_T1_hr.jsonld (32 files).
- Process only files matching case_*.jsonld, sorted by NN. Never touch samaple_0.jsonld or any other file.

OUTPUT
- Folder: Evaluation/output_sample/ (create it if missing). Never overwrite or delete sample_logical_bom_output.json, which is the format reference.
- One output per input, named output_<NN>.json, where NN is the number from the input file name. Example: case_01_T1_hr.jsonld -> output_01.json, case_17_T4_public_sector.jsonld -> output_17.json.
- Content: exactly what the agent returns as its final result, in the same schema as Evaluation/output_sample/sample_logical_bom_output.json (top-level keys: schema_version, request_id, trace_id, status, versions, requirements, components, rejected_components, unaddressed_requirements, needs_info, assumptions, human_review, warnings, errors, guardrail_summary, summary, catalog, dependency_rules). Do not edit, filter, reformat, repair or add fields. Save as UTF-8 JSON with indent 2.
- Save the output whatever the agent status is (ACCEPTED, ACCEPTED_WITH_WARNINGS, NEEDS_INFO, REJECTED, ERROR). Do not answer clarifying questions, do not rerun to improve a result, do not add or remove components by hand. One run per case gives one output.

BEHAVIOUR
1. Process the cases one at a time, in order. Each case is an independent run and shares no state with another case.
2. Skip a case if its output file already exists, unless --force is given.
3. CLI: no arguments = all cases; --only 05 07 = only those numbers; --force = overwrite existing outputs; --out-subdir NAME = optional, writes into output_sample/NAME/ (for comparing models later).
4. Provider, model and API key are read from the existing .env / config in the same way the agent already reads them (python-dotenv is already installed). Never hard-code or print keys. Print the provider and model at the start.
5. If a run raises an error (network, rate limit, timeout), retry up to 3 times with a short back-off, then record the failure and continue with the next case. Never write an empty or made-up output file for a failed case.
6. After each case, update Evaluation/run_manifest.json (create it if missing and merge with existing entries). One entry per case with: case_id, input_file, output_file, agent_status, trace_id, provider, model, started_at (ISO time), duration_seconds, attempts, error (empty if none). Write it after every case so a crash loses nothing.
7. After saving each output, compare its top-level keys with the reference sample. If they differ, still save the file and print a warning.
8. Print one progress line per case, for example: [03/32] case_03_T1_saas.jsonld -> output_03.json  status=ACCEPTED  41s. At the end print a summary: count per status and the list of failed cases.

DO NOT
- Modify app.py, logical_bom_agent/, KnowledgeBase/ or any input file.
- Call an LLM yourself to produce BOMs. Only the agent produces outputs.
- Add dependencies other than those the project already uses (plus the standard library).
- Run all 32 cases yourself when you finish. Test with one case (--only 01), show me the result and wait.

When done, tell me the exact commands to run.
```

## 6. How to run and check

1. Open the project in VS Code, open Claude Code and paste the prompt from section 5.
2. Read Claude's Step 0 summary (the entry point it found and how the input maps). Correct it if it is wrong, and answer its questions before it writes code.
3. Test one case from the project root: `python Evaluation/run_agent_on_inputs.py --only 01`. Open `Evaluation/output_sample/output_01.json` and check that it has the 18 keys from section 4, and that `run_manifest.json` has one entry for case 01.
4. Run everything: `python Evaluation/run_agent_on_inputs.py`.
5. Verify the result: 32 files `output_01.json` to `output_32.json`, 32 manifest entries, and an empty failed list in the final summary.
6. Re-run only failures with `python Evaluation/run_agent_on_inputs.py --only 12 19`. Use `--force` to regenerate a case that already has an output.

The script is safe to re-run: existing outputs are skipped.

## 7. Open items to confirm

- **Agent entry point:** the brief does not assume how the agent is called. Claude finds it in Step 0. Check that the input mapping it describes matches how the web page feeds requirements to the agent.
- **Single pass:** each case gets one run. The clarify-and-rerun loop (up to 3 iterations) is not used. Inputs are complete, so `NEEDS_INFO` results are recorded as they are and can be reviewed later.
- **Model comparison:** outputs go directly into `output_sample/` by default. When you compare several models, use `--out-subdir` (for example `--out-subdir claude-sonnet-5-5`) so `output_01.json` does not collide between models.
- **Secrets:** confirm that `.env` is listed in `.gitignore` before committing.
