"""What the installed Ollama models are and which settings each one offers.

Nothing here is configured by hand: the list comes from Ollama (`/api/tags`), and each model's
details from `/api/show`. A newly pulled model therefore shows up in the UI on its own, with the
settings its capabilities allow:

- gpt-oss: reasoning effort low / medium / high
- other models that can think (capability "thinking"): thinking on / off
- the rest: no settings

A model that can't call tools can't read the Drive or chat files, so it is listed as unusable.
Cloud models (served by ollama.com, not this machine) and embedding-only models are left out,
because nothing may leave the machine and an embedding model can't chat.
"""

import logging
import threading
from typing import Any

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)

EFFORTS = ["low", "medium", "high"]
THINKING = ["on", "off"]

_cache: dict[tuple[str, str], dict] = {}  # (name, digest) -> details
_lock = threading.Lock()


class OllamaUnavailable(Exception):
    pass


def _is_cloud(entry: dict) -> bool:
    name = entry.get("name", "")
    tag = name.split(":", 1)[1] if ":" in name else ""
    return bool(entry.get("remote_host") or entry.get("remote_model")) or tag == "cloud" or tag.endswith("-cloud")


def setting_for(name: str, capabilities: list[str]) -> dict | None:
    """The one setting a model offers (or None), with its choices and default."""
    settings = get_settings()
    if name.startswith("gpt-oss"):
        default = settings.ollama_reasoning if settings.ollama_reasoning in EFFORTS else "medium"
        return {"kind": "effort", "label": "Reasoning effort", "choices": EFFORTS, "default": default,
                "help": "Higher effort thinks longer: slower, sometimes more careful."}
    if "thinking" in capabilities:
        default = settings.ollama_think_other if settings.ollama_think_other in THINKING else "on"
        return {"kind": "thinking", "label": "Thinking", "choices": THINKING, "default": default,
                "help": "Thinking first is slower but more reliable with figures."}
    return None


def _details(name: str) -> dict:
    resp = httpx.post(f"{get_settings().ollama_base_url}/api/show", json={"model": name}, timeout=10)
    resp.raise_for_status()
    show = resp.json()
    info = show.get("model_info") or {}
    context = next((v for k, v in info.items() if k.endswith(".context_length")), None)
    d = show.get("details") or {}
    return {
        "capabilities": show.get("capabilities") or [],
        "family": d.get("family"),
        "parameter_size": d.get("parameter_size"),
        "quantization": d.get("quantization_level"),
        "context_length": context,
    }


def list_models() -> list[dict]:
    """Every local chat model, sorted by name, with its details and setting."""
    try:
        resp = httpx.get(f"{get_settings().ollama_base_url}/api/tags", timeout=5)
        resp.raise_for_status()
        entries = resp.json().get("models", [])
    except Exception as exc:
        raise OllamaUnavailable() from exc

    out: list[dict] = []
    for entry in sorted(entries, key=lambda e: e.get("name", "")):
        name = entry.get("name", "")
        if not name or _is_cloud(entry):
            continue
        key = (name, entry.get("digest", ""))
        with _lock:
            details = _cache.get(key)
        if details is None:
            try:
                details = _details(name)
            except Exception:
                log.warning("Could not read the details of model %s", name, exc_info=True)
                details = {"capabilities": [], "family": None, "parameter_size": None,
                           "quantization": None, "context_length": None, "unknown": True}
            else:
                with _lock:
                    _cache[key] = details
        caps = details["capabilities"]
        if caps and "completion" not in caps:
            continue  # e.g. an embedding model
        usable = "tools" in caps
        out.append({
            "name": name,
            "size_bytes": entry.get("size"),
            **{k: v for k, v in details.items() if k != "unknown"},
            "vision": "vision" in caps,
            "usable": usable,
            "unusable_reason": None if usable else (
                "Couldn't read this model's details from Ollama." if details.get("unknown")
                else "This model can't use tools, so it can't read your data or files."),
            "setting": setting_for(name, caps),
        })
    return out


def find(name: str) -> dict | None:
    return next((m for m in list_models() if m["name"] == name), None)


class BadChoice(ValueError):
    """A model or setting the user can't pick (the message is shown as is)."""


def resolve(model: str, reasoning: str | None) -> tuple[str, str | None]:
    """Check a model and setting the UI sent; returns (model, setting value or None).
    None for reasoning = the model's default."""
    try:
        info = find(model)
    except OllamaUnavailable:
        raise
    if info is None:
        raise BadChoice(f"The model {model} isn't installed on this machine. Pick another model.")
    if not info["usable"]:
        raise BadChoice(f"{model} can't be used here: {info['unusable_reason']}")
    setting = info["setting"]
    if reasoning is None:
        return model, setting["default"] if setting else None
    if setting is None or reasoning not in setting["choices"]:
        raise BadChoice(f"That setting isn't available for {model}.")
    return model, reasoning


def to_option(model: str, reasoning: str | None) -> Any:
    """The ChatOllama `reasoning` value for a setting: effort as text for gpt-oss, a bool
    for thinking on/off, or None to leave it to the model."""
    if reasoning is None:
        return None
    if reasoning in EFFORTS:
        return reasoning
    return reasoning == "on"
