"""HTTP interface (same contract as generate_logical_bom). Mount `router` in an existing FastAPI app, or run standalone:
    uvicorn logical_bom_agent.service:app --port 8100     (from the folder that contains logical_bom_agent/)
  POST /v1/logical-bom  ·  GET /v1/trace/{id}  ·  GET /healthz
HTTP 200 for every completed run (the outcome is in `status`); 400 INVALID_INPUT; 502 LLM_*; 500 otherwise."""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, FastAPI, HTTPException, Response

from .agent import MODULE_VERSION, generate_logical_bom, prompt_version
from .kb import load_kb
from .tracing import get_trace

router = APIRouter()


@router.post("/v1/logical-bom")
def logical_bom(body: Dict[str, Any], response: Response):
    out = generate_logical_bom(body)
    if out["status"] == "ERROR":
        code = out["errors"][0]["code"]
        response.status_code = {"INVALID_INPUT": 400, "LLM_UNAVAILABLE": 502, "LLM_BAD_OUTPUT": 502}.get(code, 500)
    if out.get("trace_id"):
        response.headers["X-Trace-Id"] = out["trace_id"]
    return out


@router.get("/v1/trace/{trace_id}")
def trace(trace_id: str):
    t = get_trace(trace_id)
    if not t:
        raise HTTPException(404, "Trace not found")
    return t


@router.get("/healthz")
def healthz():
    try:
        return {"ok": True, "module": MODULE_VERSION, "kb": load_kb().version, "prompt": prompt_version()}
    except Exception as e:
        return {"ok": False, "module": MODULE_VERSION, "error": str(e)[:300]}


app = FastAPI(title="Logical BOM Agent")
app.include_router(router)
