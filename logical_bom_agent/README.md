# Logical BOM agent

Same job as the Pipeline tab (which logical components the solution needs, and why), plus verification:
every component carries the requirement it serves and the verbatim line of the knowledge base that supports it,
and a set of guardrails decides whether the proposal is accepted.

```
requirements -> validate input -> load KB -> LLM (one call, JSON) -> guardrails G1-G15 -> retry on blocking failure -> assemble -> trace
```

| File | Role |
|---|---|
| `agent.py` | the pipeline, the prompt, `generate_logical_bom()` |
| `kb.py` | parses the 3 markdown files in `../KnowledgeBase` (components, layers) and finds evidence lines |
| `guardrails.py` | G1-G15, deterministic |
| `tracing.py` | spans + decision log, JSONL per run, key scrubbing |
| `llm.py` | provider adapter (same providers as the app) |
| `schemas.py` | request / response contract |
| `service.py` | HTTP: `POST /v1/logical-bom`, `GET /v1/trace/{id}`, `GET /healthz` |
| `tests/` | guardrail mutation tests + pipeline tests (scripted LLM, no network) |

Use: `generate_logical_bom({"requirements": {"functional": "...", "non_functional": "..."}, "llm": {...}})`.
Config (env): `LBOM_KB_DIR`, `LBOM_TRACE_DIR`, `LBOM_LLM_PROVIDER/_MODEL/_API_KEY/_ENDPOINT`.
Tests: `python -m pytest logical_bom_agent/tests -q` (from the repo root).
Phase 2 (evaluation) will live in `evaluation/` and call `generate_logical_bom()`; nothing here imports it.
