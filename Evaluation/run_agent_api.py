"""Generate one output per input by calling the running Logical BOM agent over HTTP (POST /v1/logical-bom).

    uvicorn app:app --port 8000                      (in the project folder, leave it running)
    python Evaluation/run_agent_api.py               all 32 cases, 1 run each
    python Evaluation/run_agent_api.py --only 01 05  selected cases
    python Evaluation/run_agent_api.py --force       overwrite existing outputs

The model is NEVER called from here: each input goes to the agent's own API and the agent's JSON response is saved exactly as
returned, in the schema of Evaluation/output_sample/sample_output.json:

    Evaluation/output_sample/case_NN_<tier>_<industry>/output_NN.json
    Evaluation/output_sample/run_manifest.json
"""
import argparse
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
INPUT_DIR, OUTPUT_DIR = ROOT / 'Input_sample', ROOT / 'output_sample'
SAMPLE = OUTPUT_DIR / 'sample_output.json'
MAX_ATTEMPTS, TIMEOUT = 3, 900
LOCK = threading.Lock()
try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT / '.env')
except ImportError:
    pass


def shape(o, depth=0):
    """Set of key paths of a JSON value; list items are merged, so it compares schema, not content."""
    out = set()
    if isinstance(o, dict):
        for k, v in o.items():
            out.add(k)
            if k not in ('guardrail_results', 'guardrail_summary') and depth < 3:
                out |= {f'{k}.{s}' for s in shape(v, depth + 1)}
    elif isinstance(o, list):
        for x in o:
            out |= shape(x, depth)
    return out


def schema_report(result, ref):
    top_ok = list(result) == list(ref)
    # nested keys: every key the sample shows must exist in the output wherever the output has that list non-empty
    miss = sorted(k for k in shape(ref) if k.split('.')[0] in result and result.get(k.split('.')[0]) not in ([], {}, None)
                  and k not in shape(result))
    return {'top_level_keys_match': top_ok, 'missing_nested_keys': miss[:10]}


def request_body(doc):
    req = doc['content']['requirements']
    llm = {'provider': os.environ['AGENT_GEN_PROVIDER'], 'model': MODEL, 'api_key': os.environ['AGENT_GEN_API_KEY'],
           'endpoint': os.environ.get('AGENT_GEN_ENDPOINT') or None}
    return {'request_id': doc.get('request_id'),
            'requirements': {'functional': '\n'.join(i['text'] for i in req['functional']),
                             'non_functional': '\n'.join(i['text'] for i in req['non_functional'])},
            'llm': llm}


def post(url, body):
    data = json.dumps(body).encode('utf-8')
    rq = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(rq, timeout=TIMEOUT) as r:
            return r.status, json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8'))
        except Exception:
            return e.code, None


def one(nn, path, ref, url):
    doc = json.loads(path.read_text(encoding='utf-8'))
    body = request_body(doc)
    t0, started = time.time(), datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    status, result, err = None, None, ''
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            status, result = post(url, body)
            code = ((result or {}).get('errors') or [{}])[0].get('code') if (result or {}).get('status') == 'ERROR' else ''
            if status in (502, 500) or code in ('LLM_UNAVAILABLE', 'LLM_BAD_OUTPUT', 'INTERNAL'):
                err, result = f'HTTP {status} {code}', None          # transient: retry, never save
            else:
                err = ''
                break
        except Exception as e:
            err, result = f'{type(e).__name__}: {str(e)[:200]}', None
        if attempt < MAX_ATTEMPTS:
            time.sleep(5 * attempt)
    secs = round(time.time() - t0, 1)
    entry = {'case_id': f'case_{nn}', 'input_file': path.name, 'output_file': '', 'http_status': status, 'agent_status': 'FAILED',
             'trace_id': None, 'model': MODEL, 'attempts': attempt, 'duration_seconds': secs, 'started_at': started, 'error': err,
             'schema': None, 'kb_version': None, 'prompt_version': None}
    if result is not None:
        d = OUTPUT_DIR / path.stem
        d.mkdir(parents=True, exist_ok=True)
        out = d / f'output_{nn}.json'
        tmp = out.with_suffix('.tmp')
        tmp.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')   # exactly what the agent returned
        os.replace(tmp, out)
        entry.update(output_file=str(out.relative_to(ROOT)).replace(os.sep, '/'), agent_status=result.get('status'),
                     trace_id=result.get('trace_id'), schema=schema_report(result, ref),
                     kb_version=(result.get('versions') or {}).get('kb'), prompt_version=(result.get('versions') or {}).get('prompt'))
    return entry


def main():
    global MODEL
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', nargs='*', default=[])
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--model', default='claude-sonnet-5-5')
    ap.add_argument('--url', default='http://localhost:8000/v1/logical-bom')
    a = ap.parse_args()
    MODEL = a.model
    ref = json.loads(SAMPLE.read_text(encoding='utf-8'))
    try:
        urllib.request.urlopen(a.url.rsplit('/v1/', 1)[0] + '/healthz', timeout=10).read()
    except Exception as e:
        sys.exit(f'Agent server not reachable ({e}). Start it first:  uvicorn app:app --port 8000')
    only = {o.zfill(2) for o in a.only}
    files = [(m.group(1), p) for p in sorted(INPUT_DIR.glob('case_*.jsonld')) if (m := re.match(r'case_(\d+)_', p.name)) and (not only or m.group(1) in only)]
    mpath = OUTPUT_DIR / 'run_manifest.json'
    manifest = {e['case_id']: e for e in (json.loads(mpath.read_text(encoding='utf-8')) if mpath.exists() else [])}
    todo = [(nn, p) for nn, p in files if a.force or not (OUTPUT_DIR / p.stem / f'output_{nn}.json').exists()]
    print(f'agent API {a.url} | model {MODEL} | {len(todo)} to run of {len(files)} | {a.workers} worker(s)', flush=True)
    st, failed, t_all = Counter(), [], time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(one, nn, p, ref, a.url): nn for nn, p in todo}
        for f in as_completed(futs):
            nn = futs[f]
            try:
                e = f.result()
            except Exception as exc:
                e = {'case_id': f'case_{nn}', 'agent_status': 'FAILED', 'error': f'{type(exc).__name__}: {exc}'}
            with LOCK:
                manifest[e['case_id']] = e
                rows = sorted(manifest.values(), key=lambda r: r['case_id'])
                tmp = mpath.with_suffix('.tmp')
                tmp.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding='utf-8')
                os.replace(tmp, mpath)
                st[e['agent_status']] += 1
                if e['agent_status'] == 'FAILED':
                    failed.append(e['case_id'])
                s = e.get('schema') or {}
                print(f"{e['case_id']}: {e['agent_status']}  {e.get('duration_seconds')}s  http={e.get('http_status')}  "
                      f"top_keys_match={s.get('top_level_keys_match')}  missing={s.get('missing_nested_keys') or '-'}  {e.get('error') or ''}", flush=True)
    print('\nSummary:', dict(st) or 'nothing run', '| failed:', failed or 'none', f'| {time.time() - t_all:.0f}s', flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
