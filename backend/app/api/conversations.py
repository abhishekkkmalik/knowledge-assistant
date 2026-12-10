import json
import logging
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any

import httpx
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from app import errors
from app.agent import models as model_catalog
from app.agent import runs
from app.agent.graph import delete_history, get_history, run_turn, stream_turn, user_message_count
from app.api.files import FileInfo, _file_infos
from app.config import get_settings
from app.db import transaction
from app.ingestion.pipeline import ingest_file
from app.storage import delete_stored, extension_of, save_upload

router = APIRouter(prefix="/conversations", tags=["conversations"])
log = logging.getLogger(__name__)


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class Conversation(BaseModel):
    id: uuid.UUID
    title: str | None
    created_at: datetime
    updated_at: datetime
    model: str | None = None
    reasoning: str | None = None


class ChatSettings(BaseModel):
    """The model and setting picked for a chat; None = the default."""
    model: str | None = Field(default=None, max_length=200)
    reasoning: str | None = Field(default=None, max_length=20, description="low/medium/high or on/off")


class MessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    model: str | None = Field(default=None, description="Optional Ollama model, e.g. gpt-oss:20b; default = the chat's")
    reasoning: str | None = Field(default=None, max_length=20,
                                  description="The model's setting: low/medium/high (gpt-oss) or on/off (thinking)")
    attachment_ids: list[int] | None = Field(
        default=None,
        description="Chat files (uploaded but not sent yet) to send with this message. "
                    "Omitted = all files waiting in this chat; [] = none.",
    )


class MessageOut(BaseModel):
    answer: str
    sources: list[dict[str, Any]] = []
    trace: list[dict[str, Any]]
    model: str
    reasoning: str | None = None
    seconds: float
    stats: dict[str, Any] = {}


# One answer at a time per chat (different chats run in parallel): see app.agent.runs.
@contextmanager
def _one_turn(conversation_id: uuid.UUID, question: str = ""):
    try:
        run = runs.reserve(str(conversation_id), question)
    except runs.ChatBusy:
        raise HTTPException(409, "This chat is still answering. Wait for the answer, or stop it, then send again.")
    try:
        yield run
    finally:
        runs.release(run)


def _get(conversation_id: uuid.UUID) -> dict:
    with transaction() as conn:
        row = conn.execute(
            text("SELECT id, title, created_at, updated_at, model, reasoning FROM conversations WHERE id = :id"),
            {"id": conversation_id},
        ).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "This chat doesn't exist any more.")
    return dict(row)


@router.get("", response_model=list[Conversation])
def list_conversations() -> list[dict]:
    with transaction() as conn:
        return [
            dict(r)
            for r in conn.execute(
                text("SELECT id, title, created_at, updated_at, model, reasoning FROM conversations ORDER BY updated_at DESC")
            ).mappings()
        ]


@router.post("", response_model=Conversation, status_code=201)
def create_conversation(body: ConversationCreate | None = None) -> dict:
    new_id = uuid.uuid4()
    with transaction() as conn:
        conn.execute(
            text("INSERT INTO conversations (id, title) VALUES (:id, :t)"),
            {"id": new_id, "t": body.title if body else None},
        )
    return _get(new_id)


@router.get("/{conversation_id}")
def get_conversation(conversation_id: uuid.UUID) -> dict:
    """The chat as the UI shows it: messages (each user message with the files sent with it,
    each answer with its sources), all files, and the files still waiting to be sent."""
    conv = _get(conversation_id)
    files = _file_infos("scope = 'chat' AND conversation_id = :c", {"c": conversation_id})
    return {
        **conv,
        "messages": get_history(str(conversation_id)),
        "attachments": files,
        "staged": [f for f in files if f["message_index"] is None],
        "answering": runs.is_running(str(conversation_id)),
    }


# ---------------------------------------------------------------- chat attachments
@router.get("/{conversation_id}/attachments", response_model=list[FileInfo])
def list_attachments(conversation_id: uuid.UUID) -> list[dict]:
    _get(conversation_id)
    return _file_infos("scope = 'chat' AND conversation_id = :c", {"c": conversation_id})


