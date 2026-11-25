"""Request / response contract (schema_version 1.0) and the shape of the LLM's single answer."""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1.0"
Provider = Literal["openai_compatible", "azure_openai", "anthropic", "gemini"]
Status = Literal["ACCEPTED", "ACCEPTED_WITH_WARNINGS", "NEEDS_INFO", "REJECTED", "ERROR"]
ErrorCode = Literal["INVALID_INPUT", "GUARDRAIL_BLOCKING", "LLM_UNAVAILABLE", "LLM_BAD_OUTPUT", "KB_NOT_FOUND", "INTERNAL"]


# ---- request
class LlmConfig(BaseModel):
    provider: Provider
    endpoint: Optional[str] = None
    model: str = Field(min_length=1)
    api_key: str = Field(min_length=1, repr=False)


class Requirements(BaseModel):
    functional: str = ""
    non_functional: str = ""


class Options(BaseModel):
    max_retries: int = Field(default=2, ge=0, le=3)


class Clarification(BaseModel):
    """The user's answer to one question the agent asked (needs_info). Treated as part of the requirements on the next iteration."""
    question: str = Field(max_length=1000)
    answer: str = Field(min_length=1, max_length=2000)


class LogicalBomRequest(BaseModel):
    schema_version: str = SCHEMA_VERSION
    request_id: Optional[str] = None
    requirements: Requirements
    options: Options = Options()
    clarifications: List[Clarification] = Field(default=[], max_length=30)  # answers from earlier iterations
    llm: Optional[LlmConfig] = None  # else the LBOM_LLM_* environment settings


# ---- response
class Requirement(BaseModel):
    id: str
    type: Literal["FR", "NFR"]
    category: str = ""
    text: str
    ambiguous: bool = False
    ambiguity_note: str = ""
    disposition: Literal["covered", "unaddressed", "deferred_sizing"] = "covered"


class Evidence(BaseModel):
    id: str          # "<kb file no>:<line>", e.g. 03:47
    source: str
    section: str
    quote: str       # the verbatim KB line


class Dependency(BaseModel):
    id: str
    kind: Literal["requires", "recommends"]


class Component(BaseModel):
    id: str
    name: str
    layer: str
    purpose: str
    justification: str
    satisfies: List[str] = []
    required_by: List[str] = []
    evidence: List[Evidence] = []
    depends_on: List[Dependency] = []
    constraints_assumptions: List[str] = []
    validation_status: Literal["VALIDATED", "VALIDATED_WITH_WARNINGS", "NEEDS_HUMAN_REVIEW"] = "VALIDATED"
    guardrail_results: Dict[str, str] = {}


class RejectedComponent(BaseModel):
    id: str
    name: str = ""
    reason: str = ""
    detail: str = ""


class Unaddressed(BaseModel):
    id: str
    reason: str


class NeedsInfo(BaseModel):
    key: str
    question: str
    requirement_ids: List[str] = []
    blocks: List[str] = []


class Assumption(BaseModel):
    text: str
    needs_human_validation: bool = True


class Issue(BaseModel):
    guardrail: str
    component: Optional[str] = None
    message: str


class ErrorItem(BaseModel):
    code: ErrorCode
    guardrail: Optional[str] = None
    component: Optional[str] = None
    message: str


class CatalogItem(BaseModel):
    """Every logical component the KB names, with its KB line: lets a user add a component the agent left out."""
    id: str
    name: str
    evidence: Optional[Evidence] = None


class DependencyRule(BaseModel):
    subject: str
    object: str
    kind: Literal["requires", "recommends"]


class LogicalBomResponse(BaseModel):
    schema_version: str = SCHEMA_VERSION
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    status: Status
    versions: Dict[str, str] = {}
    requirements: List[Requirement] = []
    components: List[Component] = []
    rejected_components: List[RejectedComponent] = []
    unaddressed_requirements: List[Unaddressed] = []
    needs_info: List[NeedsInfo] = []
    assumptions: List[Assumption] = []
    human_review: List[str] = []
    warnings: List[Issue] = []
    errors: List[ErrorItem] = []
    guardrail_summary: Dict[str, str] = {}
    summary: Dict[str, Any] = {}
    catalog: List[CatalogItem] = []                 # all KB components (for manual add)
    dependency_rules: List[DependencyRule] = []     # so the UI can warn after a manual add / remove


# ---- the LLM's answer (one call). Lenient on extras; the guardrails judge the content.
class _L(BaseModel):
    model_config = ConfigDict(extra="ignore")


class GReq(_L):
    text: str
    type: Literal["FR", "NFR"] = "FR"
    category: str = ""
    ambiguous: bool = False
    ambiguity_note: str = ""
    source_quote: str = ""


class GComp(_L):
    name: str
    layer: str = ""
    purpose: str = ""
    justification: str = ""
    satisfies: List[str] = []
    evidence_quote: str = ""
    constraints_assumptions: List[str] = []


class GRejected(_L):
    name: str
    reason: str = ""


class GUnaddressed(_L):
    id: str
    reason: str = ""


class GNeedsInfo(_L):
    key: str = "info"
    question: str
    requirement_ids: List[str] = []
    blocks: List[str] = []


class GConflict(_L):
    requirement_ids: List[str] = []
    description: str = ""


class GenBom(_L):
    requirements: List[GReq] = []
    components: List[GComp] = []
    rejected_components: List[GRejected] = []
    unaddressed_requirements: List[GUnaddressed] = []
    needs_info: List[GNeedsInfo] = []
    conflicts: List[GConflict] = []
    assumptions: List[str] = []
