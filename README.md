# BOM Logical Agent

Turns a use case plus non-functional requirements into a **provider-neutral Logical BOM**: the logical components the solution needs, each tied to the requirement it serves and to a verbatim line of the knowledge base. Fifteen deterministic guardrails (G1-G15) decide whether the LLM's proposal is accepted. The output is the input of the next agent.

## What is in this repo

| Path | Purpose |
|---|---|
| `index (3).html` | The web page. Tabs: **1 Inputs**, **2 Agentic Flow**, **3 Logical BOM** (this agent). |
| `app.py` | Small FastAPI server: serves the page, `/api/config`, and mounts the agent's routes. |
| `logical_bom_agent/` | The agent: pipeline (`agent.py`), guardrails (`guardrails.py`), knowledge-base parser (`kb.py`), LLM adapter (`llm.py`), schemas, tracing, HTTP router (`service.py`) and tests. See its own README. |
| `KnowledgeBase/` | The static knowledge base the agent may use: architecture overview, L3 component overview, GCP BOM (+ screenshots). |
| `docs/Logical_BOM_Agent_Blueprint.md` | Architecture / design blueprint of the agent. |
| `Design_Plan_GCP_BOM_Agent.md`, `FR.txt` | Design plan and the sample requirements. |
| `sample_logical_bom_output.json` | A real example of what the agent returns (the input of the next agent). |
| `requirements.txt` | Python dependencies. |

## Run

```
pip install -r requirements.txt
uvicorn app:app --port 8000
```
Open http://localhost:8000, fill **Inputs**, open **Logical BOM**, choose the LLM provider / endpoint / model / API key, and click **Generate Logical BOM**. The key is sent with each request and never stored.

Tests: `python -m pytest logical_bom_agent/tests -q`

## How a run works

```
requirements (+ clarifications) -> validate -> load KB -> LLM (one JSON call) -> guardrails G1-G15 -> retry on blocking failure -> assemble -> trace
```

Status: `ACCEPTED`, `ACCEPTED_WITH_WARNINGS`, `NEEDS_INFO`, `REJECTED` or `ERROR`.

### Guardrails

| ID | Guardrail | Severity |
|---|---|---|
| G1 | Structured output | blocking |
| G2 | KB membership (no invented components) | blocking |
| G3 | Evidence verification (verbatim KB line) | blocking |
| G4 | Evidence presence | blocking |
| G5 | Requirement linkage | blocking |
| G6 | Requirement id validity | blocking |
| G7 | Layer validity | warning |
| G8 | Dependency closure (requires / recommends) | blocking / warning |
| G9 | Redundancy | blocking |
| G10 | Unsupported specification (no invented numbers, no vendor names) | blocking |
| G11 | Coverage | blocking |
| G12 | Selection consistency | blocking |
| G13 | Ambiguity gate | warning |
| G14 | Justification quality | blocking / warning |
| G15 | Requirement grounding (source quote is in the input) | blocking |

## Iterations (clarification loop)

When the agent is unsure it lists questions under **Information needed from you**.
1. Click **Clarify** on a question and type the answer.
2. Click **Apply answers and run iteration N**. The answers are sent as `clarifications` and treated as part of the requirements.
3. Up to **3 iterations** in total. After that the questions are locked.
4. Components you **added** or **removed** keep their colours and Add/Remove buttons across iterations; only a fresh Generate resets them.
5. **Save final version** downloads `logical_bom_FINAL_<trace>.json` (`finalized: true`, plus `iteration` and `user_changes`). That file goes to the next agent.

## API

`POST /v1/logical-bom`
```json
{ "requirements": { "functional": "...", "non_functional": "..." },
  "clarifications": [ { "question": "...", "answer": "..." } ],
  "llm": { "provider": "anthropic", "endpoint": null, "model": "...", "api_key": "..." } }
```
`GET /v1/trace/{id}` returns the full trace (prompts, answers, guardrail results). `GET /healthz` reports versions.
Environment alternatives: `LBOM_LLM_PROVIDER/_MODEL/_API_KEY/_ENDPOINT`, `LBOM_KB_DIR`, `LBOM_TRACE_DIR`.
