# Golden Input Dataset Generation: Brief for Claude

*Project: BOM\_LOGICAL\_AGENT | Scope: input files only | 30 Nov 2026*

## 1. Goal and scope

Generate **32 input files** for the Logical BOM agent. Each file is an `Agent1Output` JSON-LD file in the same format as the reference file `Evaluation/Input_sample/samaple_0.jsonld`, but **complete and clean**: nothing missing, nothing vague, nothing contradictory.

- **In scope:** input files only.
- **Out of scope:** the BOM agent's output, the KnowledgeBase, expected components, scoring and guardrails. Do not read, use or think about them.
- **Scale:** organisations from 50 employees up to 500,000 employees.
- **Differences from the reference file:** no `content.flow`; no `missing_info`, `clarification_questions` or `contradictions`; no `unspecified` priorities; NFRs always present and quantified; at least 8 functional requirements.

## 2. Rules for Claude

1. Generate **exactly one file per call**. Never produce two or more cases in one response and never refer to other cases. This keeps each generation focused and avoids hallucination.
2. Read only two things: the reference file and the one scenario row you are given.
3. Never open or use `KnowledgeBase/`, `logical_bom_agent/`, `Evaluation/output_sample/`, `sample_logical_bom_output.json`, `app.py`, `FR.txt` or `requirements.txt`.
4. Write generated files only into `Evaluation/Input_sample/`, using the naming convention in section 4.
5. Output the JSON file content only: no markdown fences, no commentary.
6. Do not add keys that are not in the reference file. Do not remove keys other than the ones listed in section 1.

## 3. Folder structure

```
BOM_LOGICAL_AGENT/
├── Evaluation/
│   ├── Input_sample/
│   │   ├── samaple_0.jsonld                 <- reference file (read only, never overwritten)
│   │   ├── case_01_T1_hr.jsonld             <- generated
│   │   ├── case_02_T2_retail.jsonld         <- generated
│   │   └── ... up to case_32_...jsonld
│   ├── output_sample/                       <- not used in this task
│   ├── prompts/
│   │   ├── prompt1_scenarios.txt            <- Prompt 1 (section 7)
│   │   └── prompt2_single_case.txt          <- Prompt 2 (section 8)
│   ├── scenarios.json                       <- result of Prompt 1 (32 rows)
│   └── generate_inputs.py                   <- script (section 9)
├── KnowledgeBase/                           <- NOT used here
├── logical_bom_agent/                       <- NOT used here
├── app.py, FR.txt, requirements.txt, README.md, sample_logical_bom_output.json   <- NOT used here
```

| Path | Purpose | Access |
| --- | --- | --- |
| `Evaluation/Input_sample/samaple_0.jsonld` | Format reference for every generation | Read only |
| `Evaluation/scenarios.json` | The plan: one row per case | Read by script |
| `Evaluation/prompts/` | The two prompts | Read by script |
| `Evaluation/Input_sample/case_*.jsonld` | Generated dataset | Write |

## 4. File naming convention

`case_<NN>_<tier>_<industry>.jsonld`

- `NN`: two-digit number, 01 to 32
- `tier`: T1 to T7 (see section 7)
- `industry`: lowercase, underscores, no spaces
- Examples: `case_01_T1_hr.jsonld`, `case_17_T5_insurance.jsonld`, `case_30_T7_telecom.jsonld`
- Extension is `.jsonld`, same as the reference file.

## 5. Variables used in the prompts

| Variable | Filled with | Filled by |
| --- | --- | --- |
| `{{SAMPLE_JSON}}` | Full text of `Evaluation/Input_sample/samaple_0.jsonld` | Script (Prompt 2); you attach the file in chat (Prompt 1) |
| `{{SCENARIO_JSON}}` | One row of `Evaluation/scenarios.json` | Script |

Values taken from the reference file (visible in the VS Code screenshot):

