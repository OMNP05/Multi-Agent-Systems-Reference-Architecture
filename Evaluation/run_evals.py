"""Evaluate the agent outputs one case at a time and save Evaluation/results/eval_NN.json.

    python Evaluation/run_evals.py --only 01 --skip-llm     deterministic checks only (free)
    python Evaluation/run_evals.py                          all cases, all layers
    python Evaluation/run_evals.py --only 05 07 --force     re-evaluate selected cases
    python Evaluation/run_evals.py --run-subdir MODEL       evaluate output_sample/MODEL/ (results/MODEL/)
"""
import argparse
import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault('DEEPEVAL_TELEMETRY_OPT_OUT', 'YES')
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[1] / '.env')
except ImportError:
    pass

from evals import config, io_utils, scoring            # noqa: E402
from evals.deterministic_checks import REGISTRY as DET_REGISTRY, make_result   # noqa: E402


def llm_registry():
    """DeepEval metrics (Task 2). Returns [] until evals/deepeval_metrics.py exists."""
    try:
        from evals.deepeval_metrics import REGISTRY
        return REGISTRY
    except ImportError:
        return []


def run_metric(mid, fn, case):
    try:
        return fn(case)
    except Exception as exc:                                  # never crash a run
        r = make_result(mid, None, 'metric crashed', error=f'{type(exc).__name__}: {exc}')
        r['details'] = {'traceback': traceback.format_exc()[-1500:]}
        return r


def evaluate_case(case, skip_llm, judge_info):
    metrics = [run_metric(mid, fn, case) for mid, fn in DET_REGISTRY]
    partial = skip_llm
    if not skip_llm:
        reg = llm_registry()
        if not reg:
            partial = True
            print('  (no DeepEval layer installed yet: deterministic only)')
        for mid, fn in reg:
            metrics.append(run_metric(mid, fn, case))
    fin = scoring.finalize(metrics)
    o = case.output or {}
    sc = case.scenario or {}
    return {
        'case_id': case.case_id, 'input_file': case.input_path.name,
        'output_file': str(case.output_path.relative_to(config.EVAL_ROOT)).replace(os.sep, '/') if case.output_path.exists() else '',
        'tier': sc.get('scale_tier'), 'industry': sc.get('industry'), 'title': sc.get('title'),
        'employee_count': sc.get('employee_count'), 'agent_status': o.get('status') or 'MISSING',
        'judge': judge_info, 'agent_model': (case.manifest or {}).get('model'),
        'evaluated_at': datetime.now(timezone.utc).replace(microsecond=0).isoformat(), 'partial': partial,
        'metrics': metrics, **fin,
        'components': [{'id': c.get('id'), 'name': c.get('name'), 'layer': c.get('layer'), 'satisfies': c.get('satisfies')}
                       for c in o.get('components') or []],
        'needs_info': [n.get('question') for n in o.get('needs_info') or []],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', nargs='*', default=[])
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--skip-llm', action='store_true')
    ap.add_argument('--run-subdir', default=config.DEFAULT_RUN, help='generator-model folder under output_sample/ (default %(default)s)')
    ap.add_argument('--judge-subdir', default='', help='override the judge folder name (default eval_<EVAL_JUDGE_MODEL>)')
    args = ap.parse_args()

    only = {o.zfill(2) for o in args.only}
    cases = [(nn, p) for nn, p in io_utils.list_case_numbers() if not only or nn in only]
    judge_info = {'provider': None, 'model': None}
    if not args.skip_llm and llm_registry():
        from evals.judge_model import judge_description
        judge_info = judge_description()

    judge_dir = args.judge_subdir or ('eval_skip-llm' if args.skip_llm else config.judge_folder(judge_info.get('model')))
    res_dir = config.RESULTS_DIR / args.run_subdir / judge_dir
    res_dir.mkdir(parents=True, exist_ok=True)
    print(f'results -> {res_dir}')
    all_results = []
    for n, (nn, path) in enumerate(cases, 1):
        out_file = res_dir / f'eval_{nn}.json'
        if out_file.exists() and not args.force:
            print(f'[{n:02d}/{len(cases)}] case_{nn} skipped (exists)')
            all_results.append(json.loads(out_file.read_text(encoding='utf-8')))
            continue
        case = io_utils.load_case(nn, path, args.run_subdir)
        res = evaluate_case(case, args.skip_llm, judge_info)
        out_file.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding='utf-8')
        all_results.append(res)
        failed = [m['id'] for m in res['metrics'] if m['passed'] is False]
        errs = [m['id'] for m in res['metrics'] if m['error']]
        print(f"[{n:02d}/{len(cases)}] case_{nn} status={res['agent_status']} composite={res['composite']} grade={res['grade']} "
              f"failed={failed or '-'} errors={errs or '-'}")

    # combined file: every case on disk in this results dir (not just the ones run now)
    combined = [json.loads(p.read_text(encoding='utf-8')) for p in sorted(res_dir.glob('eval_[0-9]*.json'))]
    cfg = {'weights': config.WEIGHTS, 'thresholds': config.THRESHOLDS, 'hard_gates': config.HARD_GATES, 'grades': config.GRADES,
           'req_match_cutoff': config.REQ_MATCH_CUTOFF, 'redundancy_cutoff': config.REDUNDANCY_CUTOFF, 'judge': judge_info}
    (res_dir / 'eval_results.json').write_text(json.dumps({'config': cfg, 'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                                           'cases': combined}, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'\nSaved {len(combined)} case result(s) to {res_dir / "eval_results.json"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
