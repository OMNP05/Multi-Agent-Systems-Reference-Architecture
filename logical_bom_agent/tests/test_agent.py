import copy
import json

from conftest import FR, NFR, Scripted, good_answer, request
from logical_bom_agent import generate_logical_bom, get_trace
from logical_bom_agent.llm import LlmError
from logical_bom_agent.schemas import LogicalBomResponse

KEY = "sk-super-secret-key-1234567890"


def run(kb, script=None, req=None, **kw):
    llm = Scripted(script or (lambda u, n: good_answer(kb)))
    return generate_logical_bom(req or request(), llm=llm), llm


def test_kb_is_parsed_from_the_markdown(kb):
    assert "Generative AI Model" in kb.components.values() and "Web Browsers" in kb.components.values()
    assert len(kb.layers) == 10 and len(kb.components) >= 40


def test_happy_path_obeys_the_contract_and_every_component_is_evidenced(kb):
    out, llm = run(kb)
    LogicalBomResponse.model_validate(out)
    assert out["status"] in ("ACCEPTED", "ACCEPTED_WITH_WARNINGS") and len(llm.calls) == 1   # ONE llm call
    assert out["summary"]["covered"] == out["summary"]["requirements"] == 6
    for c in out["components"]:
        assert c["evidence"] and c["justification"] and c["purpose"]
        e = c["evidence"][0]
        assert c["name"].lower() in e["quote"].lower() and e["source"].endswith(".md") and ":" in e["id"]   # real KB line naming it


def test_output_is_provider_neutral_with_no_sizing(kb):
    out, _ = run(kb)
    for c in out["components"]:
        assert not ({"sku", "qty", "vcpu", "price"} & set(c))
    assert "vertex" not in json.dumps([c["justification"] + c["purpose"] for c in out["components"]]).lower()


def test_dependencies_reported_both_ways(kb):
    out, _ = run(kb)
    orch = next(c for c in out["components"] if c["name"] == "Agent Orchestration")
    assert {"id": "generative-ai-model", "kind": "requires"} in orch["depends_on"]
    assert "agent-orchestration" in next(c for c in out["components"] if c["name"] == "Generative AI Model")["required_by"]


def test_repair_loop_fixes_a_bad_first_answer(kb):
    def script(u, n):
        a = good_answer(kb)
        if n == 1:
            a["components"][0]["name"] = "Quantum Flux Router"   # invented
        return a
    out, llm = run(kb, script)
    assert out["status"] != "REJECTED" and out["summary"]["retries"] == 1 and len(llm.calls) == 2
    assert "failed these automatic checks" in llm.calls[1]["user"] and "G2" in llm.calls[1]["user"]


def test_persistent_violation_is_rejected_with_no_bom(kb):
    def script(u, n):
        a = good_answer(kb)
        a["components"][0]["evidence_quote"] = ""
        return a
    out, llm = run(kb, script, request(options={"max_retries": 2}))
    assert out["status"] == "REJECTED" and out["components"] == [] and len(llm.calls) == 3
    assert any(e["guardrail"] == "G4" for e in out["errors"])


def test_zero_retries_is_one_attempt(kb):
    out, llm = run(kb, lambda u, n: {"components": []}, request(options={"max_retries": 0}))
    assert out["status"] == "REJECTED" and len(llm.calls) == 1


def test_garbage_answer_is_rejected_not_crashed(kb):
    out, _ = run(kb, lambda u, n: "I cannot help with that")
    assert out["status"] == "REJECTED" and any(e["guardrail"] == "G1" for e in out["errors"])


def test_ambiguity_raises_needs_info_and_human_review(kb):
    def script(u, n):
        a = good_answer(kb)
        a["requirements"][0].update(ambiguous=True, ambiguity_note="which channels?")
        return a
    out, _ = run(kb, script)
    assert out["status"] == "NEEDS_INFO" and any(n["requirement_ids"] == ["R1"] for n in out["needs_info"])
    assert "web-browsers" in out["human_review"]


def test_conflict_is_surfaced(kb):
    def script(u, n):
        a = good_answer(kb)
        a["conflicts"] = [{"requirement_ids": ["R4", "R6"], "description": "residency vs availability"}]
        return a
    out, _ = run(kb, script)
    assert any(n["key"].startswith("conflict") and set(n["requirement_ids"]) == {"R4", "R6"} for n in out["needs_info"])


def test_no_nfr_asks_for_them(kb):
    out, _ = run(kb, req=request(non_functional=""), script=lambda u, n: {**good_answer(kb), "requirements": good_answer(kb)["requirements"][:3]} | {
        "components": [c for c in good_answer(kb)["components"] if c["name"] != "Security & Governance"]})
    assert any(n["key"] == "non_functional_requirements" for n in out["needs_info"])


def test_unaddressed_requirement_is_reported(kb):
    def script(u, n):
        a = good_answer(kb)
        for c in a["components"]:
            c["satisfies"] = [r for r in c["satisfies"] if r != "R5"]
        a["unaddressed_requirements"] = [{"id": "R5", "reason": "no KB component for PII masking"}]
        return a
    out, _ = run(kb, script)
    assert [u["id"] for u in out["unaddressed_requirements"]] == ["R5"]
    assert next(r for r in out["requirements"] if r["id"] == "R5")["disposition"] == "unaddressed"


# ---- input / infrastructure errors
def test_empty_functional_requirement(kb):
    out, _ = run(kb, req=request(functional=""))
    assert out["status"] == "ERROR" and out["errors"][0]["code"] == "INVALID_INPUT" and out["trace_id"]


def test_garbled_input(kb):
    assert run(kb, req=request(functional="@@@@ #### $$$$ %%%% ^^^^ &&&&"))[0]["errors"][0]["code"] == "INVALID_INPUT"


