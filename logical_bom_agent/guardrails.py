"""Guardrails G1-G14: deterministic checks on the LLM's proposal. The LLM never validates itself.

run_guardrails(ctx) runs every check (no early exit) and returns a Report. "blocking" = the proposal cannot be accepted
(repair loop, then REJECTED). "warning" = reported, accepted. A check that crashes counts as a failure.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set

from .kb import DEPENDENCIES, KB, norm
from .schemas import GenBom, Requirement

GUARDRAILS: Dict[str, str] = {
    "G1": "Structured output", "G2": "KB membership", "G3": "Evidence verification", "G4": "Evidence presence",
    "G5": "Requirement linkage", "G6": "Requirement id validity", "G7": "Layer validity", "G8": "Dependency closure",
    "G9": "Redundancy", "G10": "Unsupported specification", "G11": "Coverage", "G12": "Selection consistency",
    "G13": "Ambiguity gate", "G14": "Justification quality", "G15": "Requirement grounding",
}


@dataclass
class Violation:
    guardrail: str
    severity: str  # "blocking" | "warning"
    message: str
    component: Optional[str] = None


@dataclass
class Ctx:
    kb: KB
    reqs: List[Requirement]
    gen: Optional[GenBom]
    input_text: str = ""
    schema_error: Optional[str] = None
    source_quotes: List[str] = field(default_factory=list)  # one per requirement, as the LLM wrote it
    extra_needs: Set[str] = field(default_factory=set)      # requirement ids a needs_info item already covers


def _v(g, sev, msg, comp=None):
    return Violation(g, sev, msg, comp)


def _comps(c: Ctx):
    return c.gen.components if c.gen else []


def _names(c: Ctx) -> Set[str]:
    return {norm(x.name) for x in _comps(c)}


def _canon(c: Ctx, n: str) -> str:
    return c.kb.canonical(n) or n


def g1(c: Ctx):
    if c.schema_error:
        return [_v("G1", "blocking", f"the answer is not valid JSON of the required shape: {c.schema_error}")]
    if not c.gen or not c.gen.components:
        return [_v("G1", "blocking", "the proposal selects no components")]
    if not c.gen.requirements:
        return [_v("G1", "blocking", "the proposal lists no requirements")]
    return []


def g2(c: Ctx):
    return [_v("G2", "blocking", f"{x.name!r} is not a logical component named in the knowledge base (invented); use only the allowed list", x.name)
            for x in _comps(c) if not c.kb.canonical(x.name)]


def g3(c: Ctx):
    out = []
    for x in _comps(c):
        if x.evidence_quote.strip() and c.kb.canonical(x.name) and not c.kb.evidence_for(x.name, x.evidence_quote):
            out.append(_v("G3", "blocking", f"{_canon(c, x.name)}: the evidence quote is not a verbatim knowledge-base line that names this component: {x.evidence_quote[:80]!r}", x.name))
    return out


def g4(c: Ctx):
    return [_v("G4", "blocking", f"{_canon(c, x.name)} has no evidence quote", x.name) for x in _comps(c) if not x.evidence_quote.strip()]


def _required_by_selected(c: Ctx) -> Set[str]:
    sel = {norm(x.name) for x in _comps(c)}
    return {norm(o) for s, o, k in DEPENDENCIES if k == "requires" and norm(s) in sel}


def g5(c: Ctx):
    need = _required_by_selected(c)
    return [_v("G5", "blocking", f"{_canon(c, x.name)} serves no requirement and no selected component requires it", x.name)
            for x in _comps(c) if not x.satisfies and norm(x.name) not in need]


def g6(c: Ctx):
    ids, out = {r.id for r in c.reqs}, []
    for x in _comps(c):
        bad = [r for r in x.satisfies if r not in ids]
        if bad:
            out.append(_v("G6", "blocking", f"{_canon(c, x.name)} cites unknown requirement id(s) {', '.join(bad)}", x.name))
    if c.gen:
        for u in c.gen.unaddressed_requirements:
            if u.id not in ids:
                out.append(_v("G6", "blocking", f"unaddressed_requirements names unknown requirement id {u.id}"))
    return out


def g7(c: Ctx):
    layers = {norm(l) for l in c.kb.layers}
    return [_v("G7", "warning", f"{_canon(c, x.name)}: layer {x.layer!r} is not one of the knowledge-base layers", x.name)
            for x in _comps(c) if x.layer and norm(x.layer) not in layers and not any(norm(x.layer) in l or l in norm(x.layer) for l in layers)]


def g8(c: Ctx):
    sel, rej, out = _names(c), {norm(r.name) for r in (c.gen.rejected_components if c.gen else [])}, []
    for s, o, kind in DEPENDENCIES:
        if norm(s) in sel and norm(o) not in sel:
            if kind == "requires":
                out.append(_v("G8", "blocking", f"{s} requires {o}, which is missing" + (" (you rejected it)" if norm(o) in rej else ""), s))
            elif norm(o) not in rej:
                out.append(_v("G8", "warning", f"{s} recommends {o}; it is neither selected nor rejected with a reason", s))
    return out


def g9(c: Ctx):
    seen, out = set(), []
    for x in _comps(c):
        k = norm(c.kb.canonical(x.name) or x.name)
        if k in seen:
            out.append(_v("G9", "blocking", f"{_canon(c, x.name)} is selected more than once", x.name))
        seen.add(k)
    return out


_NUM = re.compile(r"(?<![A-Za-z0-9_\-.])\d[\d,]*(?:\.\d+)?(?![A-Za-z0-9_\-])")
_PROVIDER = re.compile(r"\b(GCP|Google|Vertex|Gemini|Firebase|Apigee|Memorystore|Firestore|BigQuery|Cloud Run|GKE|Pub/Sub|Spanner|AlloyDB|"
                       r"Cloud SQL|Dialogflow|Azure|AWS|Amazon|OpenAI|IBM|Salesforce|SAP|Redis|Anthropic|Claude|GPT)\b")


def _nums(t: str) -> Set[float]:
    out = set()
    for m in _NUM.findall(t):
        try:
            out.add(float(m.replace(",", "")))
        except ValueError:
            pass
    return out


def _free_text(c: Ctx):
    g = c.gen
    if not g:
        return
    for x in g.components:
        for t in [x.purpose, x.justification, *x.constraints_assumptions]:
            if t:
                yield x.name, t
    for r in g.rejected_components:
        if r.reason:
            yield r.name, r.reason
    for u in g.unaddressed_requirements:
        yield None, u.reason
    for a in g.assumptions:
        yield None, a
    for n in g.needs_info:
        yield None, n.question


def g10(c: Ctx):
    allowed, low, out = _nums(c.input_text), c.input_text.lower(), []
    for who, text in _free_text(c):
        for n in _nums(text) - allowed:
            out.append(_v("G10", "blocking", f"number {n:g} is not in the requirements: {text[:80]!r}", who))
        for m in _PROVIDER.finditer(text):
            if m.group(0).lower() not in low:
                out.append(_v("G10", "blocking", f"provider-specific term {m.group(0)!r} in a provider-neutral BOM: {text[:80]!r}", who))
    return out


def g11(c: Ctx):
    covered = {r for x in _comps(c) for r in x.satisfies} | {u.id for u in (c.gen.unaddressed_requirements if c.gen else [])}
    return [_v("G11", "blocking", f"requirement {r.id} ({r.text[:60]}) is neither satisfied by a component nor listed as unaddressed")
            for r in c.reqs if r.disposition != "deferred_sizing" and r.id not in covered]


def g12(c: Ctx):
    sel = _names(c)
    return [_v("G12", "blocking", f"{r.name} is both selected and rejected", r.name)
            for r in (c.gen.rejected_components if c.gen else []) if norm(r.name) in sel]


def g13(c: Ctx):
    out = []
    for r in c.reqs:
        if r.ambiguous and r.id not in c.extra_needs and any(r.id in x.satisfies for x in _comps(c)):
            out.append(_v("G13", "warning", f"requirement {r.id} is ambiguous and components depend on it; a clarification question was added"))
    return out


def g14(c: Ctx):
    out = []
    for x in _comps(c):
        j, name = (x.justification or "").strip(), set(re.findall(r"[a-z0-9]+", norm(x.name)))
        if not j:
            out.append(_v("G14", "blocking", f"{_canon(c, x.name)} has no justification", x.name))
        elif len(j) < 25 or set(re.findall(r"[a-z0-9]+", j.lower())) <= name | {"the", "a", "is", "for"}:
            out.append(_v("G14", "warning", f"{_canon(c, x.name)} justification is too short or only restates the component name", x.name))
        if not (x.purpose or "").strip():
            out.append(_v("G14", "warning", f"{_canon(c, x.name)} has no purpose", x.name))
    return out


def g15(c: Ctx):
    hay = re.sub(r"[\s\W_]+", " ", c.input_text.lower())
    return [_v("G15", "blocking", f"requirement {r.id} is not grounded in the input text (source_quote {q[:60]!r}); do not add requirements the text does not state")
            for r, q in zip(c.reqs, c.source_quotes) if re.sub(r"[\s\W_]+", " ", q.lower()).strip() not in hay or len(q.strip()) < 3]


CHECKS: Dict[str, Callable[[Ctx], List[Violation]]] = {
    "G1": g1, "G2": g2, "G3": g3, "G4": g4, "G5": g5, "G6": g6, "G7": g7, "G8": g8, "G9": g9, "G10": g10,
    "G11": g11, "G12": g12, "G13": g13, "G14": g14, "G15": g15,
}


@dataclass
class Report:
    violations: List[Violation] = field(default_factory=list)
    results: Dict[str, str] = field(default_factory=dict)             # G -> pass | warn | fail
    per_component: Dict[str, Dict[str, str]] = field(default_factory=dict)

    @property
    def blocking(self):
        return [v for v in self.violations if v.severity == "blocking"]

    @property
    def warnings(self):
        return [v for v in self.violations if v.severity == "warning"]

    @property
    def ok(self):
        return not self.blocking

    def feedback(self, limit: int = 30) -> str:
        lines = [f"{v.guardrail} ({GUARDRAILS[v.guardrail]}): {v.message}" for v in self.blocking][:limit]
        return "\n".join(lines) + (f"\n... and {len(self.blocking) - limit} more" if len(self.blocking) > limit else "")


def run_guardrails(ctx: Ctx) -> Report:
    rep = Report()
    for gid, fn in CHECKS.items():
        try:
            vs = fn(ctx)
        except Exception as e:  # a bug in a check fails closed
            vs = [Violation(gid, "blocking", f"guardrail crashed: {type(e).__name__}: {str(e)[:100]}")]
        rep.violations += vs
        rep.results[gid] = "fail" if any(v.severity == "blocking" for v in vs) else "warn" if vs else "pass"
    for x in _comps(ctx):
        rep.per_component[x.name] = {g: ("fail" if any(v.severity == "blocking" and v.guardrail == g and norm(v.component or "") == norm(x.name) for v in rep.violations)
                                         else "warn" if any(v.guardrail == g and norm(v.component or "") == norm(x.name) for v in rep.violations) else "pass")
                                     for g in CHECKS}
    return rep
