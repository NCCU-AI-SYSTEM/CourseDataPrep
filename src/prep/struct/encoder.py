"""The document encoder: contract.yaml's v4_embed_model, with its prefixes and length.

From scheduling_test v5.0（2dd2834） src/retrievers/encoders.py, reduced to the one model
the release ships. The query prefix lives on the query side (CourseLangChain); documents are
encoded without one. The table name stays e5-large-instruct so prep.load_struct and existing
course_struct.db files agree; load_struct matches it by the Hugging Face id in meta.

Vectors are cached in out/dense_cache by model, device, precision and text hash, so a
resumed build does not encode again. Device and precision come from prep.device
(float16 on cuda, float32 on cpu).
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from prep.contract import OUT_DIR, V4_EMBED_DIM, V4_EMBED_MODEL
from prep.device import DeviceChoice

CACHE = Path(OUT_DIR) / "dense_cache"


@dataclass(frozen=True)
class EncoderSpec:
    name: str
    hf_id: str
    doc_prefix: str = ""
    max_len: int = 512


SPECS: dict[str, EncoderSpec] = {s.hf_id: s for s in [
    EncoderSpec("e5-large-instruct", "intfloat/multilingual-e5-large-instruct"),
]}


def contract_spec() -> EncoderSpec:
    if V4_EMBED_MODEL not in SPECS:
        raise SystemExit(f"contract.yaml v4_embed_model {V4_EMBED_MODEL!r} has no encoder spec in prep.struct.encoder; "
                         "add one (prefixes, max length) together with the contract change")
    return SPECS[V4_EMBED_MODEL]


class Encoder:
    def __init__(self, spec: EncoderSpec, choice: DeviceChoice):
        import torch
        from sentence_transformers import SentenceTransformer

        self.spec = spec
        self.choice = choice
        self.model = SentenceTransformer(spec.hf_id, device=choice.device,
                                         model_kwargs={"torch_dtype": getattr(torch, choice.dtype)})
        self.model.max_seq_length = spec.max_len

    def encode_docs(self, texts: list[str], batch_size: int = 16) -> tuple[np.ndarray, float]:
        """(embeddings, seconds). Cached on disk by model, device, precision and text hash."""
        h = hashlib.sha256(f"{self.spec.hf_id}|{self.spec.max_len}|{self.choice.device}|{self.choice.dtype}".encode())
        for t in texts:
            h.update(t.encode("utf-8", "replace"))
        path = CACHE / f"doc__{self.spec.name}__{h.hexdigest()[:16]}.npy"
        if path.exists():
            return np.load(path, allow_pickle=False), 0.0
        t0 = time.time()
        emb = self.model.encode([self.spec.doc_prefix + t for t in texts], batch_size=batch_size,
                                normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False)
        if emb.shape[1] != V4_EMBED_DIM:
            raise SystemExit(f"{self.spec.hf_id} gives {emb.shape[1]} dimensions, contract.yaml says {V4_EMBED_DIM}")
        secs = time.time() - t0
        CACHE.mkdir(parents=True, exist_ok=True)
        np.save(path, emb.astype(np.float32), allow_pickle=False)
        return emb, secs
