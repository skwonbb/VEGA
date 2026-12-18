"""Synchronous LLM client over llm_core."""

import time

import llm_core


_clients = {}


def _client(provider, key):
    """Cached SDK client (a Gemini client closes its connection when garbage-collected)."""
    ck = (provider, key)
    if ck not in _clients:
        if provider == "openai":
            from openai import OpenAI
            _clients[ck] = OpenAI(api_key=key)
        elif provider == "google":
            from google import genai
            _clients[ck] = genai.Client(api_key=key)
        elif provider == "together":
            from together import Together
            _clients[ck] = Together(api_key=key)
        else:
            raise ValueError(f"Unknown provider: {provider}")
    return _clients[ck]


def _call_once(llm_config, prompt, temperature, max_tokens):
    provider = llm_config["provider"]
    client = _client(provider, llm_core.api_key_for(llm_config))

    if provider == "openai":
        resp = client.chat.completions.create(
            **llm_core.openai_kwargs(llm_config, prompt, temperature, max_tokens))
        return llm_core.parse_openai(resp)

    if provider == "google":
        resp = client.models.generate_content(
            model=llm_config["model"], contents=prompt,
            config=llm_core.google_config(llm_config, temperature, max_tokens))
        return llm_core.parse_google(resp)

    if provider == "together":
        resp = client.chat.completions.create(
            **llm_core.together_kwargs(llm_config, prompt, temperature, max_tokens))
        return llm_core.parse_together(resp)

    raise ValueError(f"Unknown provider: {provider}")


def call_llm_with_meta(llm_config, prompt, temperature=0, max_tokens=4096, tag=None):
    """Call the model; return text plus usage metadata. Retries transient errors."""
    last = None
    for attempt in range(llm_core.MAX_RETRIES):
        try:
            start = time.time()
            text, usage = _call_once(llm_config, prompt, temperature, max_tokens)
            llm_core.record_usage(tag, usage)
            return {"text": text, "model": llm_config["model"],
                    "elapsed_seconds": time.time() - start, **usage}
        except Exception as e:
            last = e
            if not llm_core.is_retryable(e):
                raise
            time.sleep(llm_core.backoff_seconds(attempt))
    raise RuntimeError(f"max retries exceeded: {last}")


def call_llm(llm_config, prompt, temperature=0, max_tokens=4096, tag=None):
    """Return only the response text."""
    return call_llm_with_meta(llm_config, prompt, temperature, max_tokens, tag)["text"]
