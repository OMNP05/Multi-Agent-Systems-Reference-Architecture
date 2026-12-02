import hashlib, json, re, sys, uuid
from datetime import datetime, timezone
from pathlib import Path

import anthropic

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / '.env')
except ImportError:
    pass

NL = chr(10)
ROOT = Path(__file__).resolve().parent  # BOM_LOGICAL_AGENT/Evaluation
SAMPLE_PATH = ROOT / 'Input_sample' / 'samaple_0.jsonld'
OUTPUT_DIR = ROOT / 'Input_sample'
SCENARIOS_PATH = ROOT / 'scenarios.json'
PROMPT_PATH = ROOT / 'prompts' / 'prompt2_single_case.txt'
MODEL = 'claude-sonnet-5-5'
MAX_ATTEMPTS = 3
MIN_FR, MIN_NFR = 8, 6

TOP_KEYS = ['@context', '@type', '@id', 'schema_version', 'agent', 'request_id',
            'version', 'status', 'created_at', 'inputs_digest', 'depends_on',
            'cloud_provider', 'region', 'environments', 'validation', 'content']
REQ_KEYS = ['summary', 'functional', 'non_functional', 'constraints',
            'dependencies', 'assumptions']
FORBIDDEN = ['missing_info', 'clarification_questions', 'contradictions']
HEDGES = re.compile(r'(TBD|TBC|to be decided|to be determined|not specified|unspecified|unknown)', re.I)
ID_PATTERN = re.compile(r'(FR|NFR|C|D|A)-[0-9]+')


def slug(text):
    return re.sub(r'[^a-z0-9]+', '_', text.lower()).strip('_')


def out_name(sc):
    return sc['case_id'] + '_' + sc['scale_tier'] + '_' + slug(sc['industry']) + '.jsonld'


def call_claude(client, prompt):
    msg = client.messages.create(
        model=MODEL, max_tokens=16000,
        messages=[{'role': 'user', 'content': prompt}],
    )
    return ''.join(b.text for b in msg.content if b.type == 'text')


def extract_json(text):
    start, end = text.find('{'), text.rfind('}')
    if start == -1 or end == -1:
        raise ValueError('no JSON object in response')
    return json.loads(text[start:end + 1])


def validate(doc, sc):
    errs = [('missing top-level key ' + k) for k in TOP_KEYS if k not in doc]
    content = doc.get('content', {})
    req = content.get('requirements')
    if req is None:
        return errs + ['missing content.requirements']
    if 'flow' in content:
        errs.append('content.flow must not exist')
    errs += [(k + ' must not exist') for k in FORBIDDEN if k in req]
    errs += [('missing requirements.' + k) for k in REQ_KEYS if k not in req]
    if errs:
        return errs
    for k in ('cloud_provider', 'region', 'environments'):
        if doc.get(k) != sc[k]:
            errs.append(k + ' must equal the scenario value')
    if len(req['functional']) < MIN_FR:
        errs.append('need at least ' + str(MIN_FR) + ' functional requirements')
    if len(req['non_functional']) < MIN_NFR:
        errs.append('need at least ' + str(MIN_NFR) + ' non-functional requirements')
    assumption_ids = [a.get('id') for a in req['assumptions']]
    ids = list(assumption_ids)
    for group in ('functional', 'non_functional', 'constraints', 'dependencies'):
        for item in req[group]:
            ids.append(item.get('id', ''))
            if item.get('priority') not in ('must', 'should', 'could'):
                errs.append(str(item.get('id')) + ': priority must be must, should or could')
            src = item.get('source', {})
            if src.get('kind') == 'assumption':
                if src.get('ref') not in assumption_ids:
                    errs.append(str(item.get('id')) + ': assumption ref does not exist')
            elif not src.get('quote'):
                errs.append(str(item.get('id')) + ': source quote is empty')
    if len(ids) != len(set(ids)):
        errs.append('duplicate IDs')
    errs += [('bad id format ' + str(i)) for i in ids if not ID_PATTERN.fullmatch(str(i))]
    if HEDGES.search(json.dumps(req)):
        errs.append('contains unspecified, TBD or hedging wording')
    return errs


def finalize(doc):
    rid = uuid.uuid4().hex
    doc['@id'] = 'urn:run:' + rid + ':requirements-and-flow'
    doc['request_id'] = rid
    doc['created_at'] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    canon = json.dumps(doc['content'], sort_keys=True, separators=(',', ':'))
    doc['inputs_digest'] = 'sha256:' + hashlib.sha256(canon.encode('utf-8')).hexdigest()
    return doc


def main():
    sample = SAMPLE_PATH.read_text(encoding='utf-8')
    template = PROMPT_PATH.read_text(encoding='utf-8')
    scenarios = json.loads(SCENARIOS_PATH.read_text(encoding='utf-8'))
    only = set(sys.argv[1:])  # optional: python generate_inputs.py case_05
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    failed = []
    for sc in scenarios:
        cid = sc['case_id']
        if only and cid not in only:
            continue
        if list(OUTPUT_DIR.glob(cid + '_*.jsonld')):
            print(cid, 'already exists, skipped')
            continue
        base = (template.replace('{{SAMPLE_JSON}}', sample)
                        .replace('{{SCENARIO_JSON}}', json.dumps(sc, indent=2)))
        errors, doc = [], None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            prompt = base
            if errors:
                prompt += (NL + NL + 'Your previous attempt failed these checks. '
                           'Output the full corrected file only:' + NL + '- '
                           + (NL + '- ').join(errors))
            try:
                doc = extract_json(call_claude(client, prompt))
                errors = validate(doc, sc)
            except Exception as exc:
                errors = ['could not produce valid JSON: ' + str(exc)]
            if not errors:
                break
            print(cid, 'attempt', attempt, 'failed:', errors)
        if errors:
            failed.append(cid)
            continue
        path = OUTPUT_DIR / out_name(sc)
        path.write_text(json.dumps(finalize(doc), indent=2, ensure_ascii=False), encoding='utf-8')
        print(cid, 'saved', path.name)
    print('failed:', failed or 'none')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
