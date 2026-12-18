"""Async LLM client over llm_core with bounded concurrency."""

import asyncio
import time

import llm_core

_concurrency = 5
_semaphores = {}     # one per event loop (asyncio primitives are loop-bound)
_clients = {}        # one per (event loop, provider, key)


def set_concurrency(n):
    """Set the max number of in-flight requests per event loop."""
    global _concurrency
    _concurrency = n
    _semaphores.clear()


def _sem():
    loop = asyncio.get_running_loop()
    if loop not in _semaphores:
        _semaphores.clear()
        _semaphores[loop] = asyncio.Semaphore(_concurrency)
    return _semaphores[loop]


def _client(provider, key):
    ck = (id(asyncio.get_running_loop()), provider, key)
    if ck not in _clients:
        if provider == "openai":
            from openai import AsyncOpenAI
            _clients[ck] = AsyncOpenAI(api_key=key)
        elif provider == "google":
            from google import genai
            _clients[ck] = genai.Client(api_key=key)
        elif provider == "together":
            from together import Together
            _clients[ck] = Together(api_key=key)
    return _clients[ck]


async def _call_once(llm_config, prompt, temperature, max_tokens):
    provider = llm_config["provider"]
    client = _client(provider, llm_core.api_key_for(llm_config))

    if provider == "openai":
        resp = await client.chat.completions.create(
            **llm_core.openai_kwargs(llm_config, prompt, temperature, max_tokens))
        return llm_core.parse_openai(resp)

    if provider == "google":
        resp = await client.aio.models.generate_content(
            model=llm_config["model"], contents=prompt,
            config=llm_core.google_config(llm_config, temperature, max_tokens))
        return llm_core.parse_google(resp)

    if provider == "together":
        resp = await asyncio.to_thread(
            client.chat.completions.create,
            **llm_core.together_kwargs(llm_config, prompt, temperature, max_tokens))
        return llm_core.parse_together(resp)

    raise ValueError(f"Unknown provider: {provider}")


async def call_llm_async_with_meta(llm_config, prompt, temperature=0,
                                   max_tokens=4096, tag=None):
    """Call the model; return text plus usage metadata. Retries transient errors."""
    last = None
    for attempt in range(llm_core.MAX_RETRIES):
        try:
            async with _sem():
                start = time.time()
                text, usage = await _call_once(llm_config, prompt, temperature, max_tokens)
            llm_core.record_usage(tag, usage)
            return {"text": text, "model": llm_config["model"],
                    "elapsed_seconds": time.time() - start, **usage}
        except Exception as e:
            last = e
            if not llm_core.is_retryable(e):
                raise
            await asyncio.sleep(llm_core.backoff_seconds(attempt))
    raise RuntimeError(f"max retries exceeded: {last}")


async def call_llm_async(llm_config, prompt, temperature=0, max_tokens=4096, tag=None):
    """Return only the response text."""
    r = await call_llm_async_with_meta(llm_config, prompt, temperature, max_tokens, tag)
    return r["text"]
