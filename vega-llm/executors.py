"""
Executors run ready Requests and write responses to a RequestStore. Failed
requests are not stored and are planned again in the next round.

- AsyncExecutor: direct API calls with bounded concurrency.
- BatchExecutor: provider Batch APIs (OpenAI, Gemini, Together); batch state
  is kept in the store.
- FakeExecutor: offline responder for pipeline tests.
"""

import asyncio
import json
import os
import tempfile
import time

import llm_core
import llm_client_async

BATCH_CHUNK = 20000          # requests per batch file


class AsyncExecutor:
    def __init__(self, concurrency=16, commit_every=200, error_log="llm_errors.log"):
        llm_client_async.set_concurrency(concurrency)
        self.commit_every = commit_every
        self.error_log = error_log

    async def _run(self, llm_config, requests, store, tag_of):
        done = 0
        failed = 0

        async def one(req):
            nonlocal done, failed
            try:
                r = await llm_client_async.call_llm_async_with_meta(
                    llm_config, req.prompt, req.temperature, req.max_tokens,
                    tag=tag_of(req.key))
            except Exception as e:
                failed += 1
                msg = str(e)
                print(f"    [ERR] {req.key}: {type(e).__name__}: {msg[:200]}")
                with open(self.error_log, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{req.key}\t"
                            f"{type(e).__name__}\t{msg}\n")
                return
            store.put(req.key, r["text"], r, llm_config["model"], "async")
            done += 1
            if done % self.commit_every == 0:
                store.commit()
                print(f"    {done}/{len(requests)} done", flush=True)

        await asyncio.gather(*(one(r) for r in requests))
        store.commit()
        return done, failed

    def run(self, llm_config, requests, store, tag_of=lambda k: k.split("|")[0]):
        return asyncio.run(self._run(llm_config, requests, store, tag_of))