| Field | Value to keep |
| --- | --- |
| `@context` | `@vocab`: `https://example.invalid/agentic-bom#` |
| `@type` | `Agent1Output` |
| `schema_version` | `1.0` |
| `agent` | name `requirements-and-flow`, version `1.0.0`, model `claude-sonnet-5-5` |
| `version` / `status` / `depends_on` | `1` / `draft` / `[]` |
| `validation` | status `valid`, issues `[]`, llm\_calls as in the reference |
| Environment names | `Dev`, `SIT`, `UAT`, `Prod` |
| Region style | `us-east-1` (AWS style) |
| ID formats | `FR-n`, `C-n`, `D-n`, `A-n` (and `NFR-n`) |

## 6. Workflow

1. **Step 1 (once, in chat):** run Prompt 1 with the reference file attached. It returns the plan, 32 scenario rows. Save it as `Evaluation/scenarios.json`.
2. **Step 2 (script):** `generate_inputs.py` loops over the rows. For each row it makes **one** Claude call using Prompt 2, validates the result, fills the generated fields and saves **one** file. Then it moves to the next row in a fresh call.

## 7. Prompt 1: scenario plan (run once)

Save as `Evaluation/prompts/prompt1_scenarios.txt`.

```
You are a senior cloud solution architect planning a test dataset. Design 32 scenarios for a dataset of INPUT files. Do not write the input files yet, only the plan.

Each input file describes the requirements of one organisation that wants to build one IT solution: functional requirements, non-functional requirements, constraints, dependencies and assumptions. Every scenario must be fully specified and realistic, with no gaps, no ambiguity and no contradictions.

Reference file (structure only; do not copy its content):
{{SAMPLE_JSON}}

SCALE TIERS (employees of the organisation). 4 scenarios per tier = 28, plus 4 extra placed wherever they add the most variety:
T1 = 50, T2 = 250, T3 = 1,000, T4 = 5,000, T5 = 25,000, T6 = 100,000, T7 = 500,000
Some scenarios serve external customers, so end_user_count can be larger than employee_count (for example a 50-person company with 200,000 app users).

DIVERSITY RULES
- At least 12 industries (for example HR, banking, insurance, healthcare, retail, telecom, manufacturing, public sector, media, logistics, education, energy, legal, SaaS).
- At least 10 solution types (for example multi-agent LLM assistant, RAG chatbot, event-driven platform, batch ETL, real-time streaming, 3-tier web app, API platform, ML training and serving, IoT ingestion, data lake and analytics, mobile backend, document processing, internal portal).
- No two scenarios share the same industry and solution type.
- cloud_provider is aws, azure or gcp, at least 8 scenarios each. region must be a real region of that provider.
- environments: 1 to 5 names from Dev, SIT, UAT, Prod, DR, Perf, Staging. Higher tiers have more environments.
- functional_requirement_target is between 8 and 25 and rises with the tier.
- nfr_themes: 6 to 10 per scenario, chosen from availability, latency, throughput, scalability, data volume, retention, backup and recovery, security, compliance, data residency, observability, cost, maintainability. Every theme appears in at least 5 scenarios.
- compliance: none, GDPR, HIPAA, PCI-DSS, SOX or similar. At least 8 scenarios have a compliance regime.
- named_products_in_text: in at least 6 scenarios, 1 to 3 existing business tools the organisation already uses and integrates with (for example an HR system, a CRM, an email service). Never cloud services or infrastructure products.

OUTPUT: a JSON array only, 32 objects, no commentary. Each object has these keys:
case_id (case_01 to case_32), title, scale_tier (T1 to T7), employee_count, end_user_count, industry, solution_type, cloud_provider, region, environments (array), functional_requirement_target (number), nfr_themes (array), compliance (array), named_products_in_text (array), use_case_seed (2 to 3 sentences on what the organisation wants to build and why).
```

## 8. Prompt 2: one input file per call (used by the script)

Save as `Evaluation/prompts/prompt2_single_case.txt`. Keep the two variables exactly as written.

