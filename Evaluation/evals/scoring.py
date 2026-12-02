"""Composite score, hard gates and grade. All numbers come from config.py."""
from . import config


def _mean(vals):
    return sum(vals) / len(vals) if vals else None


def group_scores(metrics):
    """Mean score per group (D, F, J, V) over metrics that have a score."""
    groups = {}
    for m in metrics:
        if m.get('score') is not None:
            groups.setdefault(m['id'][0], []).append(m['score'])
    return {g: _mean(v) for g, v in groups.items()}


def composite(metrics):
    """Weighted mean of the groups that have scores; weights are renormalised over the groups present.
    Errored or N/A metrics are excluded. Returns (composite or None, partial_groups_missing[])."""
    gs = group_scores(metrics)
    present = {g: s for g, s in gs.items() if g in config.WEIGHTS}
    if not present:
        return None, list(config.WEIGHTS)
    wsum = sum(config.WEIGHTS[g] for g in present)
    comp = sum(config.WEIGHTS[g] * s for g, s in present.items()) / wsum
    return round(comp, 4), [g for g in config.WEIGHTS if g not in present]


def grade_for(comp):
    if comp is None:
        return None
    for g, cut in config.GRADES:
        if comp >= cut:
            return g
    return config.GRADES[-1][0]


def hard_fail(metrics):
    return [m['id'] for m in metrics if m['id'] in config.HARD_GATES and m.get('score') is not None and m['score'] < config.THRESHOLDS[m['id']]]


def finalize(metrics):
    comp, missing = composite(metrics)
    hf = hard_fail(metrics)
    return {'composite': comp, 'grade': 'FAIL' if hf else grade_for(comp), 'hard_fail': hf,
            'group_scores': {k: (round(v, 4) if v is not None else None) for k, v in group_scores(metrics).items()},
            'missing_groups': missing}
