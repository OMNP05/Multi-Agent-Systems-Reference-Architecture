"""FastAPI app: serves the single page and the BOM API. Run: uvicorn app:app --port 8000"""
from pathlib import Path

from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

import tracing
from graph import run_agent
from schemas import BomRequest

FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"
app = FastAPI(title="GCP Enterprise BOM Agent")


@app.get("/")
def index():
    return FileResponse(FRONTEND)


@app.post("/api/bom")
def bom(req: BomRequest):
    # Every run is traced (prompts, LLM answers, timings, tokens) and shown in the "7. Trace" tab.
    # The trace never contains the API key; the endpoint is reduced to its host.
    rec = tracing.TraceRecorder(
        {"provider": req.provider, "model": req.model, "region": req.region,
         "endpoint_host": (urlsplit(req.endpoint).netloc or req.endpoint) if req.endpoint else None},
        secrets=[req.api_key])
    hdr = {"X-Trace-Id": rec.id}  # lets the UI fetch the trace of a failed run too
    try:
        out = run_agent(req, rec)
    except ValueError as e:
        rec.finish("error", str(e))
        raise HTTPException(422, str(e), headers=hdr)
    except Exception as e:
        # Never echo request details (the API key) back; type + message only.
        msg = rec.scrub(f"{type(e).__name__}: {str(e)[:400]}")
        rec.finish("error", msg)
        raise HTTPException(502, msg, headers=hdr)
    out["trace"] = rec.finish("ok")
    return out


@app.get("/api/trace/{trace_id}")
def trace(trace_id: str):
    t = tracing.get(trace_id)
    if not t:
        raise HTTPException(404, "Trace not found (traces are kept in memory for the last 20 runs only)")
    return t