```
You are generating ONE test input file. Generate exactly this one file and nothing else.

GOAL
Create a complete, clean, internally consistent Agent1Output JSON-LD file for the scenario below. It simulates the output of an upstream requirements agent. Nothing is missing, vague or conflicting. Describe only WHAT the organisation needs, never which technology components to build it with.

REFERENCE FILE (copy its structure, key names, nesting, ID formats and writing style; do NOT copy its content):
{{SAMPLE_JSON}}

SCENARIO (implement this one only):
{{SCENARIO_JSON}}

STRUCTURE
- Keep: @context, @type, @id, schema_version, agent, request_id, version, status, created_at, inputs_digest, depends_on, cloud_provider, region, environments, validation, content.requirements.
- content.requirements keeps only: summary, functional, non_functional, constraints, dependencies, assumptions.
- These keys must NOT exist anywhere: flow, missing_info, clarification_questions, contradictions.
- Set @id, request_id, created_at and inputs_digest to 'PLACEHOLDER' (a script fills them).
- cloud_provider, region and environments: copy from the scenario exactly.
- agent, schema_version, version, status, depends_on, validation: same as the reference file.

CONTENT
1. First imagine a business brief of 150-300 words for the organisation, built from use_case_seed. Do not output it. Derive every requirement from it, and make each source.quote a short phrase that could appear in that brief (source kind 'use_case', or 'nfr' for NFRs).
2. functional: as many as functional_requirement_target (+/- 2), never fewer than 8. Each one concrete and testable. IDs FR-1, FR-2, ...
3. non_functional: at least 6, each explicit and quantified for the scale tier, covering the scenario's nfr_themes (for example availability %, p95 latency, peak requests per second, concurrent users, data volume and growth, retention period, RPO and RTO, scaling behaviour, security controls, compliance regime, data residency, observability, cost ceiling). Same item shape as functional items. IDs NFR-1, NFR-2, ...
4. constraints: cloud provider, region and each environment as C-n items (source kind 'assumption', ref 'A-1', empty quote, as in the reference), plus any compliance or data residency rule.
5. dependencies: concrete (what connects to what, and how: API, file, event, database). Use the scenario's named_products_in_text as existing business tools the organisation already uses. Never name cloud services or infrastructure products anywhere.
6. assumptions: A-1 as in the reference, plus others only if they state a clear fact.
7. priority: only 'must', 'should' or 'could'. Never 'unspecified'.
8. summary: 1-2 sentences covering the use case, scale, provider, region and environments.

COMPLETENESS AND CONSISTENCY
- No TBD, unknown, not specified, to be decided or hedging wording anywhere.
- Numbers must agree with each other: concurrent users <= total users; RPO and RTO fit the availability target; data volume fits retention and growth; cost posture fits the scale.
- Every ID referenced anywhere must exist, and all IDs are unique.

SCALE GUIDE (ranges; scale to end_user_count when it differs from employee_count)
T1 (50): 10-20 concurrent, under 5 req/s, under 50 GB, 99.5% availability, RPO 24h, RTO 8h, one region, 1-2 environments
T2 (250): about 50 concurrent, about 10 req/s, about 200 GB, 99.5-99.9%, RPO 12h, RTO 4h
T3 (1,000): about 200 concurrent, about 50 req/s, about 1 TB, 99.9%, RPO 4h, RTO 2h, multi-zone
T4 (5,000): about 1k concurrent, about 200 req/s, about 5 TB, 99.9%, RPO 1h, RTO 1h
T5 (25,000): about 5k concurrent, about 1k req/s, about 25 TB, 99.95%, RPO 15 min, RTO 30 min, DR region
T6 (100,000): about 20k concurrent, about 5k req/s, about 100 TB, 99.95-99.99%, RPO 5 min, RTO 15 min, two regions
T7 (500,000): 80-100k concurrent, about 25k req/s, about 1 PB, 99.99%, near-zero RPO, RTO 5 min or less, multi-region

OUTPUT
Return ONE JSON object, the complete file, with no markdown fences and no commentary.
Before answering, check: valid JSON; forbidden keys absent; all IDs resolve; no 'unspecified' priorities; no hedging words; numbers consistent; cloud_provider, region and environments match the scenario.
```

