"""Shared test helpers: a scripted LLM (no network) that answers like a well-behaved model would."""
import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root, so `import logical_bom_agent` works

from logical_bom_agent.llm import LlmReply  # noqa: E402
from logical_bom_agent.kb import load_kb  # noqa: E402

FR = ("Customer support agent that answers order-status questions over web chat, reads orders from the ERP "
      "and answers policy questions from PDF documents.")
NFR = "Data must stay in India. PII must be masked. Availability 99.9%."

REQS = [
    {"text": "Answer order-status questions over web chat", "type": "FR", "category": "channel", "source_quote": "answers order-status questions over web chat"},
    {"text": "Read orders from the ERP", "type": "FR", "category": "integration", "source_quote": "reads orders from the ERP"},
    {"text": "Answer policy questions from PDF documents", "type": "FR", "category": "knowledge", "source_quote": "answers policy questions from PDF documents"},
    {"text": "Data must stay in India", "type": "NFR", "category": "residency", "source_quote": "Data must stay in India"},
    {"text": "PII must be masked", "type": "NFR", "category": "privacy", "source_quote": "PII must be masked"},
    {"text": "Availability 99.9%", "type": "NFR", "category": "availability", "source_quote": "Availability 99.9%"},
]


def comp(kb, name, satisfies, layer="Tool & Integration", **kw):
    hit = kb.row_for(name)
    base = {"name": name, "layer": layer, "purpose": f"Provides {name.lower()} for this support assistant",
            "justification": f"The support assistant needs {name.lower()} to serve its customers, as the requirements state.",
            "satisfies": satisfies, "evidence_quote": hit.text if hit else "", "constraints_assumptions": []}
    base.update(kw)
    return base


def good_answer(kb):
    return {
        "requirements": copy.deepcopy(REQS),
        "components": [
            comp(kb, "Web Browsers", ["R1"], "Channels"),
            comp(kb, "Agent Orchestration", ["R1", "R2", "R3"], "Agentic Orchestration"),
            comp(kb, "Generative AI Model", ["R1", "R3"], "AI Model"),
            comp(kb, "Short-Term Session Memory", ["R1"], "Knowledge & Memory"),
            comp(kb, "Vector DB / RAG Pipeline", ["R3"], "Knowledge & Memory"),
            comp(kb, "ERP / CRM / ITSM", ["R2"], "Enterprise Data & Systems"),
            comp(kb, "Deployment Layer", ["R4", "R6"], "Deployment Layer"),
            comp(kb, "Security & Governance", ["R4", "R5"], "Security & Governance"),
        ],
        "rejected_components": [{"name": "Voice Interaction", "reason": "no voice requirement"}],
        "unaddressed_requirements": [], "needs_info": [], "conflicts": [], "assumptions": [],
    }


class Scripted:
    """complete() returns script(user, n). Records every call."""

    def __init__(self, script):
        self.script, self.calls = script, []

    def complete(self, system, user):
        self.calls.append({"system": system, "user": user})
        out = self.script(user, len(self.calls))
        return LlmReply(out if isinstance(out, str) else json.dumps(out), "fake", "fake", 10, 10, "stop")


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("LBOM_TRACE_DIR", str(tmp_path / "traces"))
    for k in ("LBOM_LLM_PROVIDER", "LBOM_LLM_MODEL", "LBOM_LLM_API_KEY"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture(scope="session")
def kb():
    return load_kb()


@pytest.fixture
def good(kb):
    return good_answer(kb)


def request(functional=FR, non_functional=NFR, **kw):
    return {"requirements": {"functional": functional, "non_functional": non_functional}, **kw}