@router.post("/{conversation_id}/attachments", response_model=list[FileInfo], status_code=201)
async def upload_attachments(
    conversation_id: uuid.UUID,
    files: list[UploadFile] = File(..., description="Any files; spreadsheets, PDF, Word and text are read"),
) -> list[dict]:
    """Upload files into this chat's composer (this chat only, never the Drive). They are read
    right away and wait until they are sent with a message (attachment_ids)."""
    _get(conversation_id)
    with transaction() as conn:
        source_id = conn.execute(text("SELECT id FROM sources WHERE type = 'chat_upload'")).scalar_one()

    created: list[int] = []
    for upload in files:
        name = upload.filename or "attachment"
        stored = await save_upload(upload)  # raises 413/400 for too large / empty
        with transaction() as conn:
            file_id = conn.execute(
                text(
                    """
                    INSERT INTO files (scope, conversation_id, source_id, original_name, file_type, mime_type,
                                       size_bytes, sha256, storage_path)
                    VALUES ('chat', :c, :src, :name, :ext, :mime, :size, :sha, :path)
                    RETURNING id
                    """
                ),
                {
                    "c": conversation_id, "src": source_id, "name": name,
                    "ext": extension_of(name) or "bin", "mime": upload.content_type,
                    "size": stored.size_bytes, "sha": stored.sha256, "path": stored.storage_path,
                },
            ).scalar_one()
        await run_in_threadpool(ingest_file, file_id)
        created.append(file_id)

    with transaction() as conn:
        conn.execute(text("UPDATE conversations SET updated_at = now() WHERE id = :id"), {"id": conversation_id})
    return _file_infos("id = ANY(:ids)", {"ids": created})


@router.delete("/{conversation_id}/attachments/{file_id}", status_code=204)
def delete_attachment(conversation_id: uuid.UUID, file_id: int) -> None:
    """Remove a file from the composer. A file already sent with a message is part of the
    chat and goes only when the chat is deleted."""
    with transaction() as conn:
        row = conn.execute(
            text("SELECT message_index FROM files WHERE id = :f AND scope = 'chat' AND conversation_id = :c"),
            {"f": file_id, "c": conversation_id},
        ).one_or_none()
        if row is None:
            raise HTTPException(404, "This file isn't attached to this chat.")
        if row.message_index is not None:
            raise HTTPException(409, "This file was already sent with a message, so it stays with the chat.")
        path = conn.execute(text("DELETE FROM files WHERE id = :f RETURNING storage_path"), {"f": file_id}).scalar_one()
    delete_stored(path)


def link_attachments(conversation_id: uuid.UUID, ids: list[int] | None) -> list[int]:
    """Attach waiting files to the message about to be sent (its index = number of user
    messages so far). ids=None sends every waiting file of this chat."""
    with transaction() as conn:
        staged = conn.execute(
            text("SELECT id, status FROM files WHERE scope = 'chat' AND conversation_id = :c AND message_index IS NULL"),
            {"c": conversation_id},
        ).mappings().all()
    available = {r["id"]: r["status"] for r in staged}
    wanted = list(available) if ids is None else list(dict.fromkeys(ids))
    unknown = [i for i in wanted if i not in available]
    if unknown:
        raise HTTPException(400, "Some of the attached files can't be sent with this message. Remove them and attach them again.")
    if any(available[i] == "processing" for i in wanted):
        raise HTTPException(409, "A file is still being read. Try again in a moment.")
    if wanted:
        with transaction() as conn:
            conn.execute(
                text("UPDATE files SET message_index = :n WHERE id = ANY(:ids)"),
                {"n": user_message_count(str(conversation_id)), "ids": wanted},
            )
    return wanted


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: uuid.UUID) -> None:
    _get(conversation_id)
    if runs.is_running(str(conversation_id)):
        raise HTTPException(409, "This chat is still answering. Stop it first, then delete it.")
    with transaction() as conn:
        paths = conn.execute(
            text("SELECT storage_path FROM files WHERE conversation_id = :id"), {"id": conversation_id}
        ).scalars().all()
        conn.execute(text("DELETE FROM conversations WHERE id = :id"), {"id": conversation_id})
    delete_history(str(conversation_id))
    for p in paths:
        delete_stored(p)


def _resolve(model: str, reasoning: str | None) -> tuple[str, str | None]:
    try:
        return model_catalog.resolve(model, reasoning)
    except model_catalog.OllamaUnavailable:
        log.exception("Ollama check failed")
        raise HTTPException(503, errors.OLLAMA_DOWN)
    except model_catalog.BadChoice as exc:
        raise HTTPException(400, str(exc))


def _choose(conv: dict, body: MessageIn) -> tuple[str, str | None]:
    """The model and setting for this message: what the message names, else what the chat
    last used, else the defaults. A stored setting the model no longer offers falls back to
    the model's default."""
    model = body.model or conv.get("model") or get_settings().ollama_model
    if body.reasoning is not None:
        return _resolve(model, body.reasoning)
    stored = conv.get("reasoning") if model == conv.get("model") else None
    try:
        return _resolve(model, stored)
    except HTTPException:
        if stored is None:
            raise
        return _resolve(model, None)


