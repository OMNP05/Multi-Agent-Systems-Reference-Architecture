"""LLM access: one `complete(system, user)` call (temperature 0) and JSON extraction.

Any object with complete(system, user) -> LlmReply can be passed to generate_logical_bom(llm=...) (the tests do this).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Optional


class LlmError(Exception):
    """Provider unreachable / rejected the call."""


class LlmBadOutput(Exception):
    """Answer was not usable JSON."""


@dataclass
class LlmReply:
    text: str
    model: str = ""
    provider: str = ""
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    stop_reason: Optional[str] = None


def env_llm() -> Optional[dict]:
    p, m, k = (os.environ.get(f"LBOM_LLM_{x}") for x in ("PROVIDER", "MODEL", "API_KEY"))
    return {"provider": p, "model": m, "api_key": k, "endpoint": os.environ.get("LBOM_LLM_ENDPOINT") or None} if p and m and k else None


def _text(c: Any) -> str:
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(p if isinstance(p, str) else p.get("text", "") for p in c)
    return str(c)


def _chat_model(cfg: dict, use_temp: bool = True):
    t = {"temperature": 0} if use_temp else {}
    p, ep = cfg["provider"], cfg.get("endpoint")
    if p == "openai_compatible":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=cfg["model"], api_key=cfg["api_key"], timeout=240, **t, **({"base_url": ep} if ep else {}))
    if p == "azure_openai":
        from langchain_openai import AzureChatOpenAI
        if not ep:
            raise ValueError("Azure OpenAI needs the endpoint URL")
        return AzureChatOpenAI(azure_endpoint=ep, azure_deployment=cfg["model"], api_key=cfg["api_key"],
                               api_version="2024-06-01", timeout=240, **t)
    if p == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=cfg["model"], api_key=cfg["api_key"], timeout=240, max_tokens=16000, **t,
                             **({"base_url": ep} if ep else {}))
    if p == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(model=cfg["model"], google_api_key=cfg["api_key"], **t)
    raise ValueError(f"Unknown provider {p}")


class LlmClient:
    def __init__(self, cfg: dict):
        self.cfg = cfg

    def complete(self, system: str, user: str) -> LlmReply:
        from langchain_core.messages import HumanMessage, SystemMessage
        msgs = [SystemMessage(content=system), HumanMessage(content=user)]
        try:
            try:
                msg = _chat_model(self.cfg).invoke(msgs)
            except Exception as e:  # some models reject a non-default temperature
                if "temperature" not in str(e).lower():
                    raise
                msg = _chat_model(self.cfg, use_temp=False).invoke(msgs)
        except Exception as e:
            raise LlmError(f"{type(e).__name__}: {str(e)[:300]}") from None
        meta, usage = getattr(msg, "response_metadata", None) or {}, getattr(msg, "usage_metadata", None) or {}
        return LlmReply(_text(msg.content), self.cfg["model"], self.cfg["provider"], usage.get("input_tokens"),
                        usage.get("output_tokens"), meta.get("stop_reason") or meta.get("finish_reason"))


def parse_json(raw: str) -> dict:
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip(), flags=re.S)
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < 0:
        raise LlmBadOutput("no JSON object found in the answer")
    body = s[i:j + 1]
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        try:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", body))
        except json.JSONDecodeError as e:
            raise LlmBadOutput(f"invalid JSON ({e.msg}) at char {e.pos}") from None