## 9. Script: `Evaluation/generate_inputs.py`

One Claude call produces one file. A failed validation triggers a retry of the same case only, up to 3 attempts. The script fills `@id`, `request_id`, `created_at` and `inputs_digest`.

```python
import hashlib, json, re, sys, uuid
from datetime import datetime, timezone
from pathlib import Path

import anthropic

NL = chr(10)
ROOT = Path(__file__).resolve().parent  # BOM_LOGICAL_AGENT/Evaluation
SAMPLE_PATH = ROOT / 'Input_sample' / 'samaple_0.jsonld'
OUTPUT_DIR = ROOT / 'Input_sample'
SCENARIOS_PATH = ROOT / 'scenarios.json'
PROMPT_PATH = ROOT / 'prompts' / 'prompt2_single_case.txt'
MODEL = 'claude-sonnet-5-5'
MAX_ATTEMPTS = 3
MIN_FR, MIN_NFR = 8, 6

TOP_KEYS = ['@context', '@type', '@id', 'schema_version', 'agent', 'request_id',
            'version', 'status', 'created_at', 'inputs_digest', 'depends_on',
            'cloud_provider', 'region', 'environments', 'validation', 'content']
REQ_KEYS = ['summary', 'functional', 'non_functional', 'constraints',
            'dependencies', 'assumptions']
FORBIDDEN = ['missing_info', 'clarification_questions', 'contradictions']
HEDGES = re.compile(r'(TBD|TBC|to be decided|to be determined|not specified|unspecified|unknown)', re.I)
ID_PATTERN = re.compile(r'(FR|NFR|C|D|A)-[0-9]+')


def slug(text):
    return re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')


def out_name(sc):
    return sc['case_id'] + '_' + sc['scale_tier'] + '_' + slug(sc['industry']) + '.jsonld'


def call_claude(client, prompt):
    msg = client.messages.create(
        model=MODEL, max_tokens=16000,
        messages=[{'role': 'user', 'content': prompt}],
    )
    return ''.join(b.text for b in msg.content if b.type == 'text')


def extract_json(text):
    start, end = text.find('{'), text.rfind('}')
    if start == -1 or end == -1:
        raise ValueError('no JSON object in response')
    return json.loads(text[start:end + 1])


def validate(doc, sc):
    errs = [('missing top-level key ' + k) for k in TOP_KEYS if k not in doc]
    content = doc.get('content', {})
    req = content.get('requirements')
    if req is None:
        return errs + ['missing content.requirements']
    if 'flow' in content:
        errs.append('content.flow must not exist')
    errs += [(k + ' must not exist') for k in FORBIDDEN if k in req]
    errs += [('missing requirements.' + k) for k in REQ_KEYS if k not in req]
    if errs:
        return errs
    for k in ('cloud_provider', 'region', 'environments'):
        if doc.get(k) != sc[k]:
            errs.append(k + ' must equal the scenario value')
    if len(req['functional']) < MIN_FR:
        errs.append('need at least ' + str(MIN_FR) + ' functional requirements')
    if len(req['non_functional']) < MIN_NFR:
        errs.append('need at least ' + str(MIN_NFR) + ' non-functional requirements')
    assumption_ids = [a.get('id') for a in req['assumptions']]
    ids = list(assumption_ids)
    for group in ('functional', 'non_functional', 'constraints', 'dependencies'):
        for item in req[group]:
            ids.append(item.get('id', ''))
            if item.get('priority') not in ('must', 'should', 'could'):
                errs.append(str(item.get('id')) + ': priority must be must, should or could')
            src = item.get('source', {})
            if src.get('kind') == 'assumption':
                if src.get('ref') not in assumption_ids:
                    errs.append(str(item.get('id')) + ': assumption ref does not exist')
            elif not src.get('quote'):
                errs.append(str(item.get('id')) + ': source quote is empty')
    if len(ids) != len(set(ids)):
        errs.append('duplicate IDs')
    errs += [('bad id format ' + str(i)) for i in ids if not ID_PATTERN.fullmatch(str(i))]
    if HEDGES.search(json.dumps(req)):
        errs.append('contains unspecified, TBD or hedging wording')
    return errs


def finalize(doc):
    rid = uuid.uuid4().hex
    doc['@id'] = 'urn:run:' + rid + ':requirements-and-flow'
    doc['request_id'] = rid
    doc['created_at'] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    canon = json.dumps(doc['content'], sort_keys=True, separators=(',', ':'))
    doc['inputs_digest'] = 'sha256:' + hashlib.sha256(canon.encode('utf-8')).hexdigest()
    return doc


def main():
    sample = SAMPLE_PATH.read_text(encoding='utf-8')
    template = PROMPT_PATH.read_text(encoding='utf-8')
    scenarios = json.loads(SCENARIOS_PATH.read_text(encoding='utf-8'))
    only = set(sys.argv[1:])  # optional: python generate_inputs.py case_05
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    failed = []
    for sc in scenarios:
        cid = sc['case_id']
        if only and cid not in only:
            continue
        if list(OUTPUT_DIR.glob(cid + '_*.jsonld')):
            print(cid, 'already exists, skipped')
            continue
        base = (template.replace('{{SAMPLE_JSON}}', sample)
                        .replace('{{SCENARIO_JSON}}', json.dumps(sc, indent=2)))
        errors, doc = [], None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            prompt = base
            if errors:
                prompt += (NL + NL + 'Your previous attempt failed these checks. '
                           'Output the full corrected file only:' + NL + '- '
                           + (NL + '- ').join(errors))
            try:
                doc = extract_json(call_claude(client, prompt))
                errors = validate(doc, sc)
            except Exception as exc:
                errors = ['could not produce valid JSON: ' + str(exc)]
            if not errors:
                break
            print(cid, 'attempt', attempt, 'failed:', errors)
        if errors:
            failed.append(cid)
            continue
        path = OUTPUT_DIR / out_name(sc)
        path.write_text(json.dumps(finalize(doc), indent=2, ensure_ascii=False), encoding='utf-8')
        print(cid, 'saved', path.name)
    print('failed:', failed or 'none')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
```

