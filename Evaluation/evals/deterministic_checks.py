"""D1 to D13: rule-based checks. Standard library only; independent of the agent's guardrail code (needed for D12).

Every check takes a Case and returns a result dict (see make_result). score None = not applicable / not scored.
"""
import difflib
import json
import re
from . import config
from .kb_loader import norm

NAMES = {
    'D1': 'Schema validity', 'D2': 'Evidence verification', 'D3': 'KB membership', 'D4': 'Requirement linkage',
    'D5': 'Coverage', 'D6': 'Requirement fidelity', 'D7': 'Vendor neutrality', 'D8': 'Unsupported numbers',
    'D9': 'Dependency closure', 'D10': 'Redundancy', 'D11': 'Status expectation', 'D12': 'Guardrail agreement',
    'D13': 'Operational (info only)',
}


def make_result(mid, score, reason='', details=None, name=None, error=''):
    thr = config.THRESHOLDS.get(mid)
    if score is not None:
        score = round(max(0.0, min(1.0, float(score))), 4)
    return {'id': mid, 'name': name or NAMES.get(mid, mid), 'type': 'deterministic', 'score': score,
            'threshold': thr, 'passed': (score >= thr) if (score is not None and thr is not None) else None,
            'gate': mid in config.HARD_GATES, 'reason': reason, 'details': details if details is not None else {},
            'error': error}


# ---------------------------------------------------------------- helpers
def _lists(case):
    o = case.output or {}
    comps = [c for c in o.get('components') or [] if isinstance(c, dict)]
    reqs = [r for r in o.get('requirements') or [] if isinstance(r, dict)]
    return o, comps, reqs


def _na(mid, why):
    return make_result(mid, None, why)


def _ev_violations(case):
    """(checked, bad[]) for evidence items of all components."""
    _, comps, _ = _lists(case)
    total, bad = 0, []
    for c in comps:
        evs = c.get('evidence') or []
        if not evs:
            total += 1
            bad.append({'component': c.get('id'), 'problem': 'no evidence'})
        for e in evs:
            total += 1
            eid, quote = (e or {}).get('id', ''), (e or {}).get('quote', '')
            line = case.kb.line(eid)
            if line is None:
                bad.append({'component': c.get('id'), 'evidence': eid, 'problem': 'evidence id does not resolve to a KB line'})
            elif not quote or norm(quote) not in norm(line):
                bad.append({'component': c.get('id'), 'evidence': eid, 'quote': quote, 'problem': 'quote not found on cited line'})
            elif (e.get('source') or '')[:2] != eid[:2]:
                bad.append({'component': c.get('id'), 'evidence': eid, 'source': e.get('source'), 'problem': 'source file does not match id prefix'})
    return total, bad


def _kb_violations(case):
    _, comps, _ = _lists(case)
    o = case.output
    catalog = {c.get('id'): c for c in o.get('catalog') or [] if isinstance(c, dict)}
    bad = []
    for c in comps:
        cat = catalog.get(c.get('id'))
        if not cat:
            bad.append({'component': c.get('id'), 'problem': 'id not in output catalog'})
            continue
        ev = cat.get('evidence') or {}
        line = case.kb.line(ev.get('id', ''))
        if line is None or not case.kb.names_component(cat.get('name', ''), ev.get('id', '')):
            bad.append({'component': c.get('id'), 'problem': 'catalog entry not backed by a KB line naming the component',
                        'catalog_evidence': ev.get('id')})
    return len(comps), bad


def _required_targets(case):
    """Component ids that a selected component 'requires' (these may legitimately serve no requirement)."""
    o, comps, _ = _lists(case)
    sel = {c.get('id') for c in comps}
    return {r.get('object') for r in o.get('dependency_rules') or [] if r.get('kind') == 'requires' and r.get('subject') in sel}


def _link_component_violations(case):
    o, comps, reqs = _lists(case)
    ids, exempt, bad = {r.get('id') for r in reqs}, _required_targets(case), []
    for c in comps:
        sat = c.get('satisfies') or []
        if not sat and c.get('id') not in exempt:
            bad.append({'component': c.get('id'), 'problem': 'satisfies is empty and no selected component requires it'})
        unknown = [s for s in sat if s not in ids]
        if unknown:
            bad.append({'component': c.get('id'), 'problem': 'satisfies unknown requirement id(s)', 'ids': unknown})
    return len(comps), bad


def _uncovered_requirements(case):
    """Requirements with disposition 'covered' that no component satisfies."""
    _, comps, reqs = _lists(case)
    served = {s for c in comps for s in c.get('satisfies') or []}
    covered = [r for r in reqs if r.get('disposition') == 'covered']
    return len(covered), [r.get('id') for r in covered if r.get('id') not in served]


