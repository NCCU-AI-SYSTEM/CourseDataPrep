"""models.yaml: the LLMs data preparation calls. One file, no environment overrides.

Embedding models are not here; they are data properties and live in contract.yaml.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from prep.contract import REPO_ROOT

MODELS_PATH = Path(REPO_ROOT) / "models.yaml"
ENDPOINTS = ("ollama",)


@dataclass(frozen=True)
class Models:
    endpoint: str
    base_url: str
    structured: str    # structured-extraction fallback (grading, weekly, notes, prerequisites)
    aspects: str       # review aspects

    def as_dict(self) -> dict[str, str]:
        return {"endpoint": self.endpoint, "base_url": self.base_url,
                "structured": self.structured, "aspects": self.aspects}


def parse(raw: object, where: str = "models.yaml") -> Models:
    if not isinstance(raw, dict):
        raise ValueError(f"{where}: expected a mapping, got {type(raw).__name__}")
    missing = [k for k in ("endpoint", "base_url", "structured", "aspects") if not raw.get(k)]
    if missing:
        raise ValueError(f"{where}: missing {', '.join(missing)}")
    bad = [k for k in ("endpoint", "base_url", "structured", "aspects") if not isinstance(raw[k], str)]
    if bad:
        raise ValueError(f"{where}: {', '.join(bad)} must be strings")
    if raw["endpoint"] not in ENDPOINTS:
        raise ValueError(f"{where}: endpoint {raw['endpoint']!r} not supported (only {', '.join(ENDPOINTS)})")
    if not raw["base_url"].startswith(("http://", "https://")):
        raise ValueError(f"{where}: base_url must start with http:// or https://")
    unknown = sorted(set(raw) - {"endpoint", "base_url", "structured", "aspects"})
    if unknown:
        raise ValueError(f"{where}: unknown keys {', '.join(unknown)}")
    return Models(raw["endpoint"], raw["base_url"].rstrip("/"), raw["structured"], raw["aspects"])


def load(path: Path = MODELS_PATH) -> Models:
    if not path.exists():
        raise FileNotFoundError(f"{path} not found")
    return parse(yaml.safe_load(path.read_text(encoding="utf-8")), str(path))
