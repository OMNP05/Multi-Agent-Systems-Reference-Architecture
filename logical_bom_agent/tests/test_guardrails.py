"""Guardrail mutation tests: corrupt a good proposal in one specific way; the intended guardrail must catch it. No LLM."""
import copy

from conftest import FR, NFR, good_answer
from logical_bom_agent import guardrails as gr
from logical_bom_agent.agent import _requirements
from logical_bom_agent.schemas import GenBom

INPUT = f"{FR}\n{NFR}"


def run(kb, ans, schema_error=None, extra_needs=()):
    gen = None if schema_error else GenBom.model_validate(ans)
    reqs = _requirements(gen)
    return gr.run_guardrails(gr.Ctx(kb=kb, reqs=reqs, gen=gen, input_text=INPUT, schema_error=schema_error,
                                    source_quotes=[r.source_quote for r in gen.requirements] if gen else [], extra_needs=set(extra_needs)))


def fired(rep, g, sev=None):
    return [v for v in rep.violations if v.guardrail == g and (sev is None or v.severity == sev)]


def mut(good):
    return copy.deepcopy(good)


def c(ans, name):
    return next(x for x in ans["components"] if x["name"] == name)


def test_clean_proposal_passes_everything(kb, good):
    rep = run(kb, good)
    assert rep.ok, rep.feedback()
    assert all(v == "pass" for v in rep.results.values()), rep.results


def test_G1_invalid_schema(kb):
    assert fired(run(kb, None, schema_error="invalid JSON"), "G1", "blocking")


def test_G1_no_components(kb, good):
    good["components"] = []
    assert fired(run(kb, good), "G1", "blocking")


def test_G2_invented_component(kb, good):
    good["components"][0]["name"] = "Quantum Flux Router"
    assert fired(run(kb, good), "G2", "blocking")


def test_G3_quote_not_in_kb(kb, good):
    c(good, "Web Browsers")["evidence_quote"] = "| Web Browsers | A line the knowledge base does not contain |"
    assert fired(run(kb, good), "G3", "blocking")


def test_G3_real_kb_line_that_names_a_different_component(kb, good):
    c(good, "Web Browsers")["evidence_quote"] = kb.row_for("Voice Interaction").text
    assert fired(run(kb, good), "G3", "blocking")


def test_G4_no_evidence(kb, good):
    c(good, "Web Browsers")["evidence_quote"] = ""
    assert fired(run(kb, good), "G4", "blocking")


def test_G5_component_serving_nothing(kb, good):
    c(good, "Web Browsers")["satisfies"] = []
    assert fired(run(kb, good), "G5", "blocking")


def test_G5_component_required_by_another_is_allowed(kb, good):
    c(good, "Generative AI Model")["satisfies"] = []   # Agent Orchestration requires it
    assert not fired(run(kb, good), "G5")


def test_G6_unknown_requirement_id(kb, good):
    c(good, "Web Browsers")["satisfies"] = ["R99"]
    assert fired(run(kb, good), "G6", "blocking")


def test_G7_unknown_layer_warns(kb, good):
    c(good, "Web Browsers")["layer"] = "Underwater Basket Weaving"
    assert fired(run(kb, good), "G7", "warning") and run(kb, good).ok


def test_G8_missing_required_dependency(kb, good):
    good["components"] = [x for x in good["components"] if x["name"] != "Generative AI Model"]
    assert any("requires" in v.message for v in fired(run(kb, good), "G8", "blocking"))


def test_G8_recommended_dependency_missing_is_only_a_warning(kb, good):
    good["components"] = [x for x in good["components"] if x["name"] != "Short-Term Session Memory"]
    rep = run(kb, good)
    assert fired(rep, "G8", "warning") and not fired(rep, "G8", "blocking")


def test_G8_rejecting_the_dependency_silences_the_warning(kb, good):
    good["components"] = [x for x in good["components"] if x["name"] != "Short-Term Session Memory"]
    good["rejected_components"].append({"name": "Short-Term Session Memory", "reason": "stateless"})
    assert not fired(run(kb, good), "G8")


def test_G9_duplicate_component(kb, good):
    good["components"].append(copy.deepcopy(good["components"][0]))
    assert fired(run(kb, good), "G9", "blocking")


def test_G10_invented_number(kb, good):
    c(good, "Web Browsers")["justification"] = "Needed to handle 25000 concurrent sessions for the support assistant."
    assert fired(run(kb, good), "G10", "blocking")


def test_G10_number_from_the_requirements_is_fine(kb, good):
    c(good, "Web Browsers")["justification"] = "Supports the 99.9% availability target for the support assistant."
    assert not fired(run(kb, good), "G10")


def test_G10_provider_product_name(kb, good):
    c(good, "Web Browsers")["purpose"] = "Implemented with Vertex AI for the support assistant"
    assert fired(run(kb, good), "G10", "blocking")


def test_G11_requirement_dropped(kb, good):
    for x in good["components"]:
        x["satisfies"] = [r for r in x["satisfies"] if r != "R2"]
    assert any("R2" in v.message for v in fired(run(kb, good), "G11", "blocking"))


def test_G11_listing_it_unaddressed_is_accepted(kb, good):
    for x in good["components"]:
        x["satisfies"] = [r for r in x["satisfies"] if r != "R2"]
    good["unaddressed_requirements"].append({"id": "R2", "reason": "no component"})
    assert not fired(run(kb, good), "G11")


def test_G11_sizing_requirement_is_deferred(kb, good):
    good["requirements"].append({"text": "5000 chats a day", "type": "NFR", "category": "sizing", "source_quote": "Availability 99.9%"})
    assert not fired(run(kb, good), "G11")


def test_G12_selected_and_rejected(kb, good):
    good["rejected_components"].append({"name": "Web Browsers", "reason": "x"})
    assert fired(run(kb, good), "G12", "blocking")


def test_G13_ambiguous_requirement_warns_unless_needs_info(kb, good):
    good["requirements"][0]["ambiguous"] = True
    assert fired(run(kb, good), "G13", "warning")
    assert not fired(run(kb, good, extra_needs=["R1"]), "G13")


def test_G14_missing_justification(kb, good):
    c(good, "Web Browsers")["justification"] = ""
    assert fired(run(kb, good), "G14", "blocking")


def test_G14_justification_restating_the_name(kb, good):
    c(good, "Web Browsers")["justification"] = "Web Browsers"
    assert fired(run(kb, good), "G14", "warning")


def test_G15_requirement_not_in_the_input(kb, good):
    good["requirements"].append({"text": "Support voice calls", "type": "FR", "category": "channel", "source_quote": "customers phone the hotline"})
    assert fired(run(kb, good), "G15", "blocking")


def test_every_guardrail_has_a_test_here():
    src = open(__file__, encoding="utf-8").read()
    for g in gr.GUARDRAILS:
        assert f"test_{g}_" in src, f"no mutation test for {g}"


def test_crashing_guardrail_fails_closed(kb, good, monkeypatch):
    monkeypatch.setitem(gr.CHECKS, "G9", lambda c: 1 / 0)
    rep = run(kb, good)
    assert not rep.ok and rep.results["G9"] == "fail"


def test_feedback_lists_every_blocking_violation(kb, good):
    c(good, "Web Browsers")["evidence_quote"] = ""
    good["components"][1]["name"] = "Quantum Flux Router"
    fb = run(kb, good).feedback()
    assert "G4" in fb and "G2" in fb