def _coverage_gap(case):
    """Requirements that are neither served by a component, nor flagged unaddressed/deferred (G11 equivalent)."""
    o, comps, reqs = _lists(case)
    served = {s for c in comps for s in c.get('satisfies') or []}
    flagged = {u.get('id') if isinstance(u, dict) else u for u in o.get('unaddressed_requirements') or []}
    flagged |= {r.get('id') for r in reqs if r.get('disposition') in ('unaddressed', 'deferred_sizing')}
    return [r.get('id') for r in reqs if r.get('id') not in served and r.get('id') not in flagged]


def _dep_violations(case):
    """(items checked, blocking[], warnings[]) for depends_on targets and dependency_rules."""
    o, comps, _ = _lists(case)
    sel = {c.get('id') for c in comps}
    rejected = {r.get('id') for r in o.get('rejected_components') or [] if isinstance(r, dict)}
    items, blocking, warning = 0, [], []
    for c in comps:
        for d in c.get('depends_on') or []:
            items += 1
            tid, kind = (d.get('id'), d.get('kind')) if isinstance(d, dict) else (d, 'requires')
            if tid not in sel:
                rec = {'component': c.get('id'), 'depends_on': tid, 'kind': kind, 'rejected_with_reason': tid in rejected}
                if kind == 'requires':
                    blocking.append(rec)
                elif tid not in rejected:        # a 'recommends' target rejected with a reason is a handled choice
                    warning.append(rec)
    for r in o.get('dependency_rules') or []:
        if r.get('subject') in sel:
            items += 1
            if r.get('object') not in sel:
                rec = {'rule': f"{r.get('subject')} -> {r.get('object')}", 'kind': r.get('kind'), 'rejected_with_reason': r.get('object') in rejected}
                if r.get('kind') == 'requires':
                    blocking.append(rec)
                elif r.get('object') not in rejected:
                    warning.append(rec)
    return items, blocking, warning


def _duplicate_names(case):
    _, comps, _ = _lists(case)
    seen, dup = {}, []
    for c in comps:
        k = norm(c.get('name', '')).lower()
        if k in seen:
            dup.append({'name': c.get('name'), 'ids': [seen[k], c.get('id')]})
        seen[k] = c.get('id')
    return dup


def _tokens(s):
    return set(re.findall(r'[a-z0-9]{3,}', (s or '').lower()))


def similarity(a, b):
    a, b = norm(a).lower(), norm(b).lower()
    if not a or not b:
        return 0.0
    ratio = difflib.SequenceMatcher(None, a, b).ratio()
    ta, tb = _tokens(a), _tokens(b)
    jac = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    return max(ratio, jac)


_NUM = re.compile(r'(?<![A-Za-z0-9_\-.])\d+(?:,\d{3})*(?:\.\d+)?(?![A-Za-z0-9_\-])')


def numbers(text):
    out = set()
    for m in _NUM.findall(text or ''):
        try:
            out.add(float(m.replace(',', '')))
        except ValueError:
            pass
    return out


def _vendor_regexes():
    terms = []
    for ln in config.VENDOR_TERMS.read_text(encoding='utf-8').splitlines():
        ln = ln.strip()
        if ln and not ln.startswith('#'):
            terms.append(ln)
    terms.sort(key=len, reverse=True)
    return [(t, re.compile(r'(?<![A-Za-z0-9])' + re.escape(t) + r'(?![A-Za-z0-9])', re.I)) for t in terms]


# ---------------------------------------------------------------- checks
def d1(case):
    o = case.output
    if o is None:
        return make_result('D1', 0.0, 'output missing or unreadable: ' + case.load_error, {'problem': case.load_error})
    problems = []
    for k, types in config.TOP_LEVEL_KEYS.items():
        if k not in o:
            problems.append(f'missing key {k}')
        elif not isinstance(o[k], types):
            problems.append(f'key {k} has type {type(o[k]).__name__}')
    if o.get('status') not in config.ALLOWED_STATUS:
        problems.append(f"status {o.get('status')!r} not allowed")
    _, comps, _ = _lists(case)
    bad_layers = [{'component': c.get('id'), 'layer': c.get('layer')} for c in comps if not case.kb.valid_layer(c.get('layer'))]
    if bad_layers:
        problems.append(f'{len(bad_layers)} component(s) with invalid layer')
    extra = sorted(set(o) - set(config.TOP_LEVEL_KEYS))
    return make_result('D1', 0.0 if problems else 1.0, '; '.join(problems) or f"all {len(config.TOP_LEVEL_KEYS)} keys valid, status {o['status']}, layers valid",
                       {'problems': problems, 'invalid_layers': bad_layers, 'extra_keys': extra})


