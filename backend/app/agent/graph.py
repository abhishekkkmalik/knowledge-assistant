"""The agent: a small LangGraph loop  model -> tools -> model ... -> answer.

Chat state (every message, tool call and tool result) is saved by the Postgres
checkpointer under thread_id = conversation id, so a chat can be reopened and continued.
"""

import logging
import re
import time
from functools import lru_cache
from typing import Any, Callable

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_ollama import ChatOllama
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agent import models as model_catalog
from app.agent.prompts import build_system_prompt
from app.agent.sandbox import chat_tables
from app.agent.tools import TOOLS, all_datasets, attachment_context, chat_files
from app.config import get_settings

log = logging.getLogger(__name__)

FINAL_NUDGE = (
    "You have used the maximum number of tool calls for this question. "
    "Answer now using only the tool results above; say clearly if something could not be determined."
)
COULD_NOT_FINISH = (
    "I couldn't finish this answer within the steps I'm allowed for one question. "
    "Try asking something more specific, for example about one section or topic."
)


def final_answer(response: AIMessage) -> AIMessage:
    """The answer after the tool-call cap: text only. Models sometimes still write a tool call
    here (even with no tools bound); running it would loop until LangGraph's step limit."""
    if not response.tool_calls:
        return response
    return AIMessage(content=clean_text(response.content) or COULD_NOT_FINISH,
                     response_metadata=response.response_metadata, id=response.id)


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)
# Some models emit look-alike characters (non-breaking hyphen, narrow no-break space ...)
# that break copy/paste and search; map them to plain ones.
_LOOKALIKES = str.maketrans({"‐": "-", "‑": "-", "−": "-", " ": " ", " ": " ", " ": " "})


# ---------------------------------------------------------------- checkpointer
@lru_cache
def get_checkpointer() -> PostgresSaver:
    pool = ConnectionPool(
        conninfo=get_settings().psycopg_conninfo,
        max_size=10,  # several chats can be answering at once
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    return PostgresSaver(pool)


# ---------------------------------------------------------------- graph
def _tool_rounds_this_turn(messages: list[BaseMessage]) -> int:
    rounds = 0
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            break
        if isinstance(msg, AIMessage) and msg.tool_calls:
            rounds += 1
    return rounds


def compact_history(messages: list[BaseMessage]) -> list[BaseMessage]:
    """What the model is sent: earlier turns as question + final answer only, the current
    turn in full. Old tool calls and results (often big tables) are dropped, so a long chat
    doesn't re-send them on every round; the tools can fetch the data again if needed.
    The checkpointer still stores everything."""
    last_human = next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), None)
    if last_human is None:
        return list(messages)
    earlier: list[BaseMessage] = []
    for msg in messages[:last_human]:
        if isinstance(msg, HumanMessage):
            earlier.append(HumanMessage(content=msg.content))  # attached file content is not repeated
        elif isinstance(msg, AIMessage) and not msg.tool_calls and msg.content:
            earlier.append(AIMessage(content=msg.content))  # without hidden reasoning / metadata
    return [*earlier, *messages[last_human:]]


def with_attachments(conversation_id: str, messages: list[BaseMessage]) -> list[BaseMessage]:
    """Put the content of the files sent with the CURRENT message into that message. It is
    built when the prompt is built, not stored, so the saved chat holds only what the user typed."""
    idx = next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), None)
    if idx is None:
        return messages
    ids = messages[idx].additional_kwargs.get("attachment_ids") or []
    context = attachment_context(conversation_id, ids) if ids else ""
    if not context:
        return messages
    expanded = HumanMessage(content=f"{context}\n\n[Message]\n{messages[idx].content}")
    return [*messages[:idx], expanded, *messages[idx + 1:]]


def ollama_options(model: str, reasoning: str | None = None) -> dict:
    """Options for a model. num_ctx must be identical for every request to a model (a
    different one makes Ollama reload it); reasoning is the user's setting for the chat
    (see app.agent.models) and can change freely. None = the default from the settings."""
    settings = get_settings()
    opts: dict[str, Any] = {"num_ctx": settings.ollama_num_ctx, "keep_alive": settings.ollama_keep_alive}
    if reasoning is not None:
        opts["reasoning"] = model_catalog.to_option(model, reasoning)
    elif model.startswith("gpt-oss"):
        if settings.ollama_reasoning:
            opts["reasoning"] = settings.ollama_reasoning
    elif settings.ollama_think_other in ("on", "off"):
        opts["reasoning"] = settings.ollama_think_other == "on"
    return opts


