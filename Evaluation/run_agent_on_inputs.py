"""Feed each golden input (Evaluation/Input_sample/case_*.jsonld) to the Logical BOM agent and store its result.

    python Evaluation/run_agent_on_inputs.py                 all cases
    python Evaluation/run_agent_on_inputs.py --only 01 05    selected cases
    python Evaluation/run_agent_on_inputs.py --force         overwrite existing outputs
    python Evaluation/run_agent_on_inputs.py --out-subdir X  write into output_sample/X/ (default output_<model>)

Model, endpoint and key come from .env: AGENT_GEN_PROVIDER, AGENT_GEN_MODEL, AGENT_GEN_API_KEY, AGENT_GEN_ENDPOINT.

The agent does the work (logical_bom_agent.agent.generate_logical_bom); this script only calls it and saves the result.
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent            # .../Evaluation
PROJECT = ROOT.parent
sys.path.insert(0, str(PROJECT))

try:
    from dotenv import load_dotenv
    load_dotenv(PROJECT / '.env')
except ImportError:
    pass

from logical_bom_agent.agent import generate_logical_bom  # noqa: E402

INPUT_DIR = ROOT / 'Input_sample'
OUTPUT_DIR = ROOT / 'output_sample'
REFERENCE = OUTPUT_DIR / 'sample_logical_bom_output.json'
MAX_ATTEMPTS = 3
TRANSIENT = {'LLM_UNAVAILABLE', 'LLM_BAD_OUTPUT', 'INTERNAL'}   # worth retrying; never saved if they persist
GEN_ENV = {'provider': 'AGENT_GEN_PROVIDER', 'model': 'AGENT_GEN_MODEL', 'api_key': 'AGENT_GEN_API_KEY',
           'endpoint': 'AGENT_GEN_ENDPOINT'}   # all read from .env; nothing is hardcoded here


def llm_config():
    """The model that powers the agent for this run, read only from .env (AGENT_GEN_*)."""
    cfg = {k: (os.environ.get(v) or '').strip() for k, v in GEN_ENV.items()}
    missing = [GEN_ENV[k] for k in ('provider', 'model', 'api_key') if not cfg[k]]
    if missing:
        sys.exit('Missing in .env: ' + ', '.join(missing))
    cfg['endpoint'] = cfg['endpoint'] or None
    return cfg


def safe_name(model):
    return re.sub(r'[^A-Za-z0-9._-]+', '_', model)


def build_request(doc, cfg):
    req = doc['content']['requirements']
    return {
        'request_id': doc.get('request_id'),
        'requirements': {
            'functional': '\n'.join(i['text'] for i in req['functional']),
            'non_functional': '\n'.join(i['text'] for i in req['non_functional']),
        },
        'llm': cfg,
    }


def load_manifest(path):
    if path.exists():
        return {e['case_id']: e for e in json.loads(path.read_text(encoding='utf-8'))}
    return {}


def save_manifest(entries, path):
    rows = sorted(entries.values(), key=lambda e: e['case_id'])
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--only', nargs='*', default=[], help='case numbers, e.g. 01 05')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--out-subdir', default='', help='folder under output_sample/ (default: output_<AGENT_GEN_MODEL>)')
    args = ap.parse_args()

    cfg = llm_config()
    print('provider:', cfg['provider'], '| model:', cfg['model'])
    out_dir = OUTPUT_DIR / (args.out_subdir or 'output_' + safe_name(cfg['model']))
    print('output ->', out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / 'run_manifest.json'
    ref_keys = list(json.loads(REFERENCE.read_text(encoding='utf-8'))) if REFERENCE.exists() else []
    only = {o.zfill(2) for o in args.only}

    files = []
    for p in sorted(INPUT_DIR.glob('case_*.jsonld')):
        m = re.match(r'case_(\d+)_', p.name)
        if m and (not only or m.group(1) in only):
            files.append((m.group(1), p))

    manifest = load_manifest(manifest_path)
    statuses, failed = Counter(), []
    for n, (nn, path) in enumerate(files, 1):
        out_path = out_dir / f'output_{nn}.json'
        tag = f'[{n:02d}/{len(files)}] {path.name} -> {out_path.name}'
        if out_path.exists() and not args.force:
            print(tag, ' skipped (exists)')
            continue
        doc = json.loads(path.read_text(encoding='utf-8'))
        request = build_request(doc, cfg)
        started = datetime.now(timezone.utc).replace(microsecond=0)
        t0 = time.time()
        result, error, attempts = None, '', 0
        for attempts in range(1, MAX_ATTEMPTS + 1):
            try:
                result = generate_logical_bom(request)
                code = result['errors'][0]['code'] if result.get('status') == 'ERROR' and result.get('errors') else ''
                if code in TRANSIENT:
                    error = code + ': ' + result['errors'][0]['message'][:300]
                    result = None
                else:
                    error = ''
                    break
            except Exception as exc:
                error, result = f'{type(exc).__name__}: {str(exc)[:300]}', None
            if attempts < MAX_ATTEMPTS:
                time.sleep(5 * attempts)
        secs = round(time.time() - t0, 1)
        entry = {'case_id': f'case_{nn}', 'input_file': path.name, 'output_file': '', 'agent_status': 'FAILED',
                 'trace_id': None, 'provider': cfg['provider'], 'model': cfg['model'],
                 'started_at': started.isoformat(), 'duration_seconds': secs, 'attempts': attempts, 'error': error}
        if result is None:
            failed.append(f'case_{nn}')
            statuses['FAILED'] += 1
            print(tag, ' FAILED', error)
        else:
            out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
            entry.update(output_file=str(out_path.relative_to(ROOT)).replace(os.sep, '/'),
                         agent_status=result.get('status'), trace_id=result.get('trace_id'))
            statuses[result.get('status')] += 1
            if ref_keys and list(result) != ref_keys:
                print('  WARNING: top-level keys differ from the reference sample:', sorted(set(result) ^ set(ref_keys)))
            print(tag, f"  status={result.get('status')}  {secs:.0f}s")
        manifest[entry['case_id']] = entry
        save_manifest(manifest, manifest_path)

    print('\nSummary:', dict(statuses) or 'nothing run')
    print('Failed:', failed or 'none')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