def d2(case):
    total, bad = _ev_violations(case)
    if total == 0:
        return _na('D2', 'no evidence items to verify (no components)')
    return make_result('D2', (total - len(bad)) / total, f'{total - len(bad)}/{total} evidence items verified against KB lines',
                       {'checked': total, 'bad': bad})


def d3(case):
    total, bad = _kb_violations(case)
    if total == 0:
        return _na('D3', 'no components')
    return make_result('D3', (total - len(bad)) / total, f'{total - len(bad)}/{total} components found in catalog and KB', {'bad': bad})


def d4(case):
    n_c, bad_c = _link_component_violations(case)
    n_r, unc = _uncovered_requirements(case)
    total = n_c + n_r
    if total == 0:
        return _na('D4', 'no components and no covered requirements')
    bad = len(bad_c) + len(unc)
    return make_result('D4', (total - bad) / total,
                       f'{n_c - len(bad_c)}/{n_c} components linked to valid requirements; {n_r - len(unc)}/{n_r} covered requirements have a component',
                       {'component_problems': bad_c, 'covered_but_unserved_requirements': unc})


def d5(case):
    o, _, reqs = _lists(case)
    if not reqs:
        return make_result('D5', 0.0, 'output has no requirements', {'total': 0})
    cnt = {}
    for r in reqs:
        cnt[r.get('disposition')] = cnt.get(r.get('disposition'), 0) + 1
    covered = cnt.get('covered', 0)
    unaddr = o.get('unaddressed_requirements') or []
    return make_result('D5', covered / len(reqs), f'{covered}/{len(reqs)} requirements covered; unaddressed list has {len(unaddr)}',
                       {'dispositions': cnt, 'unaddressed_requirements': unaddr,
                        'not_covered': [{'id': r.get('id'), 'disposition': r.get('disposition')} for r in reqs if r.get('disposition') != 'covered']})


def d6(case):
    if not case.input:
        return _na('D6', 'input unreadable')
    rb = case.req_block
    expected = [(x['id'], x['text']) for x in (rb.get('functional') or []) + (rb.get('non_functional') or [])]
    other = [(x['id'], x['text']) for k in ('constraints', 'dependencies') for x in rb.get(k) or []]
    _, _, reqs = _lists(case)
    texts = [r.get('text', '') for r in reqs]
    dropped, best_map = [], {}
    for eid, et in expected:
        best = max(((similarity(et, t), r.get('id')) for t, r in zip(texts, reqs)), default=(0.0, None))
        if best[0] >= config.REQ_MATCH_CUTOFF:
            best_map[eid] = best
        else:
            dropped.append({'id': eid, 'text': et, 'best_similarity': round(best[0], 2)})
    all_in = expected + other
    invented = []
    for r in reqs:
        if not any(similarity(it, r.get('text', '')) >= config.REQ_MATCH_CUTOFF for _, it in all_in):
            invented.append({'id': r.get('id'), 'text': r.get('text')})
    n = len(expected)
    return make_result('D6', (n - len(dropped)) / n if n else None,
                       f'{n - len(dropped)}/{n} input FR/NFR found in output; {len(invented)} output requirement(s) with no input counterpart',
                       {'expected': n, 'dropped': dropped, 'invented': invented})


def d7(case):
    _, comps, _ = _lists(case)
    if not comps:
        return _na('D7', 'no components to scan')
    rx, found = _vendor_regexes(), []
    for c in comps:
        for field in ('name', 'purpose', 'justification'):
            for t, r in rx:
                if r.search(c.get(field) or ''):
                    found.append({'component': c.get('id'), 'field': field, 'term': t})
        for i, s in enumerate(c.get('constraints_assumptions') or []):
            for t, r in rx:
                if r.search(s or ''):
                    found.append({'component': c.get('id'), 'field': f'constraints_assumptions[{i}]', 'term': t})
    return make_result('D7', 0.0 if found else 1.0, f'{len(found)} vendor term hit(s)' if found else 'no vendor or product names found', {'hits': found})


def d8(case):
    _, comps, _ = _lists(case)
    if not comps:
        return _na('D8', 'no components')
    corpus = json.dumps((case.input or {}).get('content', {}), ensure_ascii=False) + ' ' + json.dumps(case.scenario, ensure_ascii=False)
    allowed = numbers(corpus)
    total, bad = 0, []
    for c in comps:
        ev_nums = numbers(' '.join((e or {}).get('quote', '') for e in c.get('evidence') or []))
        for field in ('purpose', 'justification'):
            for m in _NUM.findall(c.get(field) or ''):
                v = float(m.replace(',', ''))
                total += 1
                if v not in allowed and v not in ev_nums:
                    bad.append({'component': c.get('id'), 'field': field, 'number': m})
    if total == 0:
        return make_result('D8', 1.0, 'no numbers used in purpose or justification', {'numbers_checked': 0})
    return make_result('D8', 1 - len(bad) / total, f'{len(bad)} of {total} numbers not found in input or evidence', {'numbers_checked': total, 'unsupported': bad})