@lru_cache
def get_graph(model: str, reasoning: str | None = None):
    settings = get_settings()
    llm = ChatOllama(model=model, base_url=settings.ollama_base_url, temperature=0, **ollama_options(model, reasoning))
    llm_with_tools = llm.bind_tools(TOOLS)

    def agent(state: MessagesState, config: RunnableConfig) -> dict:
        conversation_id = config["configurable"]["thread_id"]
        messages = with_attachments(conversation_id, compact_history(state["messages"]))
        history = [SystemMessage(build_system_prompt(conversation_id)), *messages]
        if _tool_rounds_this_turn(state["messages"]) >= settings.agent_max_tool_rounds:
            response = final_answer(llm.invoke([*history, SystemMessage(FINAL_NUDGE)]))
        else:
            response = llm_with_tools.invoke(history)
        return {"messages": [response]}

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode(TOOLS, handle_tool_errors=True))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: END})
    builder.add_edge("tools", "agent")
    return builder.compile(checkpointer=get_checkpointer())


def loaded_models() -> list[str]:
    try:
        resp = httpx.get(f"{get_settings().ollama_base_url}/api/ps", timeout=5)
        return [m["name"] for m in resp.json().get("models", [])]
    except Exception:
        return []


def warm_model(model: str) -> None:
    """Load a model into memory with the same settings the chat uses, so the next message
    doesn't wait for it. An empty prompt makes Ollama load the model and return."""
    settings = get_settings()
    opts = ollama_options(model)
    started = time.perf_counter()
    try:
        httpx.post(
            f"{settings.ollama_base_url}/api/generate",
            json={"model": model, "prompt": "", "keep_alive": opts["keep_alive"], "options": {"num_ctx": opts["num_ctx"]}},
            timeout=300,
        ).raise_for_status()
        log.info("Model %s loaded in %.1fs", model, time.perf_counter() - started)
    except Exception as exc:
        log.warning("Could not pre-load model %s: %s", model, exc)


def _config(conversation_id: str) -> dict:
    max_rounds = get_settings().agent_max_tool_rounds
    return {"configurable": {"thread_id": str(conversation_id)}, "recursion_limit": 2 * max_rounds + 6}


# ---------------------------------------------------------------- turning messages into UI shape
def clean_text(content: Any) -> str:
    if isinstance(content, list):  # some models return content blocks
        content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return _THINK.sub("", content or "").translate(_LOOKALIKES).strip()


_READ_HEADER = re.compile(r'^"(.+?)", characters ')
_WORDS = re.compile(r"[a-z_][a-z0-9_]*")
_DATA_TOOLS = {"query_data", "list_snapshots"}


def sources_for(trace: list[dict], attached: list[dict], tables: dict[str, dict],
                dataset_names: dict[str, str] | None = None) -> list[dict]:
    """What an answer was based on, for the UI: dataset and file NAMES only (never SQL).
    Files sent with the question count, plus every data tool call that succeeded."""
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, name: str | None) -> None:
        if name and (kind, name) not in seen:
            seen.add((kind, name))
            out.append({"kind": kind, "name": name})

    for f in attached:
        add("file", f["name"])
    for step in trace:
        result = step.get("result") or ""
        if not result or result.startswith(("SQL error", "Error", "No ", "Dataset")):
            continue  # a failed call was not a source
        tool, args = step["tool"], step.get("args") or {}
        if tool in _DATA_TOOLS:
            raw = str(args.get("dataset", ""))
            add("dataset", (dataset_names or {}).get(_alnum(raw), raw))
        elif tool == "read_chat_file":
            m = _READ_HEADER.match(result)
            add("file", m.group(1) if m else args.get("file_name"))
        elif tool == "query_chat_data":
            words = set(_WORDS.findall(str(args.get("sql", "")).lower()))
            for table, info in tables.items():
                if table.lower() in words:
                    add("file", info["file_name"])
    return out


def _alnum(s: str) -> str:
    return "".join(ch for ch in s.lower() if ch.isalnum())


