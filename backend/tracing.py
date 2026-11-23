"""Built-in traceability: records every pipeline step and every LLM call of one run.

A LangChain callback handler (TraceRecorder) is attached to the LangGraph run. It stores, per step: timing,
status, the step's output, and for each LLM call the exact prompt messages, the raw answer, the model and the
token usage. Runs are kept in memory (last MAX_RUNS) and returned to the UI's "7. Trace" tab.

Safety: step INPUTS are never recorded (the graph state holds the request); step OUTPUTS go through an
allow-list; the user's LLM key is not in the graph state at all, and is also scrubbed from every string.

Optional LangSmith: set LANGSMITH_TRACING=true and LANGSMITH_API_KEY (backend/.env) and LangChain sends the
same run to LangSmith as well, with no code change. Off by default.
"""
import hashlib
import os
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from langchain_core.callbacks import BaseCallbackHandler

MAX_RUNS = 20          # runs kept in memory
MAX_TEXT = 60_000      # characters kept per recorded text (prompt / answer)
NODES = ("load_kb", "build_prompt", "call_llm", "validate_json", "fetch_prices", "calculate")

_STORE: "OrderedDict[str, dict]" = OrderedDict()
_LOCK = threading.Lock()


def prompt_version() -> str:
    """Short hash of prompts.py, so each run can be tied to the prompt text that produced it."""
    try:
        return hashlib.sha256((Path(__file__).resolve().parent / "prompts.py").read_bytes()).hexdigest()[:12]
    except OSError:
        return "unknown"