def _save_choice(conversation_id: uuid.UUID, model: str | None, reasoning: str | None) -> None:
    with transaction() as conn:
        conn.execute(text("UPDATE conversations SET model = :m, reasoning = :r WHERE id = :id"),
                     {"id": conversation_id, "m": model, "r": reasoning})


@router.patch("/{conversation_id}", response_model=Conversation)
def update_settings(conversation_id: uuid.UUID, body: ChatSettings) -> dict:
    """Save the model and setting picked for this chat (the next messages use them).
    model None = the default model; reasoning None = that model's default setting."""
    _get(conversation_id)
    model, reasoning = _resolve(body.model or get_settings().ollama_model, body.reasoning)
    _save_choice(conversation_id, body.model and model, reasoning if body.reasoning is not None else None)
    return _get(conversation_id)


def _touch(conversation_id: uuid.UUID, first_text: str) -> None:
    """Bump the chat to the top of the list; its first message becomes its title."""
    with transaction() as conn:
        conn.execute(
            text("UPDATE conversations SET updated_at = now(), title = COALESCE(title, :t) WHERE id = :id"),
            {"id": conversation_id, "t": first_text[:80]},
        )


@router.post("/{conversation_id}/messages", response_model=MessageOut)
def send_message(conversation_id: uuid.UUID, body: MessageIn) -> dict:
    """Send a message and wait for the whole answer (used by scripts and tests; the UI streams)."""
    conv = _get(conversation_id)
    model, reasoning = _choose(conv, body)
    content = body.content.strip()
    with _one_turn(conversation_id):
        ids = link_attachments(conversation_id, body.attachment_ids)
        _touch(conversation_id, content)
        _save_choice(conversation_id, model, reasoning)
        try:
            return run_turn(str(conversation_id), content, model, ids, reasoning)
        except Exception as exc:
            log.exception("turn failed for %s", conversation_id)
            raise HTTPException(503 if isinstance(exc, httpx.ConnectError) else 500, errors.answer_error(exc))


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


KEEPALIVE = ": keep-alive\n\n"  # an SSE comment: ignored by the browser


def _error_text(exc: Exception) -> str:
    return errors.answer_error(exc)  # the details are logged by app.agent.runs


def _follow(run: runs.Run) -> StreamingResponse:
    """Stream a run's events from its start. Closing the page only ends this reader: the
    run carries on and is saved."""

    def events():
        yield _sse("run", {"started_at": run.started_at, "question": run.question})
        for item in run.follow():
            yield KEEPALIVE if item is None else _sse(*item)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/{conversation_id}/messages/stream")
def stream_message(conversation_id: uuid.UUID, body: MessageIn) -> StreamingResponse:
    """Send a message and receive the answer as Server-Sent Events while it is produced:
    `run` {started_at, question}, `status` {text}, `token` {text}, `reset` {}, then
    `done` {answer, sources, model, reasoning, seconds} or `error` {message}.
    The answer is produced on the server whether or not this stream stays open."""
    conv = _get(conversation_id)
    model, reasoning = _choose(conv, body)
    content = body.content.strip()
    key = str(conversation_id)
    try:
        run = runs.reserve(key, content)
    except runs.ChatBusy:
        raise HTTPException(409, "This chat is still answering. Wait for the answer, or stop it, then send again.")
    try:
        ids = link_attachments(conversation_id, body.attachment_ids)
        _touch(conversation_id, content)
        _save_choice(conversation_id, model, reasoning)
    except Exception:
        runs.release(run)
        raise
    runs.start(
        run,
        lambda r: stream_turn(key, content, model, ids, should_stop=lambda: r.stop_requested, reasoning=reasoning),
        on_error=_error_text,
        on_end=lambda: _touch(conversation_id, content),
    )
    return _follow(run)


@router.get("/{conversation_id}/stream")
def follow_answer(conversation_id: uuid.UUID) -> StreamingResponse:
    """Follow the answer being produced in this chat, from its start (for a reloaded page).
    404 if the chat is not answering."""
    run = runs.get_run(str(conversation_id))
    if run is None:
        raise HTTPException(404, "This chat is not answering")
    return _follow(run)


@router.post("/{conversation_id}/stop", status_code=202)
def stop_answer(conversation_id: uuid.UUID) -> dict:
    """Stop the answer being produced: the text so far is kept as the answer."""
    run = runs.get_run(str(conversation_id))
    if run is None:
        return {"stopping": False}
    run.stop()
    return {"stopping": True}
