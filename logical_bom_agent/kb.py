"""The static knowledge base: the three markdown files in ../KnowledgeBase (read-only).

Nothing is hand-maintained here except a few dependencies. The layers and the allowed logical components are PARSED
from the KB tables, so a component can only exist if the KB names it, and evidence is looked up in the real text.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

# Order = priority. 04 is the reference page's own text for each layer/component: REQUIRED (a missing file is an error), listed
# first in the prompt and searched first for evidence. It never adds components or layers; those come only from 01-03.
FILES = {"04": "04_L3_Logical_Component_Reference.md", "01": "01_Architecture_Overview.md", "02": "02_L3_GCP_Component_Overview.md", "03": "03_GCP_BOM.md"}

# A component can only be the object of a dependency the KB itself shows (e.g. the agent sequence calls the model).
# kind "requires" is blocking (G8), "recommends" is a warning.
DEPENDENCIES = [
    ("Agent Orchestration", "Generative AI Model", "requires"),
    ("Reasoning & Action", "Generative AI Model", "requires"),
    ("Foundation Model Gateway", "Generative AI Model", "requires"),
    ("Task Decomposition & Planning", "Agent Orchestration", "requires"),
    ("Skill Mgmt / HITL Gateway", "Agent Orchestration", "requires"),
    ("Agent Orchestration", "Short-Term Session Memory", "recommends"),
    ("Model-Tool Connectors (MCP)", "API Gateway / Tool Registry", "recommends"),
]
# Logical components the KB names outside its mapping tables (checked against the text at load time).
# File 04 is the highest-priority KB file and names some components in its own wording. These are the only spellings that cannot be
# derived from the allowed name itself ("A / B" parts and "X (note)" are derived automatically in _names_in_04).
ALIASES_04 = {
    "Agent Orchestration": ["Agentic Orchestration"],
    "Model-Tool Connectors (MCP)": ["MCP (Model Context Protocol)"],
    "Knowledge Graph / Vector DB": ["Knowledge Graph (Relational)", "Vector Database (Unstructured)"],
}
EXTRA_COMPONENTS = ["Document Processing", "Context Engineering", "Reflection", "Finance Transformation", "HR & Talent"]


class KbError(Exception):
    pass


def kb_dir() -> Path:
    return Path(os.environ.get("LBOM_KB_DIR") or Path(__file__).resolve().parents[1] / "KnowledgeBase")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _cells(line: str) -> List[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _section_rows(lines: List[str], start: str, end: str) -> List[List[str]]:
    on, rows = False, []
    for ln in lines:
        if ln.startswith(start):
            on = True
        elif on and ln.startswith(end):
            break
        elif on and ln.startswith("|") and not re.match(r"^\|\s*-", ln):
            rows.append(_cells(ln))
    return rows


_FIX = {"Ai": "AI", "Finops": "FinOps"}


def _group_name(cell: str) -> str:
    t = re.sub(r"\s*\(.*?\)\s*$", "", cell).title()
    return " ".join(_FIX.get(w, w) for w in t.split())


@dataclass
class Hit:
    file: str
    line: int
    section: str
    text: str


class KB:
    def __init__(self, kb_path: Path):
        self.lines: Dict[str, List[str]] = {}
        missing = []
        for k, n in FILES.items():
            p = kb_path / n
            if p.exists():
                self.lines[k] = p.read_text(encoding="utf-8").splitlines()
            else:
                missing.append(str(p))
        if missing:
            raise KbError("KB file not found: " + "; ".join(missing))
        self.version = "sha256:" + hashlib.sha256(b"".join((kb_path / n).read_bytes() for n in FILES.values())).hexdigest()[:12]
        l1, l2, l3 = self.lines["01"], self.lines["02"], self.lines["03"]
        # layers: 01 "Layer stack" table, second column
        self.layers = [re.sub(r"[*]", "", r[1]).strip() for r in _section_rows(l1, "## 2. Layer stack", "### Diagram") if len(r) > 1 and r[1] and "Layer block" not in r[1]]
        names = [r[0] for r in _section_rows(l3, "## 2. Logical", "## 3.") if r and r[0] and r[0] != "Logical component"]
        names += [r[0] for r in _section_rows(l2, "### Layer: User", "**Interaction") if r and r[0] not in ("Component", "Others")]
        for r in _section_rows(l2, "### Security", "### Governance") + _section_rows(l2, "### Governance", "> Note"):
            head = re.sub(r"\s*\(.*?\)\s*$", "", r[0]) if r else ""
            if head and head == head.upper() and not head.startswith("GROUP") and len(head) > 6:
                names.append(_group_name(head))
        text = "\n".join(l1 + l2 + l3).lower()
        names += [n for n in EXTRA_COMPONENTS if n.lower() in text]
        self.components: Dict[str, str] = {}
        for n in names:
            self.components.setdefault(norm(n), n)
        if len(self.components) < 20 or len(self.layers) < 8:
            raise KbError(f"KB tables could not be parsed (found {len(self.components)} components, {len(self.layers)} layers)")

    def canonical(self, name: str) -> Optional[str]:
        return self.components.get(norm(name))

    def find(self, quote: str) -> List[Hit]:
        """Every KB line that contains the quote verbatim (whitespace-insensitive)."""
        q, out = norm(quote), []
        if len(q) < 8:
            return out
        for k, lines in self.lines.items():
            section = ""
            for i, ln in enumerate(lines):
                m = re.match(r"^#{2,4}\s+(.*)", ln)
                if m:
                    section = m.group(1).strip()
                if q in norm(ln):
                    out.append(Hit(k, i + 1, section, ln.strip()))
        return out

    def evidence_for(self, name: str, quote: str) -> Optional[Hit]:
        """The KB line that backs the component: it contains the quote AND names the component.
        Files 01-03 name it exactly as the allowed list does. File 04 (highest priority) may name it in its own words, see _names_in_04."""
        n = norm(name)
        hits = self.find(quote)
        hit = next((h for h in hits if n in norm(h.text)), None)
        if hit:
            return hit
        return next((h for h in hits if h.file == "04" and self._names_in_04(name, h)), None)

    def _names_in_04(self, name: str, hit: "Hit") -> bool:
        """True when this line of file 04 (the highest-priority file) is about the component:
        - a table row whose first cell is the component, one of its "A / B" parts (BPM for "BPM / RPA"), the name without a
          bracketed note ("RDBMS (Structured)") or a listed alias; or
        - for a layer-level component (Deployment Layer, Security & Governance: the component IS a layer of 04), ANY line inside
          that layer's own section of 04, because those lines are the layer's contents (e.g. the Hybrid row of the Deployment Layer)."""
        strip = lambda t: norm(re.sub(r"\s*\(.*?\)\s*", " ", t))
        wanted = {strip(name), norm(name)} | {strip(p) for p in re.split(r"\s*/\s*", name)} | {strip(a) for a in ALIASES_04.get(name, [])}
        wanted |= {norm(a) for a in ALIASES_04.get(name, [])}
        t = hit.text.strip()
        if t.startswith("|"):
            first = _cells(t)[0] if _cells(t) else ""
            if first and (strip(first) in wanted or norm(first) in wanted):
                return True
        return norm(name) == norm(self._layer_of_04_line(hit.line))

    def _layer_of_04_line(self, line_no: int) -> str:
        """Name of the layer section ("## 9. Deployment Layer" -> "Deployment Layer") that contains line `line_no` of file 04."""
        for i in range(min(line_no, len(self.lines["04"])) - 1, -1, -1):
            m = re.match(r"^##\s+\d+\.\s+(.*)", self.lines["04"][i])
            if m:
                return m.group(1).strip()
        return ""

    def row_for(self, name: str) -> Optional[Hit]:
        """First KB table row naming the component (used by tests and to show an example)."""
        n = norm(name)
        for k in ("04", "03", "02", "01"):
            section = ""
            for i, ln in enumerate(self.lines[k]):
                m = re.match(r"^#{2,4}\s+(.*)", ln)
                if m:
                    section = m.group(1).strip()
                if ln.startswith("|") and n in norm(ln):
                    return Hit(k, i + 1, section, ln.strip())
        return None

    def prompt_text(self) -> str:
        parts = []
        for k, n in FILES.items():
            body = "\n".join(self.lines[k])
            if k == "03":
                body = body.split("## 4.")[0]  # drop the project-notes section; it is not architecture
            parts.append(f"===== {n} =====\n{body.strip()}")
        return "\n\n".join(parts)


_LOCK, _CACHE = threading.Lock(), {}


def load_kb(path: Optional[Path] = None) -> KB:
    path = Path(path) if path else kb_dir()
    stamp = tuple((str(path / n), (path / n).stat().st_mtime_ns if (path / n).exists() else 0) for n in FILES.values())
    with _LOCK:
        if _CACHE.get("stamp") != stamp:
            _CACHE.update(stamp=stamp, kb=KB(path))
        return _CACHE["kb"]
