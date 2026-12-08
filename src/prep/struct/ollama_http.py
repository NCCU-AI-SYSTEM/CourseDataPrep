"""Minimal Ollama /api/chat client (urllib only), at models.yaml's base_url.

From scheduling_test v5.0（2dd2834） src/llm/ollama_http.py; the host moved from OLLAMA_HOST
to models.yaml so one file says which server and models a build used.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from prep.struct import models

HOST = models.load().base_url


@dataclass
class ChatResult:
    content: str
    tool_calls: list[dict]
    seconds: float
    prompt_tokens: int
    output_tokens: int
    eval_seconds: float  # pure generation time reported by Ollama
    error: str = ""
    prompt_seconds: float = 0.0  # prompt prefill time reported by Ollama
    load_seconds: float = 0.0    # model load time reported by Ollama (0 when already resident)

    @property
    def tok_per_s(self) -> float:
        return self.output_tokens / self.eval_seconds if self.eval_seconds else 0.0


def parse_json_object(text: str) -> dict | None:
    """First JSON object in a reply. Cloud models on Ollama sometimes ignore `format`
    and wrap the object in a ```json fence, so plain json.loads is not enough."""
    import re

    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group())
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) else None


def unload(model: str) -> None:
    """Free the model's memory now. chat() keeps models for 30 min, and Ollama will not evict a
    kept model to make room: the next model that does not fit waits out the 30 min while its
    requests time out (v5 LAB_NOTEBOOK 2026/11/02 06:30). Call it before switching models."""
    body = json.dumps({"model": model, "keep_alive": 0}).encode()
    req = urllib.request.Request(f"{HOST}/api/generate", data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()
    except Exception:  # noqa: BLE001 - unloading a model that is not loaded is not an error
        pass


def chat(model: str, messages: list[dict], *, fmt: dict | str | None = None,
         tools: list[dict] | None = None, think: bool = False, temperature: float = 0.0,
         num_ctx: int = 8192, timeout: int = 600, retries: int = 4,
         options: dict | None = None) -> ChatResult:
    """options: extra Ollama runtime options, e.g. {"num_gpu": 0, "num_thread": 4} for CPU-only."""
    body: dict = {"model": model, "messages": messages, "stream": False, "think": think,
                  "keep_alive": "30m",
                  "options": {"temperature": temperature, "num_ctx": num_ctx, **(options or {})}}
    if fmt is not None:
        body["format"] = fmt
    if tools:
        body["tools"] = tools
    data = json.dumps(body).encode()
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            req = urllib.request.Request(f"{HOST}/api/chat", data=data,
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read())
            msg = d.get("message", {})
            return ChatResult(msg.get("content", ""), msg.get("tool_calls") or [], time.time() - t0,
                              d.get("prompt_eval_count", 0), d.get("eval_count", 0),
                              d.get("eval_duration", 0) / 1e9,
                              prompt_seconds=d.get("prompt_eval_duration", 0) / 1e9,
                              load_seconds=d.get("load_duration", 0) / 1e9)
        except urllib.error.HTTPError as e:
            # cloud models rate-limit (429); back off and retry
            if e.code == 429 and attempt < retries:
                time.sleep(5 * 2 ** attempt)
                continue
            return ChatResult("", [], time.time() - t0, 0, 0, 0, error=f"HTTP {e.code}")
        except Exception as e:  # noqa: BLE001 - benchmark must record, not crash
            return ChatResult("", [], time.time() - t0, 0, 0, 0, error=repr(e)[:200])
    return ChatResult("", [], 0, 0, 0, 0, error="retries exhausted")
