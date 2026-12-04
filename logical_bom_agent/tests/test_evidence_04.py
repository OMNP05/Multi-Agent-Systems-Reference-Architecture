"""File 04 is the highest-priority KB file: evidence that is correct per 04 passes G3 even if 01-03 word the component differently."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from logical_bom_agent.kb import load_kb  # noqa: E402

DASH = "\u2014"


def test_04_wording_names_the_component():
    kb = load_kb()
    for name, quote in [("BPM / RPA", f"| BPM | Process | {DASH} |"), ("API Gateway / Tool Registry", f"| API Gateway | Integration | {DASH} |"),
                        ("RDBMS / No-SQL", f"| RDBMS (Structured) | Structured | {DASH} |"),
                        ("Agent Orchestration", "| Agentic Orchestration | Core | Central component |"),
                        ("Skill Mgmt / HITL Gateway", "| HITL Gateway | Capability | Human-In-The-Loop |")]:
        assert kb.evidence_for(name, quote), name


def test_layer_level_component_accepts_any_line_of_its_04_section():
    kb = load_kb()
    assert kb.evidence_for("Deployment Layer", f"| Hybrid | Deployment | {DASH} |")
    assert kb.evidence_for("Deployment Layer", f"| On-Premise | Deployment | {DASH} |")
    assert kb.evidence_for("Security & Governance", "| Identity & Delegation | Engagement & Multi-Agent | Agent Workload Identity & Token Delegation (OAuth OBO / SPIFFE) |")


def test_wrong_component_or_invented_line_still_fails():
    kb = load_kb()
    assert not kb.evidence_for("Web Browsers", f"| BPM | Process | {DASH} |")
    assert not kb.evidence_for("Agent Orchestration", f"| Hybrid | Deployment | {DASH} |")      # a Deployment row is not evidence for another layer's component
    assert not kb.evidence_for("Security & Governance", f"| Hybrid | Deployment | {DASH} |")
    assert not kb.evidence_for("BPM / RPA", "| BPM | Made up row |")
