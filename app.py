"""Serves index (3).html and the Logical BOM agent API.  Run from this folder:  uvicorn app:app --port 8000
   POST /v1/logical-bom  ·  GET /v1/trace/{id}  ·  GET /healthz   (unchanged, from logical_bom_agent.service)"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from logical_bom_agent.service import router

FRONTEND = Path(__file__).resolve().parent / "index (3).html"
app = FastAPI(title="Logical BOM Agent")
app.include_router(router)


@app.get("/")
def index():
    return FileResponse(FRONTEND)


@app.get("/api/config")
def page_config():
    """Settings the page's Inputs tab reads on load (provider list, default region/environments, field limits)."""
    return {"cloud_providers": ["aws", "azure"], "default_region": {"aws": "ap-south-1", "azure": "centralindia"},
            "default_environments": ["DEV", "SIT", "UAT", "PROD"],
            "limits": {"max_envs": 8, "use_case_min": 10, "nfr_extra_max_items": 10, "nfr_extra_key_max": 60, "nfr_extra_value_max": 200}}