class FakeExecutor:
    """Calls `responder(key, prompt) -> text` instead of an API."""

    def __init__(self, responder):
        self.responder = responder

    def run(self, llm_config, requests, store, tag_of=None):
        for req in requests:
            text = self.responder(req.key, req.prompt)
            store.put(req.key, text, {"input_tokens": len(req.prompt) // 4,
                                      "output_tokens": len(text) // 4}, "fake", "fake")
        store.commit()
        return len(requests), 0


def _openai_line(llm_config, req):
    return {"custom_id": req.key, "method": "POST", "url": "/v1/chat/completions",
            "body": llm_core.openai_kwargs(llm_config, req.prompt, req.temperature,
                                           req.max_tokens)}


def _together_line(llm_config, req):
    body = llm_core.together_kwargs(llm_config, req.prompt, req.temperature, req.max_tokens)
    body.update(body.pop("extra_body", None) or {})     # extra params go in the body
    return {"custom_id": req.key, "body": body}


def _google_line(llm_config, req):
    gen = {"temperature": req.temperature, "maxOutputTokens": req.max_tokens}
    tc = {}
    if llm_config.get("thinking_budget") is not None:
        tc["thinkingBudget"] = llm_config["thinking_budget"]
    if llm_config.get("thinking_level") is not None:
        tc["thinkingLevel"] = llm_config["thinking_level"].upper()
    if tc:
        gen["thinkingConfig"] = tc
    return {"key": req.key,
            "request": {"contents": [{"role": "user", "parts": [{"text": req.prompt}]}],
                        "generationConfig": gen}}


def _parse_chat_body(body):
    """OpenAI-compatible chat completion JSON -> (text, usage)."""
    choice = body["choices"][0]
    u = body.get("usage") or {}
    det = u.get("completion_tokens_details") or {}
    pdet = u.get("prompt_tokens_details") or {}
    return (choice["message"].get("content") or ""), {
        "input_tokens": u.get("prompt_tokens", 0),
        "cached_tokens": pdet.get("cached_tokens", 0) or 0,
        "output_tokens": u.get("completion_tokens", 0),
        "reasoning_tokens": det.get("reasoning_tokens", 0) or 0,
        "finish_reason": choice.get("finish_reason"),
    }


def _parse_google_body(resp):
    """Gemini REST GenerateContentResponse JSON -> (text, usage)."""
    cands = resp.get("candidates") or []
    text = ""
    finish = None
    if cands:
        parts = (cands[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        finish = cands[0].get("finishReason")
    um = resp.get("usageMetadata") or {}
    thoughts = um.get("thoughtsTokenCount", 0) or 0
    return text, {
        "input_tokens": um.get("promptTokenCount", 0) or 0,
        "cached_tokens": um.get("cachedContentTokenCount", 0) or 0,
        "output_tokens": (um.get("candidatesTokenCount", 0) or 0) + thoughts,
        "reasoning_tokens": thoughts,
        "finish_reason": finish,
    }


class BatchExecutor:
    def __init__(self, llm_config):
        self.cfg = llm_config
        self.provider = llm_config["provider"]
        key = llm_core.api_key_for(llm_config)
        if self.provider == "openai":
            from openai import OpenAI
            self.client = OpenAI(api_key=key)
        elif self.provider == "google":
            from google import genai
            self.client = genai.Client(api_key=key)
        elif self.provider == "together":
            from together import Together
            self.client = Together(api_key=key)
        else:
            raise ValueError(self.provider)

    def submit(self, requests, store, label="vega"):
        ids = []
        for i in range(0, len(requests), BATCH_CHUNK):
            chunk = requests[i:i + BATCH_CHUNK]
            line = {"openai": _openai_line, "google": _google_line,
                    "together": _together_line}[self.provider]
            fd, path = tempfile.mkstemp(suffix=".jsonl")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                for req in chunk:
                    f.write(json.dumps(line(self.cfg, req), ensure_ascii=False) + "\n")
            try:
                bid = self._create(path, f"{label}-{i // BATCH_CHUNK}")
            finally:
                os.remove(path)
            store.add_batch(bid, self.provider, [r.key for r in chunk])
            ids.append(bid)
            print(f"    submitted batch {bid} ({len(chunk)} requests)")
        return ids

    def _create(self, path, display_name):
        if self.provider == "openai":
            with open(path, "rb") as f:
                fobj = self.client.files.create(file=f, purpose="batch")
            return self.client.batches.create(input_file_id=fobj.id,
                                              endpoint="/v1/chat/completions",
                                              completion_window="24h").id
        if self.provider == "google":
            from google.genai import types
            up = self.client.files.upload(
                file=path, config=types.UploadFileConfig(display_name=display_name,
                                                         mime_type="jsonl"))
            job = self.client.batches.create(model=self.cfg["model"], src=up.name,
                                             config={"display_name": display_name})
            return job.name
        # together
        fobj = self.client.files.upload(file=path, purpose="batch-api", check=False)
        resp = self.client.batches.create(endpoint="/v1/chat/completions",
                                          input_file_id=fobj.id)
        job = getattr(resp, "job", resp)
        return job.id

    def poll(self, store):
        """Ingest finished batches. Returns the number still running."""
        running = 0
        for bid in store.open_batches():
            status, lines = self._status_and_output(bid)
            if status == "running":
                running += 1
                continue
            ok = bad = 0
            for raw in lines:
                if not raw.strip():
                    continue
                rec = json.loads(raw)
                try:
                    key, text, usage = self._parse_line(rec)
                except Exception:
                    bad += 1
                    continue
                if key is None:
                    bad += 1
                    continue
                store.put(key, text, usage, self.cfg["model"], "batch")
                ok += 1
            store.close_batch(bid, status)
            print(f"    batch {bid}: {status}, stored {ok}, failed {bad}")
        return running

    def _status_and_output(self, bid):
        """-> ("running"|final status, output lines)"""
        if self.provider == "openai":
            b = self.client.batches.retrieve(bid)
            if b.status in ("validating", "in_progress", "finalizing", "cancelling"):
                return "running", []
            lines = []
            if b.output_file_id:
                lines = self.client.files.content(b.output_file_id).text.splitlines()
            return b.status, lines
        if self.provider == "google":
            job = self.client.batches.get(name=bid)
            state = str(job.state)
            if any(s in state for s in ("PENDING", "RUNNING", "QUEUED")):
                return "running", []
            lines = []
            if job.dest is not None and job.dest.file_name:
                data = self.client.files.download(file=job.dest.file_name)
                lines = data.decode("utf-8").splitlines()
            return state, lines
        # together
        job = self.client.batches.retrieve(bid)
        status = str(getattr(job, "status", "")).upper()
        if not any(s in status for s in ("COMPLETED", "FAILED", "EXPIRED", "CANCELLED")):
            return "running", []
        lines = []
        out_id = getattr(job, "output_file_id", None)
        if out_id:
            lines = self.client.files.content(out_id).read().decode("utf-8").splitlines()
        return status, lines

    def _parse_line(self, rec):
        if self.provider == "google":
            if rec.get("error") or "response" not in rec:
                return None, None, None
            text, usage = _parse_google_body(rec["response"])
            return rec.get("key"), text, usage
        # openai, together
        resp = rec.get("response") or {}
        if rec.get("error") or resp.get("status_code", 200) != 200:
            return None, None, None
        body = resp.get("body", resp)
        text, usage = _parse_chat_body(body)
        return rec.get("custom_id"), text, usage
