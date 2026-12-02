"""DeepEval layer: test case builder, F1 (Faithfulness), J1 to J5 (G-Eval) and V1 (DAG outcome gate).

Each metric is a function Case -> result dict (same shape as the deterministic checks). Metrics are called directly with
metric.measure(); no pytest, no CLI, no Confident AI.
"""
import os
import warnings

os.environ.setdefault('DEEPEVAL_TELEMETRY_OPT_OUT', 'YES')
warnings.filterwarnings('ignore', category=DeprecationWarning)

from deepeval.metrics import DAGMetric, FaithfulnessMetric, GEval                       # noqa: E402
from deepeval.metrics.dag import (BinaryJudgementNode, DeepAcyclicGraph, TaskNode, VerdictNode)   # noqa: E402
from deepeval.test_case import LLMTestCase, SingleTurnParams as P                        # noqa: E402

from . import config                                                                    # noqa: E402
from .deterministic_checks import make_result                                           # noqa: E402
from .judge_model import GatewayJudge                                                   # noqa: E402
from .rubrics import RUBRICS                                                            # noqa: E402

NAMES = {'F1': 'Faithfulness', 'V1': 'Outcome gate'}
NAMES.update({k: v['name'] for k, v in RUBRICS.items()})
MAX_CONTEXT_CHARS = 14000          # cap for the retrieval context (KB text) per case
_JUDGE = {}


def judge():
    if 'j' not in _JUDGE:
        _JUDGE['j'] = GatewayJudge()
    return _JUDGE['j']


# ---------------------------------------------------------------- test case builder
def input_text(case):
    sc, rb = case.scenario or {}, case.req_block
    inp = case.input or {}
    lines = [f"Provider: {inp.get('cloud_provider')} | Region: {inp.get('region')} | Environments: {', '.join(inp.get('environments') or [])}",
             f"Scale tier: {sc.get('scale_tier')} | Employees: {sc.get('employee_count')} | End users: {sc.get('end_user_count')} | Industry: {sc.get('industry')}",
             f"Use case: {sc.get('title') or ''}"]
    if rb.get('summary'):
        lines.append('Summary: ' + rb['summary'])
    for key, label in (('functional', 'Functional requirements'), ('non_functional', 'Non-functional requirements'),
                       ('constraints', 'Constraints'), ('dependencies', 'Dependencies')):
        if rb.get(key):
            lines.append(f'\n{label}:')
            lines += [f"{x['id']} ({x.get('priority', '')}): {x['text']}" for x in rb[key]]
    if rb.get('assumptions'):
        lines.append('\nAssumptions:')
        lines += [f"{x['id']}: {x['text']}" for x in rb['assumptions']]
    return '\n'.join(lines)


def output_text(case):
    o = case.output or {}
    lines = [f"Status: {o.get('status')}", '\nRequirements (output id -> text, disposition):']
    lines += [f"{r['id']}: {r['text']} [{r.get('disposition')}]" for r in o.get('requirements') or []]
    lines.append('\nSelected components:')
    for c in o.get('components') or []:
        lines.append(f"- {c['name']} ({c['layer']}): {c.get('purpose', '')} Justification: {c.get('justification', '')} "
                     f"Satisfies: {', '.join(c.get('satisfies') or []) or 'none'}")
    if o.get('rejected_components'):
        lines.append('\nRejected components:')
        lines += [f"- {r['name']}: {r.get('reason', '')}" for r in o['rejected_components']]
    if o.get('needs_info'):
        lines.append('\nQuestions to the user (needs_info):')
        lines += [f"- {n.get('question')}" for n in o['needs_info']]
    if o.get('unaddressed_requirements'):
        lines.append('\nUnaddressed requirements: ' + ', '.join(u.get('id', str(u)) if isinstance(u, dict) else str(u) for u in o['unaddressed_requirements']))
    return '\n'.join(lines)


def claims_text(case):
    """What F1 checks: only the factual prose of each component (purpose and justification)."""
    return '\n'.join(f"{c['name']}: {c.get('purpose', '')} {c.get('justification', '')}" for c in (case.output or {}).get('components') or [])


def retrieval_context(case):
    ctx, size, seen = [input_text(case)], len(input_text(case)), set()
    for c in (case.output or {}).get('components') or []:
        for e in c.get('evidence') or []:
            eid = (e or {}).get('id', '')
            line = case.kb.line(eid)
            if not line or eid in seen:
                continue
            seen.add(eid)
            section, header = case.kb.section_and_header(eid)
            item = f"KB {case.kb.files.get(eid[:2], eid)} line {eid.split(':')[-1]}, section '{section}':\n" + (header + '\n' if header and header != line else '') + line
            if size + len(item) > MAX_CONTEXT_CHARS:
                return ctx
            ctx.append(item)
            size += len(item)
    return ctx


