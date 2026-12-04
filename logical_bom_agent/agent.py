"""The Logical BOM agent: requirements + the static KB -> one LLM call -> guardrails -> (repair loop) -> evidence-backed BOM.

    validate input -> load KB -> LLM proposes (JSON) -> guardrails -> on blocking failure retry with the violations
    -> assemble (evidence looked up in the real KB text) -> trace

It is the same job the Pipeline tab does (which logical components the solution needs and why), with verification added.
generate_logical_bom() never raises for business failures; they come back as status + errors[].
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from pydantic import ValidationError

from . import guardrails as gr
from .kb import DEPENDENCIES, FILES, KB, KbError, load_kb, norm, slug
from .llm import LlmClient, LlmError, LlmBadOutput, env_llm, parse_json
from .schemas import (SCHEMA_VERSION, Assumption, CatalogItem, Component, Dependency, DependencyRule, ErrorItem, Evidence, GenBom, Issue,
                      LogicalBomRequest, LogicalBomResponse, NeedsInfo, RejectedComponent, Requirement, Unaddressed)
from .tracing import Trace

MODULE_VERSION = "1.0.0"
PROMPT = """You are an enterprise architect. From the application requirements and the reference architecture below, decide which LOGICAL components the solution needs, and prove each one from the reference architecture.

# Reference architecture (the ONLY source you may use)
{kb}

# How to read the reference architecture
The first file, 04_L3_Logical_Component_Reference.md, is the HIGHEST-PRIORITY source: it is the reference page's own text for each layer (its purpose, its components and what each one does). It is always present and you must use it. Decide whether a requirement really needs a component from what 04 says that layer and component are for, word the purpose and justification from it, and when 04 and another file differ on what a layer or component is for, 04 wins. Prefer an evidence_quote from 04 when 04 names the component, even when 04 words the name a little differently (for example BPM for BPM / RPA, API Gateway for API Gateway / Tool Registry, Agentic Orchestration for Agent Orchestration); copy that line exactly. For a component that is itself a layer (Deployment Layer, Security & Governance), any line of that layer's section in 04 is valid evidence. 04 does not add components: only the allowed list below does.

# Allowed logical components (use these names exactly; nothing else may be selected)
{allowed}

