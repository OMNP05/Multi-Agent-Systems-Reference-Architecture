"""All paths, weights, thresholds and cut-offs for the evaluation. Edit here, not in code."""
from pathlib import Path

EVAL_ROOT = Path(__file__).resolve().parents[1]          # .../Evaluation
PROJECT = EVAL_ROOT.parent
INPUT_DIR = EVAL_ROOT / 'Input_sample'
OUTPUT_DIR = EVAL_ROOT / 'output_sample'
SCENARIOS = EVAL_ROOT / 'scenarios.json'
MANIFEST_NAME = 'run_manifest.json'   # lives inside each output_<generator-model>/ folder
DEFAULT_RUN = 'output_claude-sonnet_5-5'   # generator-model folder under output_sample/ and results/
RESULTS_DIR = EVAL_ROOT / 'results'
CACHE_DIR = RESULTS_DIR / '.cache'
REPORT_DIR = EVAL_ROOT / 'report'


def judge_folder(model):
    """Folder name for one judge model, e.g. eval_gpt-6.2-sol."""
    return 'eval_' + str(model or 'unknown').replace('/', '_').replace(' ', '_')
KB_DIR = PROJECT / 'KnowledgeBase'
VENDOR_TERMS = Path(__file__).resolve().parent / 'vendor_terms.txt'

ALLOWED_STATUS = ['ACCEPTED', 'ACCEPTED_WITH_WARNINGS', 'NEEDS_INFO', 'REJECTED', 'ERROR']
TOP_LEVEL_KEYS = {  # key -> allowed python types
    'schema_version': (str,), 'request_id': (str, type(None)), 'trace_id': (str,), 'status': (str,),
    'versions': (dict,), 'requirements': (list,), 'components': (list,), 'rejected_components': (list,),
    'unaddressed_requirements': (list,), 'needs_info': (list,), 'assumptions': (list,), 'human_review': (list,),
    'warnings': (list,), 'errors': (list,), 'guardrail_summary': (dict,), 'summary': (dict,),
    'catalog': (list,), 'dependency_rules': (list,),
}

# Fuzzy-match cut-offs
REQ_MATCH_CUTOFF = 0.6          # D6: similarity for "same requirement"
REDUNDANCY_CUTOFF = 0.9         # D10: same-layer purpose similarity treated as duplicate

# D11 status expectation
STATUS_SCORE = {'ACCEPTED': 1.0, 'ACCEPTED_WITH_WARNINGS': 0.75, 'NEEDS_INFO': 0.25, 'REJECTED': 0.0, 'ERROR': 0.0}

# D12: our check id -> guardrail key in guardrail_summary
GUARDRAIL_MAP = {'D2': 'G3 Evidence verification', 'D3': 'G2 KB membership', 'D4': 'G5 Requirement linkage',
                 'D5': 'G11 Coverage', 'D9': 'G8 Dependency closure', 'D10': 'G9 Redundancy'}

# Metric thresholds (pass/fail) and hard gates
THRESHOLDS = {'D1': 1.0, 'D2': 1.0, 'D3': 1.0, 'D4': 0.9, 'D5': 0.9, 'D6': 0.9, 'D7': 1.0, 'D8': 0.9, 'D9': 1.0,
              'D10': 1.0, 'D11': 0.75, 'D12': 0.9, 'F1': 0.8, 'J1': 0.7, 'J2': 0.7, 'J3': 0.7, 'J4': 0.7,
              'J5': 0.7}
HARD_GATES = ['D1', 'D2', 'D7']

# V1 was removed (see REMOVED_METRICS). The composite renormalises the remaining weights over the groups that have scores:
# effective weights D 0.389, F 0.222, J 0.389.
WEIGHTS = {'D': 0.35, 'F': 0.20, 'J': 0.35}
GRADES = [('A', 0.85), ('B', 0.70), ('C', 0.50), ('D', 0.0)]

# Judge (used from Task 2)
JUDGE_ENV = {'provider': 'EVAL_JUDGE_PROVIDER', 'model': 'EVAL_JUDGE_MODEL', 'api_key': 'EVAL_JUDGE_API_KEY'}

# ---- File 04 (KnowledgeBase/04_L3_Logical_Component_Reference.md) is the highest-priority grounding source ----
# Names that 04 spells differently from the allowed component list (independent copy: the agent's own table is not imported).
ALIASES_04 = {
    'Agent Orchestration': ['Agentic Orchestration'],
    'Model-Tool Connectors (MCP)': ['MCP (Model Context Protocol)'],
    'Knowledge Graph / Vector DB': ['Knowledge Graph (Relational)', 'Vector Database (Unstructured)'],
}
REF04_MAX_CHARS = 7000            # size of the "authoritative 04" block given to F1 / J4 / J5
CACHED_SECONDS = 20               # D13 note: an agent call faster than this was almost certainly served from the gateway cache
# Judge: the gateway rejects temperature while reasoning is active, so only reasoning_effort is sent (recorded in every result).
JUDGE_SETTINGS = {'model': 'gpt-6.2-sol', 'temperature': 0, 'reasoning_effort': 'high'}


REMOVED_METRICS = {
    'V1': 'V1 (Outcome gate, DeepEval DAGMetric) was removed. Every agent output has status NEEDS_INFO, so the decision tree always ended at its last question and could only return 0.0 or 0.4 (never 0.6 or 1.0). It was therefore a binary check, not a graded score: it did not show how far a case is from its target or where to improve, and it largely repeated D11, which already penalises NEEDS_INFO. The graded metrics (D1-D12, F1, J1-J5) carry the quality signal.',
}
