"""Stage 0 preflight. Read-only: 2 tiny calls (+ a 4-way parallel check). Never prints keys.

    python Evaluation/probe_models.py [--model claude-sonnet-5-5]

Generator: does the gateway accept the agent's own settings (temperature 0, via logical_bom_agent.llm._chat_model) WITHOUT the
silent fallback that llm.py has?   Judge: does it accept temperature 0 + reasoning effort high, and which parameter carries it?
"""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT.parent / '.env')
except ImportError:
    pass


def short(e):
    return f'{type(e).__name__}: {str(e)[:300]}'


def probe_generator(model):
    from logical_bom_agent.llm import _chat_model
    from langchain_core.messages import HumanMessage
    cfg = {'provider': os.environ.get('AGENT_GEN_PROVIDER'), 'model': model, 'api_key': os.environ.get('AGENT_GEN_API_KEY'),
           'endpoint': os.environ.get('AGENT_GEN_ENDPOINT') or None}
    out = {'provider': cfg['provider'], 'model': model, 'asked': 'temperature=0 (agent default), no reasoning'}
    try:
        msg = _chat_model(cfg, use_temp=True).invoke([HumanMessage(content='Reply with the single word: ok')])   # no fallback here
        out.update(accepted=True, reply=str(msg.content)[:40])
    except Exception as e:
        out.update(accepted=False, error=short(e))
    return out


def probe_judge():
    from openai import OpenAI
    model, ep = os.environ.get('EVAL_JUDGE_MODEL'), os.environ.get('EVAL_JUDGE_ENDPOINT') or None
    c = OpenAI(api_key=os.environ.get('EVAL_JUDGE_API_KEY'), timeout=120, **({'base_url': ep} if ep else {}))
    base = {'model': model, 'messages': [{'role': 'user', 'content': 'Reply with the single word: ok'}]}
    tries = [('temperature=0 + reasoning_effort=high', {'temperature': 0, 'reasoning_effort': 'high'}),
             ('reasoning_effort=high only', {'reasoning_effort': 'high'}),
             ('temperature=0 only', {'temperature': 0}),
             ('no settings', {})]
    out = {'model': model, 'results': []}
    for label, kw in tries:
        try:
            r = c.chat.completions.create(**base, **kw)
            out['results'].append({'settings': label, 'accepted': True, 'reply': (r.choices[0].message.content or '')[:30]})
        except Exception as e:
            out['results'].append({'settings': label, 'accepted': False, 'error': short(e)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default='claude-sonnet-5-5')
    a = ap.parse_args()
    g = probe_generator(a.model)
    print('GENERATOR', {k: v for k, v in g.items()})
    j = probe_judge()
    print('JUDGE', j['model'])
    for r in j['results']:
        print('  ', r)
    with ThreadPoolExecutor(4) as ex:
        par = list(ex.map(lambda _: probe_generator(a.model).get('accepted'), range(4)))
    print('PARALLEL x4 (generator):', par)
    try:
        import deepeval
        print('deepeval', deepeval.__version__)
    except Exception as e:
        print('deepeval missing:', short(e))
    return 0 if g.get('accepted') and j['results'][0]['accepted'] and all(par) else 1


if __name__ == '__main__':
    sys.exit(main())
