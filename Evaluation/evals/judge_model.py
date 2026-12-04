"""The single judge LLM used by every DeepEval metric (OpenAI-compatible gateway, temperature 0, disk-cached).

Settings come from .env: EVAL_JUDGE_PROVIDER, EVAL_JUDGE_MODEL, EVAL_JUDGE_API_KEY, EVAL_JUDGE_ENDPOINT (optional).
Keys are never printed.
"""
import asyncio
import hashlib
import json
import os
import re
import threading
import time
import warnings

from deepeval.models import DeepEvalBaseLLM

from . import config

RETRIES, BACKOFF = 3, 5
_STATS = {'calls': 0, 'cache_hits': 0}
_LOCK = threading.Lock()
NO_CACHE = {'on': False}      # set by --judge-stability: bypass reads (still writes nothing new that matters)


def _bump(k):
    with _LOCK:
        _STATS[k] += 1


def judge_settings():
    e = config.JUDGE_ENV
    s = {k: os.environ.get(v) or '' for k, v in e.items()}
    s['endpoint'] = os.environ.get('EVAL_JUDGE_ENDPOINT') or None
    return s


def judge_description():
    s = judge_settings()
    return {'provider': s['provider'], 'model': s['model'], 'endpoint': s['endpoint'],
            'temperature_requested': config.JUDGE_SETTINGS['temperature'],
            'temperature_effective': 'provider default (gateway rejects temperature while reasoning is active)',
            'reasoning_effort': config.JUDGE_SETTINGS['reasoning_effort']}


def check_independence(agent_model):
    s = judge_settings()
    if agent_model and s['model'] and agent_model.lower() == s['model'].lower():
        warnings.warn(f"Judge model {s['model']} is the same model that generated the outputs; scores may be biased.")
        print(f"WARNING: judge model equals agent model ({agent_model}).")


def stats():
    return dict(_STATS)


def _cache_path(key):
    return config.CACHE_DIR / f'{key}.json'


class GatewayJudge(DeepEvalBaseLLM):
    def __init__(self):
        s = judge_settings()
        if not (s['model'] and s['api_key']) or 'PASTE' in s['api_key'] + s['model']:
            raise RuntimeError('Judge not configured: set EVAL_JUDGE_PROVIDER/MODEL/API_KEY (and EVAL_JUDGE_ENDPOINT) in .env')
        self._s = s
        super().__init__(model=s['model'])

    def load_model(self):
        from openai import OpenAI
        kw = {'api_key': self._s['api_key'], 'timeout': 240}
        if self._s['endpoint']:
            kw['base_url'] = self._s['endpoint']
        return OpenAI(**kw)

    def get_model_name(self, *a, **k):
        return self._s['model']

    def supports_temperature(self):
        return True

    def supports_json_mode(self):
        return True

    # -- core call -----------------------------------------------------------
    def _call(self, prompt, schema=None):
        text = prompt
        if schema is not None:
            text += ('\n\nRespond with ONE valid JSON object only (no markdown fences) that matches this JSON schema:\n'
                     + json.dumps(schema.model_json_schema()))
        key = hashlib.sha256(json.dumps([self._s['model'], config.JUDGE_SETTINGS['reasoning_effort'], text],
                                        ensure_ascii=False).encode('utf-8')).hexdigest()
        cp = _cache_path(key)
        if cp.exists() and not NO_CACHE['on']:
            _bump('cache_hits')
            raw = json.loads(cp.read_text(encoding='utf-8'))['text']
        else:
            raw = self._request(text, json_mode=schema is not None)
            config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = cp.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
            tmp.write_text(json.dumps({'model': self._s['model'], 'text': raw}, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, cp)                      # atomic: concurrent writers never leave a half-written cache file
        if schema is None:
            return raw
        return schema.model_validate_json(_extract_json(raw))

    def _request(self, text, json_mode):
        last = None
        for attempt in range(1, RETRIES + 1):
            try:
                # Requested settings are sent as they are. Stage 0: this gateway rejects temperature while reasoning is active,
                # so only reasoning_effort is sent (recorded as 'temperature_effective: provider default' in judge_description()).
                kw = {'model': self._s['model'], 'messages': [{'role': 'user', 'content': text}],
                      'reasoning_effort': config.JUDGE_SETTINGS['reasoning_effort']}
                if json_mode:
                    kw['response_format'] = {'type': 'json_object'}
                try:
                    r = self.model.chat.completions.create(**kw)
                except Exception as e:
                    if 'response_format' in str(e).lower() and json_mode:     # only the JSON-mode flag may be dropped; the prompt asks for JSON anyway
                        kw.pop('response_format', None)
                        r = self.model.chat.completions.create(**kw)
                    else:
                        raise
                _bump('calls')
                return r.choices[0].message.content or ''
            except Exception as e:                      # rate limit, timeout, transient gateway error
                last = e
                if attempt < RETRIES:
                    time.sleep(BACKOFF * attempt)
        raise RuntimeError(f'judge call failed after {RETRIES} attempts: {type(last).__name__}: {str(last)[:200]}')

    def generate(self, prompt, schema=None, **kwargs):
        return self._call(prompt, schema)

    async def a_generate(self, prompt, schema=None, **kwargs):
        return await asyncio.to_thread(self._call, prompt, schema)


def _extract_json(raw):
    s = re.sub(r'^```(?:json)?\s*|\s*```$', '', (raw or '').strip(), flags=re.S)
    i, j = s.find('{'), s.rfind('}')
    return s[i:j + 1] if i >= 0 and j >= 0 else s
