"""Tracing: one trace per run = spans (one per step) + a structured decision log (what was decided and why; not private reasoning).

Stored as one JSONL file per run in LBOM_TRACE_DIR (default ./traces next to this package) plus an in-memory ring of the last runs.
The LLM key is scrubbed from every recorded string and never recorded as a field.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

MAX_TEXT, RING = 60_000, 50
_LOCK, _STORE = threading.Lock(), OrderedDict()
_ID = re.compile(r"^[A-Za-z0-9_-]{6,80}$")


def trace_dir() -> Path:
    return Path(os.environ.get("LBOM_TRACE_DIR") or Path(__file__).resolve().parent / "traces")


class Trace:
    def __init__(self, meta: Dict[str, Any], secrets: Iterable[str] = ()):
        now = datetime.now(timezone.utc)
        self.id, self.started, self._t0 = f"lb-{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}", now.isoformat(), time.perf_counter()
        self._secrets = [s for s in secrets if s and len(s) >= 4]
        self.meta, self.versions, self.spans, self.decisions = self.scrub(meta), {}, [], []
        try:
            d = trace_dir()
            d.mkdir(parents=True, exist_ok=True)
            self._file: Optional[Path] = d / f"{self.id}.jsonl"
        except OSError:
            self._file = None  # tracing must never break a run
        self._w({"type": "start", "id": self.id, "started": self.started, "meta": self.meta})

    def scrub(self, o: Any) -> Any:
        if isinstance(o, str):
            for s in self._secrets:
                o = o.replace(s, "***")
            return o if len(o) <= MAX_TEXT else o[:MAX_TEXT] + f"... [truncated, {len(o)} characters]"
        if isinstance(o, dict):
            return {k: self.scrub(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [self.scrub(v) for v in o]
        return o

    def _w(self, rec: dict) -> None:
        if self._file:
            try:
                with self._file.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            except OSError:
                pass

    @contextmanager
    def span(self, name: str, attempt: int = 1, **data):
        t = time.perf_counter()
        s = {"span_id": f"s{len(self.spans) + 1}", "name": name, "attempt": attempt, "start_ms": round((t - self._t0) * 1000),
             "status": "ok", "duration_ms": 0, "data": dict(data), "error": None}
        try:
            yield s
        except Exception as e:
            s["status"], s["error"] = "error", self.scrub(f"{type(e).__name__}: {str(e)[:500]}")
            raise
        finally:
            s["duration_ms"], s["data"] = round((time.perf_counter() - t) * 1000), self.scrub(s["data"])
            self.spans.append(s)
            self._w({"type": "span", **s})

    def decision(self, **d) -> None:
        d = self.scrub(d)
        self.decisions.append(d)
        self._w({"type": "decision", **d})

    def finish(self, status: str, summary: Optional[dict] = None, error: Optional[str] = None) -> dict:
        out = {"id": self.id, "started": self.started, "duration_ms": round((time.perf_counter() - self._t0) * 1000), "status": status,
               "error": self.scrub(error) if error else None, "meta": self.meta, "versions": self.versions,
               "summary": self.scrub(summary or {}), "spans": self.spans, "decisions": self.decisions}
        self._w({"type": "end", **{k: v for k, v in out.items() if k not in ("spans", "decisions")}})
        with _LOCK:
            _STORE[self.id] = out
            while len(_STORE) > RING:
                _STORE.popitem(last=False)
        return out


def get_trace(trace_id: str) -> Optional[dict]:
    """Memory first, then the JSONL file (so traces survive a restart)."""
    with _LOCK:
        if trace_id in _STORE:
            return _STORE[trace_id]
    f = trace_dir() / f"{trace_id}.jsonl"
    if not _ID.match(trace_id or "") or not f.exists():
        return None
    try:
        recs = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return None
    start, end = next((r for r in recs if r["type"] == "start"), {}), next((r for r in recs if r["type"] == "end"), {})
    strip = lambda r: {k: v for k, v in r.items() if k != "type"}
    return {**strip(end), "id": trace_id, "meta": start.get("meta", {}), "status": end.get("status", "incomplete"),
            "spans": [strip(r) for r in recs if r["type"] == "span"], "decisions": [strip(r) for r in recs if r["type"] == "decision"]}
