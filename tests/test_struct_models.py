"""models.yaml parsing.

    uv run python -m tests.test_struct_models
"""
from __future__ import annotations

from prep.struct.models import load, parse

OK = {"endpoint": "ollama", "base_url": "http://localhost:11434/", "structured": "gemma4:31b-cloud",
      "aspects": "gemma4:12b"}


def _refused(raw, needle: str) -> None:
    try:
        parse(raw)
    except ValueError as e:
        assert needle in str(e), str(e)
        return
    raise AssertionError(f"{raw!r} should be refused")


def test_repo_models_yaml_loads():
    m = load()
    assert m.endpoint == "ollama" and m.structured and m.aspects


def test_parse_normalises_and_exports():
    m = parse(OK)
    assert m.base_url == "http://localhost:11434"
    assert m.as_dict() == OK | {"base_url": "http://localhost:11434"}


def test_parse_refuses_bad_files():
    _refused(None, "mapping")
    _refused({k: v for k, v in OK.items() if k != "aspects"}, "missing aspects")
    _refused(OK | {"endpoint": "openai"}, "not supported")
    _refused(OK | {"base_url": "localhost:11434"}, "http")
    _refused(OK | {"structured": 3}, "strings")
    _refused(OK | {"embed": "e5"}, "unknown keys embed")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            result = fn()
            print(f"  {result or 'ok'}  {name}")
    print("all passed")
