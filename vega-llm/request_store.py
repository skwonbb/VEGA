"""
SQLite store of LLM responses keyed by deterministic request keys (one file
per experiment and model). A request is made only if its key has no response.

responses.elapsed: seconds of a direct API call; responses.mode: async, batch or fake.
"""

import os
import sqlite3
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Request:
    key: str
    prompt: str
    temperature: float = 0.0
    max_tokens: int = 4096


class RequestStore:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS responses (
                key TEXT PRIMARY KEY, text TEXT, input_tokens INTEGER,
                output_tokens INTEGER, reasoning_tokens INTEGER,
                finish_reason TEXT, model TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS batches (
                batch_id TEXT PRIMARY KEY, provider TEXT, n_requests INTEGER,
                status TEXT, submitted REAL, finished REAL);
            CREATE TABLE IF NOT EXISTS inflight (
                key TEXT PRIMARY KEY, batch_id TEXT);
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY, value TEXT);
        """)
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(responses)")}
        for col, typ in (("cached_tokens", "INTEGER"), ("elapsed", "REAL"), ("mode", "TEXT")):
            if col not in cols:
                self.db.execute(f"ALTER TABLE responses ADD COLUMN {col} {typ}")
        self.db.commit()
        self._cache = None

    def _load(self):
        if self._cache is None:
            self._cache = {k: t for k, t in self.db.execute("SELECT key, text FROM responses")}
        return self._cache

    def get(self, key):
        return self._load().get(key)

    def has(self, key):
        return key in self._load()

    def put(self, key, text, usage, model, mode):
        self.db.execute(
            "INSERT OR REPLACE INTO responses (key, text, input_tokens, output_tokens, "
            "reasoning_tokens, finish_reason, model, created, cached_tokens, elapsed, mode) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (key, text, usage.get("input_tokens", 0), usage.get("output_tokens", 0),
             usage.get("reasoning_tokens", 0), str(usage.get("finish_reason")),
             model, time.time(), usage.get("cached_tokens", 0),
             usage.get("elapsed_seconds"), mode))
        self._load()[key] = text

    def commit(self):
        self.db.commit()

    def usage_rows(self):
        return self.db.execute(
            "SELECT key, input_tokens, output_tokens, reasoning_tokens, finish_reason, "
            "cached_tokens, elapsed, mode FROM responses").fetchall()

    def get_meta(self, key):
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set_meta(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, value))
        self.db.commit()

    def add_batch(self, batch_id, provider, keys):
        self.db.execute("INSERT OR REPLACE INTO batches VALUES (?,?,?,?,?,?)",
                        (batch_id, provider, len(keys), "submitted", time.time(), None))
        self.db.executemany("INSERT OR REPLACE INTO inflight VALUES (?,?)",
                            [(k, batch_id) for k in keys])
        self.db.commit()

    def open_batches(self):
        return [r[0] for r in self.db.execute(
            "SELECT batch_id FROM batches WHERE finished IS NULL")]

    def close_batch(self, batch_id, status):
        self.db.execute("UPDATE batches SET status=?, finished=? WHERE batch_id=?",
                        (status, time.time(), batch_id))
        self.db.execute("DELETE FROM inflight WHERE batch_id=?", (batch_id,))
        self.db.commit()

    def inflight_keys(self):
        return {r[0] for r in self.db.execute("SELECT key FROM inflight")}