def langsmith_enabled() -> bool:
    on = (os.environ.get("LANGSMITH_TRACING") or os.environ.get("LANGCHAIN_TRACING_V2") or "").strip().lower()
    return on in ("1", "true", "yes") and bool((os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY") or "").strip())


def save(trace: dict) -> None:
    with _LOCK:
        _STORE[trace["id"]] = trace
        while len(_STORE) > MAX_RUNS:
            _STORE.popitem(last=False)


def get(trace_id: str) -> Optional[dict]:
    with _LOCK:
        return _STORE.get(trace_id)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p if isinstance(p, str) else str(p.get("text", "")) for p in content)
    return str(content)


class TraceRecorder(BaseCallbackHandler):
    raise_error = False  # a tracing problem must never break a BOM run

    def __init__(self, meta: Dict[str, Any], secrets: List[str] = ()):
        self.id = uuid.uuid4().hex[:12]
        self.meta = meta
        self._secrets = [s for s in secrets if s and len(s) >= 6]
        self._t0 = time.perf_counter()
        self._started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._lock = threading.Lock()
        self._steps: Dict[str, dict] = {}   # recorded runs (steps + LLM calls), by run id
        self._order: List[str] = []
        self._parent: Dict[str, Optional[str]] = {}  # every run's parent, so an LLM call can find its step
        self._seen: Dict[str, int] = {}     # how many times each step name ran (retries)

    # ---- helpers ---------------------------------------------------------
    def scrub(self, s: Any) -> Any:
        if not isinstance(s, str):
            return s
        for k in self._secrets:
            s = s.replace(k, "***")
        if len(s) > MAX_TEXT:
            s = s[:MAX_TEXT] + f"\n... [truncated, {len(s):,} characters in total]"
        return s

    def _now_ms(self) -> int:
        return int((time.perf_counter() - self._t0) * 1000)

    def _owner(self, parent: Optional[uuid.UUID]) -> Optional[str]:
        """Nearest recorded ancestor of a run."""
        p = str(parent) if parent else None
        while p and p not in self._steps:
            p = self._parent.get(p)
        return p

    def _summarise(self, out: Any) -> Dict[str, Any]:
        """Allow-list of what a node returned; never the request or anything that could hold a credential."""
        if not isinstance(out, dict):
            return {}
        res: Dict[str, Any] = {}
        for k, v in out.items():
            if k in ("system", "user", "raw", "error", "stop"):
                res[k] = self.scrub(v)
            elif k == "kb":
                res["kb_chars"] = len(v or "")
            elif k in ("attempts", "failed"):
                res[k] = v
            elif k == "bom":
                res["components"] = len(v.components) if v is not None else 0
            elif k == "rows":
                res["rows"] = len(v or [])
            elif k == "totals" and isinstance(v, dict):
                res["monthly_total_usd"] = v.get("ALL")
                res["one_time_usd"] = v.get("ONE_TIME")
        return res

    def _start(self, run_id, parent, name: str, kind: str, data: Dict[str, Any]) -> None:
        with self._lock:
            rid = str(run_id)
            self._seen[name] = self._seen.get(name, 0) + 1
            self._steps[rid] = {"id": rid, "kind": kind, "name": name, "iteration": self._seen[name], "status": "running",
                                "start_ms": self._now_ms(), "duration_ms": None, "data": data, "children": [],
                                "_parent": self._owner(parent)}
            self._order.append(rid)

    def _end(self, run_id, status: str, data: Dict[str, Any]) -> None:
        with self._lock:
            s = self._steps.get(str(run_id))
            if s:
                s["status"], s["duration_ms"] = status, self._now_ms() - s["start_ms"]
                s["data"].update(data)

    # ---- pipeline steps (LangGraph nodes) ---------------------------------
    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, tags=None, metadata=None, **kw):
        self._parent[str(run_id)] = str(parent_run_id) if parent_run_id else None
        name = kw.get("name") or (serialized or {}).get("name") or ""
        if name in NODES and (metadata or {}).get("langgraph_node") == name:
            self._start(run_id, parent_run_id, name, "step", {})

    def on_chain_end(self, outputs, *, run_id, **kw):
        if str(run_id) in self._steps:
            self._end(run_id, "ok", self._summarise(outputs))

    def on_chain_error(self, error, *, run_id, **kw):
        if str(run_id) in self._steps:
            self._end(run_id, "error", {"error": self.scrub(f"{type(error).__name__}: {error}"[:600])})

    # ---- LLM calls --------------------------------------------------------
    def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, tags=None, metadata=None, **kw):
        self._parent[str(run_id)] = str(parent_run_id) if parent_run_id else None
        md = metadata or {}
        inv = kw.get("invocation_params") or {}
        msgs = [{"role": getattr(m, "type", "message"), "content": self.scrub(_text(m.content))}
                for batch in messages for m in batch]
        self._start(run_id, parent_run_id, "llm_call", "llm", {
            "provider": md.get("ls_provider"), "model": md.get("ls_model_name") or inv.get("model") or inv.get("model_name"),
            "temperature": md.get("ls_temperature", inv.get("temperature")), "messages": msgs})

    def on_llm_start(self, serialized, prompts, *, run_id, parent_run_id=None, metadata=None, **kw):  # non-chat models
        if str(run_id) not in self._steps:
            self._parent[str(run_id)] = str(parent_run_id) if parent_run_id else None
            self._start(run_id, parent_run_id, "llm_call", "llm", {
                "model": (metadata or {}).get("ls_model_name"),
                "messages": [{"role": "prompt", "content": self.scrub(p)} for p in prompts]})

    def on_llm_end(self, response, *, run_id, **kw):
        if str(run_id) not in self._steps:
            return
        gen = response.generations[0][0] if response.generations and response.generations[0] else None
        msg = getattr(gen, "message", None)
        usage = (getattr(msg, "usage_metadata", None) or {}) if msg is not None else {}
        meta = (getattr(msg, "response_metadata", None) or {}) if msg is not None else {}
        self._end(run_id, "ok", {
            "response": self.scrub(_text(msg.content) if msg is not None else (gen.text if gen else "")),
            "stop_reason": meta.get("stop_reason") or meta.get("finish_reason"),
            "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
            "total_tokens": usage.get("total_tokens")})

    def on_llm_error(self, error, *, run_id, **kw):
        if str(run_id) in self._steps:
            self._end(run_id, "error", {"error": self.scrub(f"{type(error).__name__}: {error}"[:600])})

    # ---- result -----------------------------------------------------------
    def finish(self, status: str, error: Optional[str] = None) -> dict:
        """Build the final trace: steps in order, each LLM call nested under the step that made it."""
        with self._lock:
            steps = [self._steps[r] for r in self._order]
            roots: List[dict] = []
            for s in steps:
                parent = self._steps.get(s.pop("_parent") or "")
                (parent["children"] if parent else roots).append(s)
            llm = [s for s in steps if s["kind"] == "llm"]
            tok = lambda k: sum(s["data"].get(k) or 0 for s in llm)
            trace = {
                "id": self.id, "started_at": self._started, "duration_ms": self._now_ms(), "status": status,
                "error": self.scrub(error) if error else None,
                "meta": {**self.meta, "prompt_version": prompt_version(), "langsmith": langsmith_enabled()},
                "summary": {"steps": len([s for s in steps if s["kind"] == "step"]), "llm_calls": len(llm),
                            "attempts": self._seen.get("call_llm", 0),
                            "input_tokens": tok("input_tokens"), "output_tokens": tok("output_tokens")},
                "steps": roots,
            }
        save(trace)
        return trace
