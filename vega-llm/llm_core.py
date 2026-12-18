"""
Request building, response parsing, token accounting and retry policy for
OpenAI, Gemini and Together, shared by the sync and async clients.
Output tokens include reasoning/thinking tokens.
"""

import os
import random
import threading
from collections import defaultdict

RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}
MAX_RETRIES = 6
BACKOFF_CAP_S = 60.0

# keyed by a caller-supplied tag
_lock = threading.Lock()
TOKEN_STATS = defaultdict(lambda: {"input_tokens": 0, "output_tokens": 0,
                                   "reasoning_tokens": 0, "calls": 0})


def record_usage(tag, usage):
    if tag is None:
        return
    with _lock:
        s = TOKEN_STATS[tag]
        s["input_tokens"] += usage.get("input_tokens", 0) or 0
        s["output_tokens"] += usage.get("output_tokens", 0) or 0
        s["reasoning_tokens"] += usage.get("reasoning_tokens", 0) or 0
        s["calls"] += 1


def reset_token_stats():
    with _lock:
        TOKEN_STATS.clear()


def token_stats_snapshot():
    with _lock:
        return {k: dict(v) for k, v in TOKEN_STATS.items()}


def _status_of(exc):
    for attr in ("status_code", "code", "status"):
        v = getattr(exc, attr, None)
        if isinstance(v, int):
            return v
    resp = getattr(exc, "response", None)
    v = getattr(resp, "status_code", None)
    return v if isinstance(v, int) else None


def is_retryable(exc):
    status = _status_of(exc)
    if status in RETRYABLE_STATUS:
        return True
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if any(k in name for k in ("timeout", "connection", "ratelimit", "serviceunavailable")):
        return True
    return any(k in msg for k in ("rate limit", "rate_limit", "429", "overloaded",
                                  "temporarily unavailable", "timed out",
                                  "resource_exhausted", "unavailable"))


def backoff_seconds(attempt):
    return min(BACKOFF_CAP_S, (2 ** attempt)) * (0.5 + random.random())


def api_key_for(llm_config):
    key = os.environ.get(llm_config["api_key_env"], "")
    if not key:
        raise ValueError(f"API key not set: {llm_config['api_key_env']}")
    return key


def openai_kwargs(llm_config, prompt, temperature, max_tokens):
    kw = {
        "model": llm_config["model"],
        "messages": [{"role": "user", "content": prompt}],
        "max_completion_tokens": max_tokens,
    }
    if llm_config.get("send_temperature", True):
        kw["temperature"] = temperature
    if llm_config.get("reasoning_effort") is not None:
        kw["reasoning_effort"] = llm_config["reasoning_effort"]
    return kw


def google_config(llm_config, temperature, max_tokens):
    from google.genai import types
    kw = {"temperature": temperature, "max_output_tokens": max_tokens}
    tc = {}
    if llm_config.get("thinking_budget") is not None:      # Gemini 2.5
        tc["thinking_budget"] = llm_config["thinking_budget"]
    if llm_config.get("thinking_level") is not None:       # Gemini 3.x
        tc["thinking_level"] = llm_config["thinking_level"]
    if tc:
        kw["thinking_config"] = types.ThinkingConfig(**tc)
    return types.GenerateContentConfig(**kw)


def together_kwargs(llm_config, prompt, temperature, max_tokens):
    kw = {
        "model": llm_config["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if llm_config.get("extra_body"):
        kw["extra_body"] = llm_config["extra_body"]
    return kw


# parsers return (text, usage); output_tokens include reasoning tokens
def parse_openai(resp):
    choice = resp.choices[0]
    u = resp.usage
    details = getattr(u, "completion_tokens_details", None)
    reasoning = getattr(details, "reasoning_tokens", 0) if details else 0
    pdet = getattr(u, "prompt_tokens_details", None)
    cached = getattr(pdet, "cached_tokens", 0) if pdet else 0
    return (choice.message.content or ""), {
        "input_tokens": u.prompt_tokens,
        "cached_tokens": cached or 0,
        "output_tokens": u.completion_tokens,
        "reasoning_tokens": reasoning or 0,
        "finish_reason": choice.finish_reason,
    }


def parse_google(resp):
    try:
        text = resp.text or ""
    except Exception:
        text = ""
    um = getattr(resp, "usage_metadata", None)
    cand = getattr(um, "candidates_token_count", 0) or 0 if um else 0
    thoughts = getattr(um, "thoughts_token_count", 0) or 0 if um else 0
    finish = None
    if getattr(resp, "candidates", None):
        finish = str(getattr(resp.candidates[0], "finish_reason", None))
    return text, {
        "input_tokens": (getattr(um, "prompt_token_count", 0) or 0) if um else 0,
        "cached_tokens": (getattr(um, "cached_content_token_count", 0) or 0) if um else 0,
        "output_tokens": cand + thoughts,
        "reasoning_tokens": thoughts,
        "finish_reason": finish,
    }


def parse_together(resp):
    choice = resp.choices[0]
    u = resp.usage
    det = getattr(u, "completion_tokens_details", None)
    pdet = getattr(u, "prompt_tokens_details", None)
    return (choice.message.content or ""), {
        "input_tokens": getattr(u, "prompt_tokens", 0) or 0,
        "cached_tokens": (getattr(pdet, "cached_tokens", 0) or 0) if pdet else 0,
        "output_tokens": getattr(u, "completion_tokens", 0) or 0,
        "reasoning_tokens": (getattr(det, "reasoning_tokens", 0) or 0) if det else 0,
        "finish_reason": getattr(choice, "finish_reason", None),
    }