# Rules
1. "requirements": split the user's text into atomic requirements, in order (they become R1, R2, ... in that order). Each has "text", "type" (FR = what the system must do, NFR = quality/security/load), "category" (a short word; use "sizing" for a requirement that is only a number of users, requests or data volume), "ambiguous" (true if vague or incomplete, then "ambiguity_note") and "source_quote": an EXACT copy of the user's words it comes from. Never add a requirement the text does not state.
2. "components": select ONLY from the allowed list. For each: "name" (exactly as listed), "layer" (one reference-architecture layer), "purpose" (one sentence: what it does for THIS application), "justification" (1-2 sentences: why THIS application needs it), "satisfies" (requirement ids, e.g. ["R1"]), "evidence_quote" (an EXACT copy of one line of the reference architecture that names this component), "constraints_assumptions" (short notes, may be empty).
3. Select a component only when a requirement needs it, or another selected component requires it. Do not add components "to be safe". An agentic solution always has Agent Orchestration, a Generative AI Model and a Deployment Layer.
4. "rejected_components": allowed components you considered and left out, each with a short "reason".
5. "unaddressed_requirements": [{{"id":"R3","reason":"..."}}] for requirements no allowed component can satisfy. Every requirement (except pure "sizing") must be satisfied by a component or listed here.
6. "needs_info": [{{"key":"snake_case","question":"...","requirement_ids":[],"blocks":[]}}] for information the requirements do not give but a component depends on. "conflicts": [{{"requirement_ids":["R1","R4"],"description":"..."}}] for requirements that cannot both hold. "assumptions": strings, only if forced; prefer needs_info.
7. The BOM is provider-neutral and has NO sizing: never name products, vendors or clouds, and never write a number that is not in the requirements.
8. Plain short strings; no line breaks or double quotes inside values. Answer with ONE JSON object and nothing else:
{{"requirements":[{{"text":"...","type":"FR","category":"channel","ambiguous":false,"ambiguity_note":"","source_quote":"..."}}],"components":[{{"name":"...","layer":"...","purpose":"...","justification":"...","satisfies":["R1"],"evidence_quote":"...","constraints_assumptions":[]}}],"rejected_components":[],"unaddressed_requirements":[],"needs_info":[],"conflicts":[],"assumptions":[]}}"""


def prompt_version() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]


def _clar_text(clarifications) -> str:
    return "\n".join(f"Q: {c.question}\nA: {c.answer.strip()}" for c in clarifications or [])


def build_prompt(kb: KB, functional: str, non_functional: str, feedback: Optional[str] = None, clarifications=None):
    system = PROMPT.format(kb=kb.prompt_text(), allowed="\n".join(f"- {n}" for n in sorted(kb.components.values())))
    user = f"Functional requirements:\n{functional.strip() or '(none given)'}\n\nNon-functional requirements:\n{non_functional.strip() or '(none given)'}"
    if clarifications:
        user += ("\n\nClarifications from the user (answers to questions you asked earlier). They are authoritative and part of the requirements: "
                 "apply them, quote them in source_quote where a requirement comes from them, and do not mark a requirement ambiguous or ask again about something they answer:\n"
                 + _clar_text(clarifications))
    if feedback:
        user += f"\n\nYour previous answer failed these automatic checks. Fix every one and return the complete corrected JSON:\n{feedback}"
    return system, user


def _validate_input(fr: str, nfr: str) -> List[ErrorItem]:
    fr, nfr, errs = fr.strip(), nfr.strip(), []
    if len(fr) < 10:
        errs.append("Functional requirement is missing or too short (at least 10 characters).")
    if len(fr) + len(nfr) > 20_000:
        errs.append("Requirements are too long (limit 20,000 characters).")
    for label, t in (("Functional", fr), ("Non-functional", nfr)):
        flat = "".join(t.split())
        if t and flat and sum(ch.isalpha() for ch in flat) / len(flat) < 0.5:
            errs.append(f"{label} requirement does not look like readable text.")
    return [ErrorItem(code="INVALID_INPUT", message=m) for m in errs]


def _err(code: str, msg: str, trace: Optional[Trace], req_id=None, versions=None, errors=None) -> dict:
    out = LogicalBomResponse(request_id=req_id, trace_id=trace.id if trace else None, status="ERROR", versions=versions or {},
                             errors=errors or [ErrorItem(code=code, message=msg)]).model_dump()  # type: ignore[arg-type]
    if trace:
        trace.finish("error", {"code": code}, msg)
    return out


def _requirements(gen: Optional[GenBom]) -> List[Requirement]:
    reqs = []
    for i, r in enumerate(gen.requirements if gen else [], 1):
        reqs.append(Requirement(id=f"R{i}", type=r.type, category=r.category, text=r.text.strip(), ambiguous=r.ambiguous,
                                ambiguity_note=r.ambiguity_note.strip(),
                                disposition="deferred_sizing" if norm(r.category) in ("sizing", "sizing volume", "volume", "load") else "covered"))
    return reqs


def _needs_info(gen: GenBom, reqs: List[Requirement], has_nfr: bool) -> List[NeedsInfo]:
    out = [NeedsInfo(key=f"clarify_{r.id}", requirement_ids=[r.id],
                     question=f"{r.id} is ambiguous ({r.ambiguity_note or 'vague or incomplete'}): {r.text}. What exactly is required?") for r in reqs if r.ambiguous]
    ids = {r.id for r in reqs}
    for i, c in enumerate(gen.conflicts, 1):
        ok = [x for x in c.requirement_ids if x in ids]
        if len(set(ok)) >= 2:
            out.append(NeedsInfo(key=f"conflict_{i}", requirement_ids=sorted(set(ok)),
                                 question="Conflicting requirements: " + (c.description or "these cannot both hold") + ". Which one applies?"))
    out += [NeedsInfo(key=n.key, question=n.question, requirement_ids=[x for x in n.requirement_ids if x in ids], blocks=n.blocks) for n in gen.needs_info]
    if not has_nfr:
        out.append(NeedsInfo(key="non_functional_requirements", question="No non-functional requirements were given (availability, security, data residency, latency...). Which apply?"))
    return out


def _assemble(kb: KB, trace: Trace, req_id, versions, gen: Optional[GenBom], reqs: List[Requirement], rep: Optional[gr.Report],
              needs: List[NeedsInfo], retries: int) -> LogicalBomResponse:
    base = dict(request_id=req_id, trace_id=trace.id, versions=versions,
                guardrail_summary={f"{g} {gr.GUARDRAILS[g]}": r for g, r in (rep.results.items() if rep else [])})
    if not (rep and rep.ok and gen):
        return LogicalBomResponse(**base, status="REJECTED", requirements=reqs, needs_info=needs,
                                  errors=[ErrorItem(code="GUARDRAIL_BLOCKING", guardrail=v.guardrail, component=v.component, message=v.message) for v in (rep.blocking if rep else [])],
                                  warnings=[Issue(guardrail=v.guardrail, component=v.component, message=v.message) for v in (rep.warnings if rep else [])],
                                  summary={"requirements": len(reqs), "covered": 0, "components": 0, "retries": retries,
                                           "note": "No Logical BOM is returned: the proposal failed blocking guardrails after all retries."})
    sel = {norm(kb.canonical(c.name) or c.name): c for c in gen.components}
    ambiguous = {r.id for r in reqs if r.ambiguous}
    blocked = {norm(b) for n in needs for b in n.blocks}
    comps: List[Component] = []
    for c in gen.components:
        name = kb.canonical(c.name) or c.name
        hit = kb.evidence_for(name, c.evidence_quote)
        evidence = [Evidence(id=f"{hit.file}:{hit.line}", source=FILES[hit.file], section=hit.section, quote=hit.text)] if hit else []
        row = rep.per_component.get(c.name, {})
        review = norm(name) in blocked or bool(set(c.satisfies) & ambiguous)
        deps = [Dependency(id=slug(o), kind=k) for s, o, k in DEPENDENCIES if norm(s) == norm(name) and norm(o) in sel]
        by = sorted({slug(s) for s, o, k in DEPENDENCIES if norm(o) == norm(name) and norm(s) in sel})
        comps.append(Component(id=slug(name), name=name, layer=c.layer or "", purpose=c.purpose.strip(), justification=c.justification.strip(),
                               satisfies=c.satisfies, required_by=by, evidence=evidence, depends_on=deps,
                               constraints_assumptions=c.constraints_assumptions + ([] if c.satisfies else ["Included because another selected component requires it."]),
                               guardrail_results=row,
                               validation_status="NEEDS_HUMAN_REVIEW" if review else "VALIDATED_WITH_WARNINGS" if "warn" in row.values() else "VALIDATED"))
    covered = {r for c in gen.components for r in c.satisfies}
    una = [Unaddressed(id=u.id, reason=u.reason or "no component addresses it") for u in gen.unaddressed_requirements if u.id not in covered]
    for r in reqs:
        if r.disposition != "deferred_sizing":
            r.disposition = "unaddressed" if r.id in {u.id for u in una} else "covered"
    rejected = [RejectedComponent(id=slug(kb.canonical(r.name)), name=kb.canonical(r.name), reason=r.reason) for r in gen.rejected_components
                if kb.canonical(r.name) and norm(kb.canonical(r.name)) not in sel]
    warnings = [Issue(guardrail=v.guardrail, component=v.component, message=v.message) for v in rep.warnings]
    human = [c.id for c in comps if c.validation_status == "NEEDS_HUMAN_REVIEW"]
    status = "NEEDS_INFO" if needs else "ACCEPTED_WITH_WARNINGS" if warnings else "ACCEPTED"
    catalog = []
    for n in sorted(kb.components.values(), key=str.lower):
        h = kb.row_for(n)
        catalog.append(CatalogItem(id=slug(n), name=n, evidence=Evidence(id=f"{h.file}:{h.line}", source=FILES[h.file], section=h.section, quote=h.text) if h else None))
    rules = [DependencyRule(subject=slug(s), object=slug(o), kind=k) for s, o, k in DEPENDENCIES]
    return LogicalBomResponse(**base, status=status, requirements=reqs, components=comps, rejected_components=rejected, unaddressed_requirements=una,
                              catalog=catalog, dependency_rules=rules,
                              needs_info=needs, assumptions=[Assumption(text=a) for a in gen.assumptions], human_review=human, warnings=warnings,
                              summary={"requirements": len(reqs), "covered": sum(r.disposition == "covered" for r in reqs),
                                       "unaddressed": len(una), "components": len(comps), "rejected": len(rejected), "retries": retries})


def generate_logical_bom(request: Dict[str, Any] | LogicalBomRequest, llm: Any = None) -> dict:
    """`llm` may be any object with complete(system, user) -> LlmReply (tests); else the request's llm block or LBOM_LLM_* env."""
    try:
        req = request if isinstance(request, LogicalBomRequest) else LogicalBomRequest.model_validate(request)
    except ValidationError as e:
        msg = "; ".join(f"{'.'.join(str(p) for p in x['loc'])}: {x['msg']}" for x in e.errors())[:400]
        return LogicalBomResponse(status="ERROR", errors=[ErrorItem(code="INVALID_INPUT", message=msg)]).model_dump()
    cfg = req.llm.model_dump() if req.llm else env_llm()
    client = llm or (LlmClient(cfg) if cfg else None)
    fr, nfr = req.requirements.functional, req.requirements.non_functional
    trace = Trace({"request_id": req.request_id, "provider": (cfg or {}).get("provider"), "model": (cfg or {}).get("model"),
                   "endpoint_host": (urlsplit(cfg["endpoint"]).netloc or cfg["endpoint"]) if cfg and cfg.get("endpoint") else None,
                   "input": {"functional": fr, "non_functional": nfr, "clarifications": len(req.clarifications)}}, [cfg["api_key"]] if cfg else [])
    rid, versions = req.request_id, {"module": MODULE_VERSION, "prompt": prompt_version()}
    trace.versions = versions
    try:
        with trace.span("input_validation") as s:
            errs = _validate_input(fr, nfr)
            s["data"]["errors"] = [e.message for e in errs]
        if errs:
            return _err("INVALID_INPUT", "", trace, rid, versions, errs)
        if client is None:
            return _err("LLM_UNAVAILABLE", "No LLM is configured: pass an llm block or set LBOM_LLM_PROVIDER / _MODEL / _API_KEY.", trace, rid, versions)
        try:
            with trace.span("load_kb") as s:
                kb = load_kb()
                s["data"].update(kb_version=kb.version, components=len(kb.components), layers=len(kb.layers))
        except KbError as e:
            return _err("KB_NOT_FOUND", str(e)[:400], trace, rid, versions)
        versions["kb"] = kb.version
        input_text = f"{fr}\n{nfr}\n{_clar_text(req.clarifications)}"  # clarification answers count as user text for the grounding check (G15)

        feedback, gen, rep, reqs, needs, calls = None, None, None, [], [], 0
        for attempt in range(1, 2 + req.options.max_retries):
            system, user = build_prompt(kb, fr, nfr, feedback, req.clarifications)
            with trace.span("generate_llm", attempt=attempt) as s:
                s["data"].update(system=system, user=user)
                r = client.complete(system, user)
                calls += 1
                s["data"].update(response=r.text, model=r.model, provider=r.provider, input_tokens=r.input_tokens,
                                 output_tokens=r.output_tokens, stop_reason=r.stop_reason)
            gen, schema_err = None, None
            try:
                gen = GenBom.model_validate(parse_json(r.text))
            except (LlmBadOutput, ValidationError) as e:
                schema_err = str(e)[:400]
            reqs = _requirements(gen)
            needs = _needs_info(gen, reqs, bool(nfr.strip())) if gen else []
            with trace.span("guardrails", attempt=attempt) as s:
                rep = gr.run_guardrails(gr.Ctx(kb=kb, reqs=reqs, gen=gen, input_text=input_text, schema_error=schema_err,
                                               source_quotes=[q.source_quote for q in gen.requirements] if gen else [],
                                               extra_needs={i for n in needs for i in n.requirement_ids}))
                s["data"].update(results=rep.results, blocking=[v.__dict__ for v in rep.blocking], warnings=[v.__dict__ for v in rep.warnings], schema_error=schema_err)
            if rep.ok:
                break
            feedback = rep.feedback()
            trace.decision(step="retry", attempt=attempt, feedback=feedback)

        retries = attempt - 1
        with trace.span("assemble") as s:
            out = _assemble(kb, trace, rid, versions, gen, reqs, rep, needs, retries)
            s["data"].update(status=out.status, components=len(out.components))
        for c in out.components:
            trace.decision(step="decision", decision="included", component=c.name, requirements=c.satisfies,
                           evidence=[e.id for e in c.evidence], guardrails=c.guardrail_results, status=c.validation_status)
        for x in out.rejected_components:
            trace.decision(step="decision", decision="rejected", component=x.name, reason=x.reason)
        trace.finish(out.status, {"components": len(out.components), "retries": retries, "llm_calls": calls, "guardrails": rep.results if rep else {}})
        return out.model_dump()
    except LlmError as e:
        return _err("LLM_UNAVAILABLE", trace.scrub(str(e)), trace, rid, versions)
    except Exception as e:  # never leak the key
        return _err("INTERNAL", trace.scrub(f"{type(e).__name__}: {str(e)[:300]}"), trace, rid, versions)
