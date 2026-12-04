"""Stage 1: run the Logical BOM agent N times per case, in parallel, and save each agent JSON unmodified.

    python Evaluation/run_agent_multi.py --model claude-sonnet-5-5 --runs 5 --only 01 02 03 04 05 --workers 4

ABSOLUTE RULE: every case_NN/run_K.json is exactly the dict returned by logical_bom_agent.agent.generate_logical_bom(request),
saved as returned (never a raw LLM reply, never edited). The agent's own settings apply; nothing is overridden here.
"""
import argparse
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import run_agent_on_inputs as base                                         # noqa: E402  (reuse, not modified)
from logical_bom_agent.agent import generate_logical_bom                    # noqa: E402
from logical_bom_agent.tracing import get_trace                             # noqa: E402
from evals import config                                                    # noqa: E402

LOCK = threading.Lock()


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f'.{os.getpid()}.{threading.get_ident()}.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, path)


def tokens(trace_id):
    """(input_tokens, output_tokens, attempts_seen) summed over the agent's generate_llm spans; (None, None, None) if unreadable."""
    try:
        t = get_trace(trace_id) or {}
        spans = [s for s in t.get('spans', []) if s.get('name') == 'generate_llm']
        return (sum((s.get('data') or {}).get('input_tokens') or 0 for s in spans),
                sum((s.get('data') or {}).get('output_tokens') or 0 for s in spans), len(spans))
    except Exception:
        return None, None, None


def one_run(nn, path, k, cfg, ref_keys, out_dir):
    doc = json.loads(path.read_text(encoding='utf-8'))
    request = base.build_request(doc, cfg)
    started = datetime.now(timezone.utc).replace(microsecond=0)
    t0 = time.time()
    result, error, attempts = None, '', 0
    for attempts in range(1, base.MAX_ATTEMPTS + 1):
        try:
            result = generate_logical_bom(request)           # the agent, exactly as shipped
            code = result['errors'][0]['code'] if result.get('status') == 'ERROR' and result.get('errors') else ''
            if code in base.TRANSIENT:
                error, result = code + ': ' + result['errors'][0]['message'][:300], None
            else:
                error = ''
                break
        except Exception as exc:
            error, result = f'{type(exc).__name__}: {str(exc)[:300]}', None
        if attempts < base.MAX_ATTEMPTS:
            time.sleep(5 * attempts)
    secs = round(time.time() - t0, 1)
    entry = {'case_id': f'case_{nn}', 'run': k, 'input_file': path.name, 'output_file': '', 'agent_status': 'FAILED',
             'trace_id': None, 'provider': cfg['provider'], 'model': cfg['model'],
             'temperature': 'agent default: requested 0; gateway rejects it for this model, llm.py falls back to provider default',
             'reasoning': 'none (agent default)', 'max_tokens': 16000, 'schema_ok': None, 'kb_version': None,
             'prompt_version': None, 'attempts': attempts, 'duration_seconds': secs, 'input_tokens': None,
             'output_tokens': None, 'started_at': started.isoformat(), 'error': error}
    if result is not None:
        out_path = out_dir / f'case_{nn}' / f'run_{k}.json'
        atomic_write(out_path, json.dumps(result, indent=2, ensure_ascii=False))     # saved as returned
        it, ot, _ = tokens(result.get('trace_id'))
        entry.update(output_file=str(out_path.relative_to(base.ROOT)).replace(os.sep, '/'), agent_status=result.get('status'),
                     trace_id=result.get('trace_id'), schema_ok=(set(result) == set(ref_keys)) if ref_keys else None,
                     kb_version=(result.get('versions') or {}).get('kb'), prompt_version=(result.get('versions') or {}).get('prompt'),
                     input_tokens=it, output_tokens=ot)
    return entry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', nargs='*', default=[])
    ap.add_argument('--runs', type=int, default=config.RUNS_PER_CASE)
    ap.add_argument('--workers', type=int, default=config.WORKERS)
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--model', default='claude-sonnet-5-5')
    ap.add_argument('--out-subdir', default='')
    a = ap.parse_args()

    cfg = base.llm_config()
    cfg['model'] = a.model                       # only the model name differs from .env; temperature/reasoning are the agent's own
    out_dir = base.OUTPUT_DIR / (a.out_subdir or f'output_{base.safe_name(a.model)}_multirun')
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / 'run_manifest.json'
    ref_keys = list(json.loads(base.REFERENCE.read_text(encoding='utf-8'))) if base.REFERENCE.exists() else []
    only = {o.zfill(2) for o in a.only} or set(config.MULTI_RUN_CASES)
    files = [(m.group(1), p) for p in sorted(base.INPUT_DIR.glob('case_*.jsonld')) if (m := re.match(r'case_(\d+)_', p.name)) and m.group(1) in only]
    manifest = {f"{e['case_id']}/run_{e['run']}": e for e in (json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else [])}
    jobs = [(nn, p, k) for nn, p in files for k in range(1, a.runs + 1) if a.force or not (out_dir / f'case_{nn}' / f'run_{k}.json').exists()]
    print(f'model {a.model} | output -> {out_dir}\n{len(jobs)} job(s), {a.workers} worker(s) (of {len(files) * a.runs} total)')
    statuses, failed, t_all = Counter(), [], time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(one_run, nn, p, k, cfg, ref_keys, out_dir): (nn, k) for nn, p, k in jobs}
        for f in as_completed(futs):
            nn, k = futs[f]
            try:
                e = f.result()
            except Exception as exc:
                e = {'case_id': f'case_{nn}', 'run': k, 'agent_status': 'FAILED', 'error': f'{type(exc).__name__}: {exc}'}
            with LOCK:
                manifest[f"{e['case_id']}/run_{k}"] = e
                rows = sorted(manifest.values(), key=lambda r: (r['case_id'], r['run']))
                atomic_write(manifest_path, json.dumps(rows, indent=2, ensure_ascii=False))
                statuses[e['agent_status']] += 1
                if e['agent_status'] == 'FAILED':
                    failed.append(f'case_{nn}/run_{k}')
                print(f"case_{nn} run_{k}: {e['agent_status']}  {e.get('duration_seconds')}s  attempts={e.get('attempts')}"
                      f"  schema_ok={e.get('schema_ok')}  {e.get('error') or ''}", flush=True)
                if e.get('schema_ok') is False:
                    print('  WARNING: top-level keys differ from the reference sample (saved as returned)', flush=True)
    print('\nSummary:', dict(statuses) or 'nothing run', '| failed:', failed or 'none', f'| {time.time() - t_all:.0f}s total')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