def to_ui_messages(messages: list[BaseMessage], files_by_index: dict[int, list[dict]] | None = None,
                   tables: dict[str, dict] | None = None, dataset_names: dict[str, str] | None = None) -> list[dict]:
    """Group raw graph messages into chat bubbles: user (+ the files sent with it) and
    assistant (+ sources; the raw tool trace is kept for evaluation, not for the UI)."""
    files_by_index = files_by_index or {}
    out: list[dict] = []
    trace: list[dict] = []
    pending: dict[str, dict] = {}
    attached: list[dict] = []
    user_index = -1
    asked: dict = {}
    for msg in messages:
        if isinstance(msg, HumanMessage):
            user_index += 1
            attached = files_by_index.get(user_index, [])
            out.append({"role": "user", "content": clean_text(msg.content), "attachments": attached})
            asked = msg.additional_kwargs or {}
            trace, pending = [], {}
        elif isinstance(msg, AIMessage) and msg.tool_calls:
            for call in msg.tool_calls:
                step = {"tool": call["name"], "args": call["args"], "result": None}
                trace.append(step)
                pending[call["id"]] = step
        elif isinstance(msg, ToolMessage):
            step = pending.get(msg.tool_call_id)
            if step is not None:
                step["result"] = clean_text(msg.content)
        elif isinstance(msg, AIMessage):
            out.append({"role": "assistant", "content": clean_text(msg.content), "trace": trace,
                        "sources": sources_for(trace, attached, tables or {}, dataset_names),
                        "model": (msg.response_metadata or {}).get("model") or asked.get("model"),
                        "reasoning": asked.get("reasoning")})
            trace, pending = [], {}
    return out


def _chat_context(conversation_id: str) -> dict:
    """Everything to_ui_messages needs about a chat's files and the Drive's dataset names."""
    by_index: dict[int, list[dict]] = {}
    for f in chat_files(conversation_id):
        by_index.setdefault(f["message_index"], []).append(
            {"id": f["id"], "name": f["original_name"], "file_type": f["file_type"],
             "size_bytes": f["size_bytes"], "status": f["status"]})
    return {
        "files_by_index": by_index,
        "tables": chat_tables(conversation_id),
        "dataset_names": {_alnum(d["name"]): d["name"] for d in all_datasets()},
    }


def llm_stats(messages: list[BaseMessage]) -> dict:
    """Where the time went in one turn, from Ollama's own per-call timings (nanoseconds)."""
    calls = [m.response_metadata for m in messages if isinstance(m, AIMessage) and m.response_metadata]

    def total(key: str) -> int:
        return sum(int(c.get(key) or 0) for c in calls)

    return {
        "llm_calls": len(calls),
        "load_s": round(total("load_duration") / 1e9, 1),
        "prompt_tokens": total("prompt_eval_count"),
        "prompt_s": round(total("prompt_eval_duration") / 1e9, 1),
        "output_tokens": total("eval_count"),
        "output_s": round(total("eval_duration") / 1e9, 1),
    }


# ---------------------------------------------------------------- public API
def _human(text_in: str, attachment_ids: list[int] | None, model: str | None = None,
           reasoning: str | None = None) -> HumanMessage:
    """The user's message, with the files sent with it and the model + setting it was asked with."""
    extra: dict[str, Any] = {"attachment_ids": attachment_ids} if attachment_ids else {}
    if model:
        extra["model"] = model
    if reasoning:
        extra["reasoning"] = reasoning
    return HumanMessage(text_in, additional_kwargs=extra)


def _turn_result(conversation_id: str, messages: list[BaseMessage], model: str, elapsed: float) -> dict:
    ui = to_ui_messages(messages, **_chat_context(conversation_id))
    reply = ui[-1] if ui and ui[-1]["role"] == "assistant" else None
    last_human = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    stats = llm_stats(messages[last_human:])
    log.info("turn %s model=%s %.1fs %s", conversation_id, model, elapsed, stats)
    return {
        "answer": reply["content"] if reply else "",
        "sources": reply["sources"] if reply else [],
        "trace": reply["trace"] if reply else [],
        "model": model,
        "reasoning": reply.get("reasoning") if reply else None,
        "seconds": round(elapsed, 1),
        "stats": stats,
    }


def run_turn(conversation_id: str, text_in: str, model: str | None = None,
             attachment_ids: list[int] | None = None, reasoning: str | None = None) -> dict:
    model = model or get_settings().ollama_model
    started = time.perf_counter()
    result = get_graph(model, reasoning).invoke(
        {"messages": [_human(text_in, attachment_ids, model, reasoning)]}, _config(conversation_id))
    return _turn_result(conversation_id, result["messages"], model, time.perf_counter() - started)