## 10. How to run and check

1. Save the two prompts into `Evaluation/prompts/` with the file names in section 3. Keep `{{SAMPLE_JSON}}` and `{{SCENARIO_JSON}}` exactly as written.
2. Run Prompt 1 once in a Claude chat with `samaple_0.jsonld` attached. Save the returned JSON array as `Evaluation/scenarios.json`. Read it and fix any weak rows before generating.
3. Install and configure: `pip install anthropic`, then set the `ANTHROPIC_API_KEY` environment variable.
4. From the project root run `python Evaluation/generate_inputs.py` for all cases, or `python Evaluation/generate_inputs.py case_05` to run one case.
5. Check the result: 32 files in `Evaluation/Input_sample/`, names follow section 4, the script ends with `failed: none`, and 4 to 5 files across different tiers look realistic when opened.

The script is safe to re-run: existing cases are skipped. To regenerate one case, delete its file and run the script again.

## 11. Open items to confirm

- **NFR item shape:** the reference file has no NFR items. This brief assumes the same shape as functional items, with source kind `nfr`. Confirm with Sneha.
- **`inputs_digest`:** the script uses a SHA-256 of the `content` block. Change it if the real pipeline defines the digest differently.
- **`validation.llm_calls`:** copied from the reference file as is.
- **File name:** the reference file is spelled `samaple_0.jsonld` in the project. The script uses that exact name. If you rename it, update `SAMPLE_PATH` in the script.