def build_test_case(case, for_faithfulness=False):
    sc = case.scenario or {}
    return LLMTestCase(input=input_text(case), actual_output=claims_text(case) if for_faithfulness else output_text(case),
                       retrieval_context=retrieval_context(case),
                       additional_metadata={'tier': sc.get('scale_tier'), 'industry': sc.get('industry'), 'case_id': case.case_id})


# ---------------------------------------------------------------- shared runner
def _skip(case):
    if not case.output:
        return 'output missing'
    if not (case.output.get('components')):
        return f"agent returned no components (status {case.output.get('status')}); nothing to judge"
    return ''


def _run(mid, case, metric_factory, for_faithfulness=False):
    why = _skip(case)
    if why:
        return make_result(mid, None, 'not scored: ' + why, name=NAMES[mid]) | {'type': 'deepeval'}
    try:
        metric = metric_factory()
        tc = build_test_case(case, for_faithfulness)
        metric.measure(tc)
        score = metric.score
        r = make_result(mid, score, getattr(metric, 'reason', '') or '', name=NAMES[mid])
        r['type'] = 'deepeval'
        r['details'] = {'success': bool(metric.success), 'context_items': len(tc.retrieval_context or [])}
        return r
    except Exception as exc:
        r = make_result(mid, None, 'metric failed', name=NAMES[mid], error=f'{type(exc).__name__}: {str(exc)[:400]}')
        r['type'] = 'deepeval'
        return r


# ---------------------------------------------------------------- metrics
def f1(case):
    return _run('F1', case, lambda: FaithfulnessMetric(threshold=config.THRESHOLDS['F1'], model=judge(), include_reason=True,
                                                       async_mode=False), for_faithfulness=True)


def _geval(mid):
    rb = RUBRICS[mid]
    params = [getattr(P, p) for p in rb['params']]
    return lambda case: _run(mid, case, lambda: GEval(name=rb['name'], evaluation_params=params, evaluation_steps=rb['steps'],
                                                       model=judge(), threshold=config.THRESHOLDS[mid], async_mode=False))


def _v1_metric():
    # Verdict scores are 0-10 integers; DeepEval divides by 10.
    covered = BinaryJudgementNode(
        criteria='Are all requirements covered (no requirement left unaddressed, nothing listed as unaddressed)?',
        evaluation_params=[P.ACTUAL_OUTPUT],
        children=[VerdictNode(verdict=True, score=10), VerdictNode(verdict=False, score=6)])
    genuine = BinaryJudgementNode(
        criteria=('The input was complete and had every detail needed. Are the questions or reasons in the output genuinely about '
                  'something that is missing from the INPUT (not details the INPUT already states)?'),
        evaluation_params=[P.INPUT, P.ACTUAL_OUTPUT],
        children=[VerdictNode(verdict=True, score=4), VerdictNode(verdict=False, score=0)])
    accepted = BinaryJudgementNode(
        criteria='Is the status ACCEPTED or ACCEPTED_WITH_WARNINGS?', evaluation_params=[P.ACTUAL_OUTPUT],
        children=[VerdictNode(verdict=True, child=covered), VerdictNode(verdict=False, child=genuine)])
    root = TaskNode(instructions='Summarise the status, the needs_info questions and the unaddressed requirements of the output in a few lines.',
                    output_label='Outcome summary', evaluation_params=[P.INPUT, P.ACTUAL_OUTPUT], children=[accepted])
    return DAGMetric(name='Outcome gate', dag=DeepAcyclicGraph(root_nodes=[root]), model=judge(),
                     threshold=config.THRESHOLDS['V1'], include_reason=True, async_mode=False)


def v1(case):
    if not case.output:
        return make_result('V1', None, 'not scored: output missing', name=NAMES['V1']) | {'type': 'deepeval'}
    try:
        m = _v1_metric()
        m.measure(build_test_case(case))
        r = make_result('V1', m.score, getattr(m, 'reason', '') or '', name=NAMES['V1'])
        r['type'] = 'deepeval'
        r['details'] = {'success': bool(m.success)}
        return r
    except Exception as exc:
        r = make_result('V1', None, 'metric failed', name=NAMES['V1'], error=f'{type(exc).__name__}: {str(exc)[:400]}')
        r['type'] = 'deepeval'
        return r


REGISTRY = [('F1', f1)] + [(k, _geval(k)) for k in ('J1', 'J2', 'J3', 'J4', 'J5')] + [('V1', v1)]