def d9(case):
    _, comps, _ = _lists(case)
    if not comps:
        return _na('D9', 'no components')
    items, blocking, warning = _dep_violations(case)
    bad = len(blocking) + len(warning)
    if items == 0:
        return make_result('D9', 1.0, 'no dependencies to check', {})
    return make_result('D9', (items - bad) / items, f'{items - bad}/{items} dependency items closed', {'blocking': blocking, 'recommended_but_missing': warning})


def d10(case):
    _, comps, _ = _lists(case)
    if len(comps) < 2:
        return _na('D10', 'fewer than 2 components')
    dups = _duplicate_names(case)
    pairs, flagged = 0, []
    for i in range(len(comps)):
        for j in range(i + 1, len(comps)):
            a, b = comps[i], comps[j]
            if a.get('layer') != b.get('layer'):
                continue
            pairs += 1
            s = similarity(a.get('purpose', ''), b.get('purpose', ''))
            if s >= config.REDUNDANCY_CUTOFF:
                flagged.append({'a': a.get('id'), 'b': b.get('id'), 'similarity': round(s, 2)})
    n_flag = len(flagged) + len(dups)
    score = 1 - n_flag / pairs if pairs else (0.0 if dups else 1.0)
    return make_result('D10', score, f'{len(dups)} duplicate name(s), {len(flagged)} near-identical same-layer pair(s) out of {pairs}',
                       {'duplicate_names': dups, 'similar_pairs': flagged, 'same_layer_pairs': pairs})


def d11(case):
    st = (case.output or {}).get('status')
    if st is None:
        return make_result('D11', 0.0, 'no status in output')
    return make_result('D11', config.STATUS_SCORE.get(st, 0.0), f'status {st}; inputs are complete so ACCEPTED is expected', {'status': st})


def d12(case):
    o = case.output or {}
    gs = o.get('guardrail_summary') or {}
    _, bad_ev = _ev_violations(case)
    _, bad_kb = _kb_violations(case)
    _, bad_link = _link_component_violations(case)
    gap = _coverage_gap(case)
    _, blocking, warning = _dep_violations(case)
    dups = _duplicate_names(case)

    def state(blk, wrn=()):
        return 'fail' if blk else ('warn' if wrn else 'pass')
    mine = {'D2': state(bad_ev), 'D3': state(bad_kb), 'D4': state(bad_link), 'D5': state(gap),
            'D9': state(blocking, warning), 'D10': state(dups)}
    rows, agree = [], 0
    for mid, gkey in config.GUARDRAIL_MAP.items():
        theirs = gs.get(gkey)
        if theirs is None:
            continue
        ok = theirs == mine[mid]
        agree += ok
        rows.append({'check': mid, 'guardrail': gkey, 'agent_says': theirs, 'independent_says': mine[mid], 'agree': ok})
    if not rows:
        return _na('D12', 'agent produced no guardrail_summary to compare')
    return make_result('D12', agree / len(rows), f'{agree}/{len(rows)} guardrail verdicts reproduced independently', {'comparison': rows})


def d13(case):
    o = case.output or {}
    m = case.manifest or {}
    info = {'duration_seconds': m.get('duration_seconds'), 'attempts': m.get('attempts'),
            'retries_in_output': (o.get('summary') or {}).get('retries'), 'components': len(o.get('components') or []),
            'rejected_components': len(o.get('rejected_components') or []), 'agent_model': m.get('model'),
            'trace_id': o.get('trace_id') or m.get('trace_id'), 'http_status': m.get('http_status'),
            'kb_version': (o.get('versions') or {}).get('kb'), 'prompt_version': (o.get('versions') or {}).get('prompt')}
    d = info['duration_seconds']
    info['likely_gateway_cached'] = bool(d is not None and d < config.CACHED_SECONDS)
    return make_result('D13', None, f"{d}s, {info['attempts']} attempt(s), {info['components']} components"
                       + (' (fast: likely served from the gateway cache)' if info['likely_gateway_cached'] else ''), info)


REGISTRY = [('D1', d1), ('D2', d2), ('D3', d3), ('D4', d4), ('D5', d5), ('D6', d6), ('D7', d7), ('D8', d8),
            ('D9', d9), ('D10', d10), ('D11', d11), ('D12', d12), ('D13', d13)]