def status_for_call(call: dict) -> str:
    """What the UI shows while a tool runs: what is being looked at, never the query."""
    args = call.get("args") or {}
    name = call.get("name")
    if name in ("query_data", "describe_dataset", "list_snapshots"):
        return f"Looking at {args.get('dataset') or 'the data'}…"
    if name == "read_chat_file":
        return f"Reading {args.get('file_name') or 'the attached file'}…"
    if name in ("query_chat_data", "list_chat_files"):
        return "Looking at the attached files…"
    return "Working…"


STOPPED_NOTE = "_Stopped._"


class StopTurn(Exception):
    """Raised inside the model call when the user stops the answer."""


class _StopHandler(BaseCallbackHandler):
    """Aborts the model call as soon as a stop is requested: raised from the token callback,
    it ends the Ollama request mid-answer (closing the graph stream instead would wait for the
    whole answer to finish)."""

    raise_error = True

    def __init__(self, should_stop: Callable[[], bool]) -> None:
        self.should_stop = should_stop

    def _check(self) -> None:
        if self.should_stop():
            raise StopTurn()

    def on_chat_model_start(self, *args: Any, **kwargs: Any) -> None:
        self._check()

    def on_llm_new_token(self, *args: Any, **kwargs: Any) -> None:
        self._check()


def stream_turn(conversation_id: str, text_in: str, model: str | None = None,
                attachment_ids: list[int] | None = None, should_stop: Callable[[], bool] | None = None,
                reasoning: str | None = None):
    """Run one turn and yield (event, data) pairs for the UI as it happens:
    status (what it is doing), token (answer text), reset (discard text streamed before a
    tool call), done (final answer + sources) or error.
    If should_stop() turns true, the turn ends early and the text written so far is saved as
    the answer (or a short "Stopped" note), so the chat stays question/answer shaped."""
    model = model or get_settings().ollama_model
    graph = get_graph(model, reasoning)
    config = _config(conversation_id)
    started = time.perf_counter()
    if model not in loaded_models():
        yield "status", {"text": f"Loading {model}… (the first answer after switching takes 15–25 s)"}
    else:
        yield "status", {"text": "Thinking…"}

    run_config = {**config, "callbacks": [_StopHandler(should_stop)]} if should_stop else config
    stream = graph.stream({"messages": [_human(text_in, attachment_ids, model, reasoning)]}, run_config,
                          stream_mode=["messages", "updates"])
    partial_text: list[str] = []
    stopped = False
    try:
        yield from _turn_events(stream, partial_text)
    except StopTurn:
        stopped = True
    if stopped:
        answer = "".join(partial_text).strip() or STOPPED_NOTE
        graph.update_state(config, {"messages": [AIMessage(answer)]}, as_node="agent")
        log.info("turn %s stopped by the user", conversation_id)
    messages = graph.get_state(config).values["messages"]
    yield "done", _turn_result(conversation_id, messages, model, time.perf_counter() - started)


def _turn_events(stream, partial_text: list[str]):
    """UI events from the graph stream; partial_text collects the answer text shown so far."""
    streamed_text = False
    for mode, chunk in stream:
        if mode == "messages":
            msg, meta = chunk
            if meta.get("langgraph_node") != "agent" or not isinstance(msg, AIMessageChunk):
                continue
            piece = msg.content if isinstance(msg.content, str) else clean_text(msg.content)
            if piece:
                streamed_text = True
                piece = piece.translate(_LOOKALIKES)
                partial_text.append(piece)
                yield "token", {"text": piece}
        elif mode == "updates":
            for node, update in (chunk or {}).items():
                if node != "agent" or not update:
                    continue
                for m in update.get("messages", []):
                    if isinstance(m, AIMessage) and m.tool_calls:
                        if streamed_text:
                            yield "reset", {}
                            streamed_text = False
                            partial_text.clear()
                        for call in m.tool_calls:
                            yield "status", {"text": status_for_call(call)}


def user_message_count(conversation_id: str) -> int:
    state = get_graph(get_settings().ollama_model).get_state(_config(conversation_id))
    messages = state.values.get("messages", []) if state and state.values else []
    return sum(isinstance(m, HumanMessage) for m in messages)


def get_history(conversation_id: str) -> list[dict]:
    state = get_graph(get_settings().ollama_model).get_state(_config(conversation_id))
    if not (state and state.values):
        return []
    return to_ui_messages(state.values.get("messages", []), **_chat_context(conversation_id))


def delete_history(conversation_id: str) -> None:
    get_checkpointer().delete_thread(str(conversation_id))
