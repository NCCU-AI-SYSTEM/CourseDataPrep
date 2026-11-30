"""prep.device.choose_device: GPU when usable, else CPU. No GPU needed.

    uv run python -m tests.test_device
"""
from __future__ import annotations

from prep.device import MIN_FREE_VRAM_GB, choose_device

GB = 1024 ** 3


def test_auto_uses_cuda_with_enough_free_vram():
    c = choose_device("auto", True, 20 * GB)
    assert (c.device, c.dtype) == ("cuda", "float16") and "20.0 GB" in c.reason


def test_auto_falls_back_when_the_gpu_is_full():
    c = choose_device("auto", True, int(1.2 * GB))        # clip6: visible, taken by another job
    assert (c.device, c.dtype) == ("cpu", "float32") and "1.2 GB" in c.reason
    assert choose_device("auto", True, int(MIN_FREE_VRAM_GB * GB)).device == "cuda"   # the threshold itself is enough
    assert choose_device("auto", True, int(MIN_FREE_VRAM_GB * GB) - 1).device == "cpu"


def test_auto_without_cuda_or_unknown_memory():
    assert choose_device("auto", False, None).device == "cpu"
    assert choose_device("auto", False, 20 * GB).device == "cpu"
    c = choose_device("auto", True, None)
    assert c.device == "cpu" and "unknown" in c.reason


def test_forced_settings_skip_the_probe():
    assert choose_device("cuda", False, None).as_dict() == {"device": "cuda", "dtype": "float16",
                                                            "reason": "EMBED_DEVICE=cuda"}
    assert choose_device("CPU", True, 20 * GB).device == "cpu"
    assert choose_device("", True, 20 * GB).device == "cuda"            # empty means auto


def test_unknown_setting_is_refused():
    for bad in ("mps", "gpu", "cuda:0"):
        try:
            choose_device(bad, True, 20 * GB)
        except ValueError as e:
            assert "EMBED_DEVICE" in str(e)
            continue
        raise AssertionError(f"{bad!r} should be refused")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")
