import logging
import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from app.agent import models as model_catalog
from app.agent.graph import loaded_models, warm_model
from app import errors
from app.config import get_settings
from app.db import transaction

log = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    checks: dict[str, dict] = {}

    try:
        with transaction() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = {"ok": True, "name": settings.db_name}
    except Exception:
        log.exception("database check failed")
        checks["database"] = {"ok": False, "error": errors.DB_DOWN}

    try:
        resp = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=5)
        models = [m["name"] for m in resp.json().get("models", [])]
        checks["ollama"] = {
            "ok": settings.ollama_model in models,
            "model": settings.ollama_model,
            "installed_models": models,
        }
        if settings.ollama_model not in models:
            checks["ollama"]["error"] = f"The default model {settings.ollama_model} isn't installed in Ollama."
    except Exception:
        log.exception("Ollama check failed")
        checks["ollama"] = {"ok": False, "error": errors.OLLAMA_DOWN}

    return {"status": "ok" if all(c["ok"] for c in checks.values()) else "degraded", "checks": checks}


def _catalog() -> list[dict]:
    try:
        return model_catalog.list_models()
    except model_catalog.OllamaUnavailable:
        log.warning("Ollama isn't reachable for the model list")
        return []


@router.get("/models")
def models() -> dict:
    """The local Ollama models for the UI's model picker, read from Ollama each time, so a
    newly pulled model shows up without any configuration. Each has its details, whether it
    can be used (it must support tools) and its setting (reasoning effort or thinking).
    `loaded` = in memory now (any other takes 15-25 s to load on its first message)."""
    catalog = _catalog()
    return {
        "default": get_settings().ollama_model,
        "installed": [m["name"] for m in catalog if m["usable"]],
        "loaded": loaded_models(),
        "models": catalog,
    }


class WarmRequest(BaseModel):
    model: str


@router.post("/models/warm", status_code=202)
def warm(body: WarmRequest, background: BackgroundTasks) -> dict:
    """Start loading a model (the UI calls this when the user picks one)."""
    if body.model not in {m["name"] for m in _catalog() if m["usable"]}:
        raise HTTPException(400, f"The model {body.model} isn't installed on this machine.")
    loaded = body.model in loaded_models()
    if not loaded:
        background.add_task(warm_model, body.model)
    return {"model": body.model, "loaded": loaded}
