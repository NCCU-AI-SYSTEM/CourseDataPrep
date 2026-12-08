"""LLM fallback for the residue the rules miss, cached by input hash.

Four jobs, each over distinct input texts:
  notes    note parts no rule matched -> restriction items
  prereq   prerequisite spans whose course names the resolver cannot split -> names
  grading  evaluations whose percents do not add up to ~100 -> top-level items
  weekly   schedules where no week run was found -> weeks
Cache: data/struct/structured_cache/<job>.jsonl, one JSON object per line
{"key", "model", "output", "error"}. The key hashes the job, prompt version, model and
input, so a rerun with the same inputs and model makes no request and a new model in
models.yaml asks again. The model is models.yaml's `structured`; gemma4:31b-cloud takes at
most 2 concurrent requests (8 returned HTTP 429).

From scheduling_test v5.0（2dd2834）, where the key had no model; the cache files were
converted once (every row recorded its model), see prep.struct README.
"""

from __future__ import annotations

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from prep.struct.structured.prompts import PROMPTS, VERSION

ROOT = Path(__file__).resolve().parents[4]
CACHE_DIR = ROOT / "data" / "struct" / "structured_cache"
WORKERS = 2
MODES = ("off", "on")


def cache_key(job: str, model: str, text: str) -> str:
    return hashlib.sha1(f"{job}\x00{VERSION[job]}\x00{model}\x00{text}".encode()).hexdigest()


class Cache:
    """Append-only JSONL per job; later lines win. Thread-safe appends."""

    def __init__(self, job: str, model: str, root: Path | None = None):
        self.path = (root or CACHE_DIR) / f"{job}.jsonl"
        self.job = job
        self.model = model
        self._lock = threading.Lock()
        self.data: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue   # a torn last line from an interrupted run
                self.data[row["key"]] = row

    def get(self, text: str) -> dict | None:
        row = self.data.get(cache_key(self.job, self.model, text))
        return row["output"] if row and row.get("output") is not None else None

    def put(self, text: str, output: dict | None, error: str = "") -> None:
        row = {"key": cache_key(self.job, self.model, text), "model": self.model, "output": output, "error": error}
        with self._lock:
            self.data[row["key"]] = row
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _ask(job: str, text: str, model: str) -> tuple[dict | None, str]:
    from prep.struct.ollama_http import chat, parse_json_object  # noqa: PLC0415 - only when calling

    system, build = PROMPTS[job]
    res = chat(model, [{"role": "system", "content": system}, {"role": "user", "content": build(text)}],
               fmt="json" if not model.endswith("-cloud") else None, num_ctx=12288, timeout=300)
    if res.error:
        return None, res.error
    out = parse_json_object(res.content)
    return (out, "") if out is not None else (None, "unparseable: " + res.content[:200])


def run(job: str, texts: list[str], mode: str, model: str, log=print) -> Cache:
    """Fill the cache for `texts` with `model`'s answers; mode 'off' only reads it."""
    if mode not in MODES:
        raise ValueError(f"llm mode {mode!r}, expected one of {MODES}")
    cache = Cache(job, model)
    todo = sorted({t for t in texts if t and cache.get(t) is None})
    log(f"[{job}] {len(texts)} inputs, {len(set(texts)) - len(todo)} cached, {len(todo)} to ask ({mode}, {model})")
    if mode == "off" or not todo:
        return cache
    done = [0]

    def one(t: str) -> None:
        out, err = _ask(job, t, model)
        cache.put(t, out, err)
        done[0] += 1
        if err or done[0] % 20 == 0:
            log(f"[{job}] {done[0]}/{len(todo)}" + (f" error: {err[:120]}" if err else ""))

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(one, todo))
    return cache
