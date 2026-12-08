"""Device for building vectors: the GPU when one is usable, else the CPU (user, 2026/11/30).

EMBED_DEVICE=auto (default) takes cuda only when torch sees CUDA *and* the free VRAM is at
least MIN_FREE_VRAM_GB: a GPU that another job has filled is visible but would OOM.
Otherwise cpu. EMBED_DEVICE=cuda or cpu forces the choice. Apple's mps is not used: the
release machines are CUDA or CPU, and vectors from a third backend would differ again.

The decision is choose_device(), a pure function of the setting and what was probed, so it is
tested without a GPU. Precision follows the device in the document encoder (float16 on cuda,
float32 on cpu); the two differ in the last digits, which can swap near-ties in a ranking,
so the release manifest records both.

This is why prep runs on the host: Docker Desktop has no GPU passthrough on macOS, so
embedding inside a container is CPU-only.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

SETTINGS = ("auto", "cuda", "cpu")
MIN_FREE_VRAM_GB = 4.0


@dataclass(frozen=True)
class DeviceChoice:
    device: str     # cuda / cpu
    dtype: str      # float16 / float32, what the document encoder loads the model in
    reason: str

    def as_dict(self) -> dict[str, str]:
        return {"device": self.device, "dtype": self.dtype, "reason": self.reason}


def choose_device(setting: str, cuda_available: bool, free_vram_bytes: int | None,
                  min_free_gb: float = MIN_FREE_VRAM_GB) -> DeviceChoice:
    """setting: auto / cuda / cpu. free_vram_bytes: torch.cuda.mem_get_info()[0], None if unknown."""
    s = (setting or "auto").strip().lower()
    if s not in SETTINGS:
        raise ValueError(f"EMBED_DEVICE={setting!r}: expected one of {', '.join(SETTINGS)}")
    if s == "cpu":
        return DeviceChoice("cpu", "float32", "EMBED_DEVICE=cpu")
    if s == "cuda":
        return DeviceChoice("cuda", "float16", "EMBED_DEVICE=cuda")
    if not cuda_available:
        return DeviceChoice("cpu", "float32", "auto: no CUDA device")
    if free_vram_bytes is None:
        return DeviceChoice("cpu", "float32", "auto: CUDA present but free VRAM unknown")
    free_gb = free_vram_bytes / 1024 ** 3
    if free_gb < min_free_gb:
        return DeviceChoice("cpu", "float32", f"auto: CUDA has only {free_gb:.1f} GB free (< {min_free_gb:g} GB)")
    return DeviceChoice("cuda", "float16", f"auto: CUDA with {free_gb:.1f} GB free")


def _probe() -> tuple[bool, int | None]:
    import torch

    if not torch.cuda.is_available():
        return False, None
    try:
        return True, int(torch.cuda.mem_get_info()[0])
    except RuntimeError:     # a busy or broken device can refuse the query
        return True, None


def device_choice(setting: str | None = None) -> DeviceChoice:
    s = setting if setting is not None else os.getenv("EMBED_DEVICE", "auto")
    if (s or "auto").strip().lower() in ("cuda", "cpu"):
        return choose_device(s, False, None)    # forced: no probe needed
    return choose_device(s, *_probe())


def pick_device() -> str:
    """The device name alone, for the steps that keep their own precision (prep.embed)."""
    return device_choice().device