def test_malformed_request():
    assert generate_logical_bom({"requirements": "nope"})["errors"][0]["code"] == "INVALID_INPUT"


def test_no_llm_configured():
    assert generate_logical_bom(request())["errors"][0]["code"] == "LLM_UNAVAILABLE"


def test_llm_outage_is_reported_not_raised():
    class Down:
        def complete(self, s, u):
            raise LlmError("connection refused")
    out = generate_logical_bom(request(), llm=Down())
    assert out["status"] == "ERROR" and out["errors"][0]["code"] == "LLM_UNAVAILABLE"


def test_missing_kb_folder(monkeypatch, tmp_path, kb):
    monkeypatch.setenv("LBOM_KB_DIR", str(tmp_path))
    assert run(kb)[0]["errors"][0]["code"] == "KB_NOT_FOUND"


# ---- tracing
def test_trace_has_every_step_and_decisions(kb):
    out, _ = run(kb)
    t = get_trace(out["trace_id"])
    assert [s["name"] for s in t["spans"]] == ["input_validation", "load_kb", "generate_llm", "guardrails", "assemble"]
    inc = [d for d in t["decisions"] if d.get("decision") == "included"]
    assert inc and all(d["evidence"] and d["guardrails"] for d in inc) and any(d.get("decision") == "rejected" for d in t["decisions"])
    assert t["versions"]["kb"] and t["versions"]["prompt"] and t["status"] == out["status"]
    llm = next(s for s in t["spans"] if s["name"] == "generate_llm")["data"]
    assert llm["system"] and llm["response"] and llm["input_tokens"] == 10


def test_trace_records_retry_feedback(kb):
    def script(u, n):
        a = good_answer(kb)
        if n == 1:
            a["components"][0]["evidence_quote"] = ""
        return a
    out, _ = run(kb, script)
    t = get_trace(out["trace_id"])
    assert [s["attempt"] for s in t["spans"] if s["name"] == "guardrails"] == [1, 2]
    assert any(d["step"] == "retry" and "G4" in d["feedback"] for d in t["decisions"])


def test_trace_survives_a_restart(kb):
    import logical_bom_agent.tracing as tr
    out, _ = run(kb)
    tr._STORE.clear()
    t = get_trace(out["trace_id"])
    assert t and t["spans"] and t["decisions"]


def test_api_key_never_appears_anywhere(kb, tmp_path):
    class Leaky(Scripted):
        def complete(self, s, u):
            r = super().complete(s, u)
            r.text = r.text.replace('"components"', f'"assumptions":["{KEY}"],"components"', 1)
            return r
    req = request(llm={"provider": "openai_compatible", "model": "m", "api_key": KEY, "endpoint": "https://llm.example.com/v1"})
    out = generate_logical_bom(req, llm=Leaky(lambda u, n: good_answer(kb)))
    t = get_trace(out["trace_id"])
    disk = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "traces").glob("*.jsonl"))
    assert KEY not in json.dumps(out) and KEY not in json.dumps(t) and KEY not in disk
    assert t["meta"]["endpoint_host"] == "llm.example.com"


def test_internal_error_does_not_leak_the_key(kb):
    class Boom:
        def complete(self, s, u):
            raise RuntimeError(f"auth failed for {KEY}")
    req = request(llm={"provider": "openai_compatible", "model": "m", "api_key": KEY})
    out = generate_logical_bom(req, llm=Boom())
    assert out["status"] == "ERROR" and KEY not in json.dumps(out)


def test_same_input_same_output(kb):
    a, _ = run(kb)
    b, _ = run(kb)
    assert [c["id"] for c in a["components"]] == [c["id"] for c in b["components"]] and a["versions"] == b["versions"]


def test_response_carries_the_full_catalog_so_the_ui_can_add_any_component(kb):
    out, _ = run(kb)
    names = {c["name"] for c in out["catalog"]}
    assert names == set(kb.components.values())                       # every KB component, nothing else
    assert all(c["evidence"] and c["name"].lower() in c["evidence"]["quote"].lower() for c in out["catalog"])   # each with its real KB line
    chosen = {c["id"] for c in out["components"]}
    assert chosen < {c["id"] for c in out["catalog"]}                  # AI selection is a subset, so the rest can be added
    assert {"subject": "agent-orchestration", "object": "generative-ai-model", "kind": "requires"} in out["dependency_rules"]


def test_component_ids_match_between_components_and_catalog(kb):
    out, _ = run(kb)
    cat = {c["id"]: c["name"] for c in out["catalog"]}
    assert all(cat[c["id"]] == c["name"] for c in out["components"])
    assert all(d["id"] in cat for c in out["components"] for d in c["depends_on"])


def test_clarifications_reach_the_prompt_and_count_as_user_text(kb, good):
    from conftest import FR, NFR, Scripted
    from logical_bom_agent.agent import generate_logical_bom
    llm = Scripted(lambda user, n: good)
    out = generate_logical_bom({"requirements": {"functional": FR, "non_functional": NFR},
                                "clarifications": [{"question": "Cache lifetime?", "answer": "24 hours"}]}, llm=llm)
    assert "Q: Cache lifetime?" in llm.calls[0]["user"] and "A: 24 hours" in llm.calls[0]["user"]
    assert out["status"] != "ERROR"


def test_empty_clarification_answer_is_invalid_input():
    from conftest import FR, Scripted
    from logical_bom_agent.agent import generate_logical_bom
    out = generate_logical_bom({"requirements": {"functional": FR}, "clarifications": [{"question": "q", "answer": ""}]}, llm=Scripted(lambda u, n: {}))
    assert out["status"] == "ERROR" and out["errors"][0]["code"] == "INVALID_INPUT"
