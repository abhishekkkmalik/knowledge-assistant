"""Agent tests that don't need the LLM: tools, message grouping, conversations API (LLM stubbed)."""

import time
import uuid

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import text

from app.agent import tools as agent_tools
from app.agent.graph import (
    compact_history,
    llm_stats,
    ollama_options,
    sources_for,
    status_for_call,
    to_ui_messages,
)
from app.agent.prompts import build_system_prompt
from app.config import get_settings
from app.db import transaction
from app.main import app


def _name(dataset_id: int) -> str:
    with transaction() as conn:
        return conn.execute(text("SELECT name FROM datasets WHERE id = :id"), {"id": dataset_id}).scalar_one()


# ---------------------------------------------------------------- tools
def test_resolve_dataset_is_forgiving(exec_dataset):
    name = _name(exec_dataset)
    assert agent_tools.resolve_dataset(name.upper())["id"] == exec_dataset
    assert agent_tools.resolve_dataset(name.replace("-", " "))["id"] == exec_dataset
    with pytest.raises(agent_tools.DatasetNotFound) as exc:
        agent_tools.resolve_dataset("no such dataset at all")
    assert "Available datasets" in str(exc.value)


def test_describe_dataset_tool(exec_dataset):
    out = agent_tools.describe_dataset.invoke({"dataset": _name(exec_dataset)})
    assert "TABLE regional_sales" in out
    assert "Sample rows of regional_sales" in out
    assert "forecast_usd" in out


def test_query_data_tool_success_and_error(exec_dataset):
    name = _name(exec_dataset)
    ok = agent_tools.query_data.invoke({"dataset": name, "sql": "SELECT count(*) AS n FROM pipeline"})
    assert "n" in ok and "120" in ok
    bad = agent_tools.query_data.invoke({"dataset": name, "sql": "SELECT * FROM exec_sales_report"})
    assert bad.startswith("SQL error")
    assert "TABLE regional_sales" in bad  # error tells the model the real names
    blocked = agent_tools.query_data.invoke({"dataset": name, "sql": "DROP TABLE pipeline"})
    assert "Only read-only SELECT" in blocked


def test_list_tools(exec_dataset):
    name = _name(exec_dataset)
    assert name in agent_tools.list_datasets.invoke({})
    snaps = agent_tools.list_snapshots.invoke({"dataset": name})
    assert "2026-12-07" in snaps and "Regional Sales (4 rows)" in snaps


def test_system_prompt_lists_datasets(exec_dataset):
    prompt = build_system_prompt()
    assert _name(exec_dataset) in prompt
    assert "2026-12-09" in prompt


def test_system_prompt_is_general_purpose():
    prompt = build_system_prompt()
    assert "helpful general assistant" in prompt
    assert "without any tools" in prompt
    assert "Excel reports" not in prompt


def test_list_datasets_is_not_offered_to_the_model():
    names = {t.name for t in agent_tools.TOOLS}
    assert "list_datasets" not in names
    assert {"describe_dataset", "query_data", "read_chat_file", "query_chat_data"} <= names


# ---------------------------------------------------------------- what the model is sent
def test_compact_history_keeps_earlier_answers_and_the_current_turn():
    msgs = [
        HumanMessage("q1"),
        AIMessage("", tool_calls=[{"name": "query_data", "args": {"sql": "SELECT 1"}, "id": "c1"}]),
        ToolMessage("big table", tool_call_id="c1"),
        AIMessage("answer 1", additional_kwargs={"reasoning_content": "secret thoughts"}),
        HumanMessage("q2"),
        AIMessage("", tool_calls=[{"name": "query_data", "args": {"sql": "SELECT 2"}, "id": "c2"}]),
        ToolMessage("current result", tool_call_id="c2"),
    ]
    out = compact_history(msgs)
    assert [type(m).__name__ for m in out] == ["HumanMessage", "AIMessage", "HumanMessage", "AIMessage", "ToolMessage"]
    assert out[1].content == "answer 1" and not out[1].additional_kwargs  # reasoning dropped
    assert out[-1].content == "current result"  # the current turn stays complete
    assert "big table" not in [m.content for m in out]


def test_ollama_options_reasoning_only_for_gpt_oss():
    assert ollama_options("gpt-oss:20b")["reasoning"] == get_settings().ollama_reasoning
    assert "reasoning" not in ollama_options("llama3.1:8b")
    assert ollama_options("llama3.1:8b")["keep_alive"] == "24h"
    assert ollama_options("gpt-oss:20b")["num_ctx"] == ollama_options("llama3.1:8b")["num_ctx"]


def test_llm_stats_sums_ollama_timings():
    msgs = [
        HumanMessage("q"),
        AIMessage("", tool_calls=[{"name": "x", "args": {}, "id": "1"}],
                  response_metadata={"load_duration": 2_000_000_000, "prompt_eval_count": 100, "eval_count": 10}),
        AIMessage("done", response_metadata={"prompt_eval_count": 50, "eval_count": 20, "eval_duration": 1_500_000_000}),
    ]
    s = llm_stats(msgs)
    assert s == {"llm_calls": 2, "load_s": 2.0, "prompt_tokens": 150, "prompt_s": 0.0, "output_tokens": 30, "output_s": 1.5}


# ---------------------------------------------------------------- message grouping
def test_to_ui_messages_groups_tool_calls_into_trace():
    msgs = [
        HumanMessage("q1"),
        AIMessage("", tool_calls=[{"name": "describe_dataset", "args": {"dataset": "X"}, "id": "c1"}]),
        ToolMessage("schema...", tool_call_id="c1"),
        AIMessage("", tool_calls=[{"name": "query_data", "args": {"dataset": "X", "sql": "SELECT 1"}, "id": "c2"}]),
        ToolMessage("1", tool_call_id="c2"),
        AIMessage("<think>hmm</think>The answer is 1 (D‑1001, 2026‑12‑09)."),
        HumanMessage("q2"),
        AIMessage("No tools needed."),
    ]
    ui = to_ui_messages(msgs)
    assert [m["role"] for m in ui] == ["user", "assistant", "user", "assistant"]
    assert ui[1]["content"] == "The answer is 1 (D-1001, 2026-12-09)."
    assert [t["tool"] for t in ui[1]["trace"]] == ["describe_dataset", "query_data"]
    assert ui[1]["trace"][1]["result"] == "1"
    assert ui[3]["trace"] == []


# ---------------------------------------------------------------- conversations API (LLM stubbed)
@pytest.fixture
def client(monkeypatch):
    import app.api.conversations as conv_api

    monkeypatch.setattr(conv_api, "_resolve", lambda model, reasoning: (model, reasoning))
    monkeypatch.setattr(
        conv_api, "run_turn",
        lambda cid, text_in, model, attachment_ids=None, reasoning=None: {
            "answer": f"echo: {text_in}", "trace": [], "model": model or "stub", "seconds": 0.0},
    )
    return TestClient(app)


def test_conversation_lifecycle(client):
    conv = client.post("/conversations", json={}).json()
    cid = conv["id"]
    assert conv["title"] is None

    r = client.post(f"/conversations/{cid}/messages", json={"content": "How much revenue?"})
    assert r.status_code == 200 and r.json()["answer"] == "echo: How much revenue?"

    listed = {c["id"]: c for c in client.get("/conversations").json()}
    assert listed[cid]["title"] == "How much revenue?"  # first message becomes the title

    assert client.get(f"/conversations/{cid}").status_code == 200
    assert client.delete(f"/conversations/{cid}").status_code == 204
    assert client.get(f"/conversations/{cid}").status_code == 404


def test_unknown_conversation_404(client):
    assert client.post(f"/conversations/{uuid.uuid4()}/messages", json={"content": "hi"}).status_code == 404


def _event_names(body: str) -> list[str]:
    return [b.split("\n")[0].removeprefix("event: ") for b in body.strip().split("\n\n") if b.startswith("event:")]


def _wait_free(cid: str, seconds: float = 5.0) -> None:
    from app.agent import runs
    end = time.time() + seconds
    while runs.is_running(cid) and time.time() < end:
        time.sleep(0.02)


def test_stream_endpoint_sends_server_sent_events(client, monkeypatch):
    import app.api.conversations as conv_api
    from app.agent import runs

    def fake_stream(cid, text_in, model, attachment_ids=None, should_stop=None, reasoning=None):
        yield "status", {"text": "Thinking…"}
        yield "token", {"text": "Hel"}
        yield "token", {"text": "lo"}
        yield "done", {"answer": "Hello", "sources": [], "model": "stub", "seconds": 0.1}

    monkeypatch.setattr(conv_api, "stream_turn", fake_stream)
    cid = client.post("/conversations", json={}).json()["id"]
    try:
        r = client.post(f"/conversations/{cid}/messages/stream", json={"content": "Hi"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        assert _event_names(r.text) == ["run", "status", "token", "token", "done"]
        assert '"answer": "Hello"' in r.text and '"question": "Hi"' in r.text
        assert not runs.is_running(cid)  # the chat is free again once `done` is sent
    finally:
        client.delete(f"/conversations/{cid}")


def test_stream_endpoint_reports_errors_as_events(client, monkeypatch):
    import app.api.conversations as conv_api
    from app.agent import runs

    def broken(cid, text_in, model, attachment_ids=None, should_stop=None, reasoning=None):
        yield "status", {"text": "Thinking…"}
        raise RuntimeError("model crashed")

    monkeypatch.setattr(conv_api, "stream_turn", broken)
    cid = client.post("/conversations", json={}).json()["id"]
    try:
        r = client.post(f"/conversations/{cid}/messages/stream", json={"content": "Hi"})
        assert "event: error" in r.text and "Something went wrong while answering" in r.text
        assert "model crashed" not in r.text  # no exception text in the UI
        assert not runs.is_running(cid)
    finally:
        client.delete(f"/conversations/{cid}")


def test_one_answer_at_a_time_per_chat(client):
    from app.agent import runs

    cid = client.post("/conversations", json={}).json()["id"]
    run = runs.reserve(cid, "x")  # pretend an answer is running
    try:
        assert client.post(f"/conversations/{cid}/messages", json={"content": "x"}).status_code == 409
        assert client.post(f"/conversations/{cid}/messages/stream", json={"content": "x"}).status_code == 409
        assert client.get(f"/conversations/{cid}").json()["answering"] is True
        assert client.delete(f"/conversations/{cid}").status_code == 409  # stop it first
    finally:
        runs.release(run)
        client.delete(f"/conversations/{cid}")


def test_answer_keeps_running_without_a_reader_and_can_be_followed_again(client, monkeypatch):
    """The reload gap: closing the page must not lose the answer, and a reloaded page can
    follow the run from its start."""
    import threading
    import app.api.conversations as conv_api

    gate = threading.Event()
    finished = threading.Event()

    def slow(cid, text_in, model, attachment_ids=None, should_stop=None, reasoning=None):
        yield "token", {"text": "part one, "}
        gate.wait(5)
        yield "token", {"text": "part two"}
        finished.set()
        yield "done", {"answer": "part one, part two", "sources": [], "model": "stub", "seconds": 0.1}

    monkeypatch.setattr(conv_api, "stream_turn", slow)
    cid = client.post("/conversations", json={}).json()["id"]
    try:
        # the first page opens the stream and goes away after the first event
        with client.stream("POST", f"/conversations/{cid}/messages/stream", json={"content": "Hi"}) as r:
            assert r.status_code == 200
            next(r.iter_lines())
        assert client.get(f"/conversations/{cid}").json()["answering"] is True
        # the reloaded page follows the same run from the start
        with client.stream("GET", f"/conversations/{cid}/stream") as again:
            assert again.status_code == 200
            gate.set()
            body = "".join(again.iter_text())
        assert _event_names(body) == ["run", "token", "token", "done"]
        assert finished.is_set()
        _wait_free(cid)
        assert client.get(f"/conversations/{cid}/stream").status_code == 404  # nothing running now
        assert client.get(f"/conversations/{cid}").json()["answering"] is False
    finally:
        gate.set()
        _wait_free(cid)
        client.delete(f"/conversations/{cid}")


def test_stop_ends_the_run(client, monkeypatch):
    import app.api.conversations as conv_api

    def endless(cid, text_in, model, attachment_ids=None, should_stop=None, reasoning=None):
        while not should_stop():
            yield "token", {"text": "."}
            time.sleep(0.01)
        yield "done", {"answer": "...", "sources": [], "model": "stub", "seconds": 0.1}

    monkeypatch.setattr(conv_api, "stream_turn", endless)
    cid = client.post("/conversations", json={}).json()["id"]
    try:
        with client.stream("POST", f"/conversations/{cid}/messages/stream", json={"content": "Hi"}) as r:
            next(r.iter_lines())
        assert client.post(f"/conversations/{cid}/stop").json() == {"stopping": True}
        _wait_free(cid)
        assert client.get(f"/conversations/{cid}").json()["answering"] is False
        assert client.post(f"/conversations/{cid}/stop").json() == {"stopping": False}
    finally:
        _wait_free(cid)
        client.delete(f"/conversations/{cid}")


def test_run_follow_replays_and_sends_keepalives():
    import threading
    from app.agent.runs import Run

    run = Run("c", "q")
    run.push("token", {"text": "a"})
    got = []

    def later():
        time.sleep(0.15)
        run.push("token", {"text": "b"})
        run.finish()

    threading.Thread(target=later).start()
    for item in run.follow(keepalive=0.05):
        got.append(item)
    assert got[0] == ("token", {"text": "a"}) and got[-1] == ("token", {"text": "b"})
    assert None in got  # keep-alive while waiting


def test_stream_turn_stop_saves_partial_answer(monkeypatch):
    """Stopping keeps the text written so far as the answer."""
    from langchain_core.messages import AIMessage, AIMessageChunk
    import app.agent.graph as g

    saved = {}

    class FakeGraph:
        def stream(self, inp, config, stream_mode):
            stop = config["callbacks"][0]  # the stop handler aborts the model call

            def gen():
                for piece in ["Partial ", "answer", " never seen"]:
                    stop.on_llm_new_token(piece)
                    yield "messages", (AIMessageChunk(content=piece), {"langgraph_node": "agent"})
            return gen()

        def update_state(self, config, values, as_node):
            saved["msg"] = values["messages"][0]

        def get_state(self, config):
            class S:
                values = {"messages": [saved["msg"]]}
            return S()

    monkeypatch.setattr(g, "get_graph", lambda model, reasoning=None: FakeGraph())
    monkeypatch.setattr(g, "loaded_models", lambda: ["stub"])
    monkeypatch.setattr(g, "_turn_result", lambda cid, msgs, model, el: {"answer": msgs[-1].content})
    count = {"n": 0}

    def should_stop():
        count["n"] += 1
        return count["n"] > 2  # stop before the third piece

    events = list(g.stream_turn("c", "q", "stub", None, should_stop=should_stop))
    assert isinstance(saved["msg"], AIMessage) and saved["msg"].content == "Partial answer"
    assert events[-1] == ("done", {"answer": "Partial answer"})


def test_stop_handler_aborts_a_real_graph_run(monkeypatch):
    """The stop callback's exception gets out of LangGraph (not swallowed or retried)."""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage
    from langgraph.graph import START, MessagesState, StateGraph
    import app.agent.graph as g

    model = GenericFakeChatModel(messages=iter([AIMessage("one two three four five six")]))
    builder = StateGraph(MessagesState)
    builder.add_node("agent", lambda state: {"messages": [model.invoke(state["messages"])]})
    builder.add_edge(START, "agent")
    graph = builder.compile()
    tokens = {"n": 0}

    def should_stop():  # asked once at the start of the call and once per token
        tokens["n"] += 1
        return tokens["n"] > 3

    with pytest.raises(g.StopTurn):
        for _ in graph.stream({"messages": [("user", "hi")]}, {"callbacks": [g._StopHandler(should_stop)]},
                              stream_mode=["messages"]):
            pass
    assert tokens["n"] == 4  # the model call ended at the stop, not at the end of the answer


# ---------------------------------------------------------------- sources and status (no SQL in the UI)
def test_sources_are_names_only_and_skip_failed_calls():
    trace = [
        {"tool": "describe_dataset", "args": {"dataset": "exec sales report"}, "result": "TABLE ..."},
        {"tool": "query_data", "args": {"dataset": "x", "sql": "SELECT bad"}, "result": "SQL error: ..."},
        {"tool": "query_data", "args": {"dataset": "exec sales report", "sql": "SELECT 1"}, "result": "n\n1"},
        {"tool": "read_chat_file", "args": {"file_name": "acme"}, "result": '"acme_msa.pdf", characters 0-10 of 10\n...'},
        {"tool": "query_chat_data", "args": {"sql": "SELECT * FROM budget_2027"}, "result": "a | b"},
    ]
    tables = {"budget_2027": {"file_id": 1, "file_name": "budget 2027.csv", "sheet_name": "budget"}}
    names = {"execsalesreport": "Exec Sales Report"}
    out = sources_for(trace, [{"name": "notes.txt"}], tables, names)
    assert out == [
        {"kind": "file", "name": "notes.txt"},
        {"kind": "dataset", "name": "Exec Sales Report"},
        {"kind": "file", "name": "acme_msa.pdf"},
        {"kind": "file", "name": "budget 2027.csv"},
    ]
    assert not any("SELECT" in s["name"] for s in out)


def test_status_text_never_contains_sql():
    s = status_for_call({"name": "query_data", "args": {"dataset": "Daily Orders", "sql": "SELECT secret"}})
    assert s == "Looking at Daily Orders…" and "SELECT" not in s
    assert status_for_call({"name": "read_chat_file", "args": {"file_name": "a.pdf"}}) == "Reading a.pdf…"


def test_empty_message_rejected(client):
    cid = client.post("/conversations", json={}).json()["id"]
    assert client.post(f"/conversations/{cid}/messages", json={"content": ""}).status_code == 422
    client.delete(f"/conversations/{cid}")


# ---------------------------------------------------------------- friendly errors, guaranteed end of turn
def test_final_answer_drops_tool_calls_after_the_cap():
    """After the tool-call cap a model may still ask for a tool; running it would loop until
    LangGraph's step limit (the "Recursion limit of 22" error users saw)."""
    from langchain_core.messages import AIMessage
    from app.agent.graph import COULD_NOT_FINISH, final_answer

    asked_again = AIMessage(content="", tool_calls=[{"name": "read_chat_file", "args": {"offset": 8000}, "id": "1"}])
    out = final_answer(asked_again)
    assert not out.tool_calls and out.content == COULD_NOT_FINISH
    partial = AIMessage(content="Here is what I found.", tool_calls=[{"name": "x", "args": {}, "id": "2"}])
    assert final_answer(partial).content == "Here is what I found." and not final_answer(partial).tool_calls
    plain = AIMessage(content="Done.")
    assert final_answer(plain) is plain


def test_answer_errors_are_plain_words():
    import httpx
    from langgraph.errors import GraphRecursionError
    from app import errors

    assert errors.answer_error(httpx.ConnectError("refused")) == errors.OLLAMA_DOWN
    assert errors.answer_error(GraphRecursionError("Recursion limit of 22 reached")) == errors.TOO_MANY_STEPS
    assert errors.answer_error(httpx.ReadTimeout("slow")) == errors.MODEL_TIMEOUT
    assert errors.answer_error(KeyError("messages")) == errors.ANSWER_FAILED


def test_validation_errors_are_plain_words(client):
    cid = client.post("/conversations", json={}).json()["id"]
    try:
        r = client.post(f"/conversations/{cid}/messages", json={"content": ""})
        assert r.status_code == 422 and r.json() == {"detail": "Your message is empty."}
        r = client.post(f"/conversations/{cid}/messages", json={"content": "x" * 9000})
        assert r.json()["detail"] == "Your message is too long (8,000 characters at most)."
        r = client.post(f"/conversations/{cid}/messages", json={})
        assert r.json()["detail"] == "Your message is missing."
    finally:
        client.delete(f"/conversations/{cid}")


def test_unexpected_errors_hide_the_exception(monkeypatch):
    import app.api.datasets as datasets_api
    from app import errors

    def boom(*a, **k):
        raise RuntimeError("psycopg.OperationalError: secret connection string")

    monkeypatch.setattr(datasets_api, "transaction", boom)
    r = TestClient(app, raise_server_exceptions=False).get("/datasets")
    assert r.status_code == 500 and r.json() == {"detail": errors.SERVER_ERROR}


# ---------------------------------------------------------------- model catalogue and per-chat settings
def _fake_ollama(monkeypatch, tags, shows):
    from app.agent import models as cat

    class R:
        def __init__(self, data): self.data = data
        def json(self): return self.data
        def raise_for_status(self): pass

    monkeypatch.setattr(cat.httpx, "get", lambda url, timeout=None: R({"models": tags}))
    monkeypatch.setattr(cat.httpx, "post", lambda url, json=None, timeout=None: R(shows[json["model"]]))
    cat._cache.clear()
    return cat


def test_model_catalogue_from_ollama(monkeypatch):
    def show(caps, family="x"):
        return {"capabilities": caps, "details": {"family": family, "parameter_size": "8B", "quantization_level": "Q4"},
                "model_info": {f"{family}.context_length": 8192}}
    cat = _fake_ollama(monkeypatch, [
        {"name": "gpt-oss:20b", "digest": "a"}, {"name": "qwen9:14b", "digest": "b"},
        {"name": "plain:7b", "digest": "c"}, {"name": "nomic-embed-text:latest", "digest": "d"},
        {"name": "big:cloud", "digest": "e"}, {"name": "far:latest", "digest": "f", "remote_host": "https://ollama.com"},
    ], {
        "gpt-oss:20b": show(["completion", "tools", "thinking"], "gpt-oss"),
        "qwen9:14b": show(["completion", "tools", "thinking"]),
        "plain:7b": show(["completion"]),
        "nomic-embed-text:latest": show(["embedding"]),
    })
    models = {m["name"]: m for m in cat.list_models()}
    # cloud and embedding models are left out; a new local model shows up with no config
    assert set(models) == {"gpt-oss:20b", "qwen9:14b", "plain:7b"}
    assert models["gpt-oss:20b"]["setting"]["choices"] == ["low", "medium", "high"]
    assert models["qwen9:14b"]["setting"]["kind"] == "thinking"
    assert models["qwen9:14b"]["context_length"] == 8192
    assert models["plain:7b"]["setting"] is None and not models["plain:7b"]["usable"]

    assert cat.resolve("gpt-oss:20b", "high") == ("gpt-oss:20b", "high")
    assert cat.resolve("qwen9:14b", None) == ("qwen9:14b", "on")
    for model, setting in [("gpt-oss:20b", "on"), ("qwen9:14b", "high"), ("plain:7b", None), ("missing:1b", None)]:
        with pytest.raises(cat.BadChoice):
            cat.resolve(model, setting)


def test_setting_reaches_ollama():
    assert ollama_options("gpt-oss:20b", "high")["reasoning"] == "high"
    assert ollama_options("gemma4:26b", "off")["reasoning"] is False
    assert ollama_options("gemma4:26b", "on")["reasoning"] is True
    # the context size never changes with the setting (a change would reload the model)
    assert ollama_options("gpt-oss:20b", "low")["num_ctx"] == ollama_options("gpt-oss:20b")["num_ctx"]


def test_answers_name_their_model_and_setting():
    from app.agent.graph import _human
    msgs = [_human("q", None, "gpt-oss:20b", "high"),
            AIMessage("a", response_metadata={"model": "gpt-oss:20b"})]
    ui = to_ui_messages(msgs)
    assert ui[1]["model"] == "gpt-oss:20b" and ui[1]["reasoning"] == "high"


def test_chat_keeps_its_model_and_setting(monkeypatch):
    import app.api.conversations as conv_api
    seen = []
    monkeypatch.setattr(conv_api.model_catalog, "resolve",
                        lambda model, reasoning: (model, reasoning or ("medium" if model.startswith("gpt-oss") else "on")))
    monkeypatch.setattr(conv_api, "run_turn", lambda cid, text_in, model, ids=None, reasoning=None: (
        seen.append((model, reasoning)) or {"answer": "ok", "trace": [], "model": model, "seconds": 0.0}))
    c = TestClient(app)
    cid = c.post("/conversations", json={}).json()["id"]
    try:
        # a new chat uses the defaults, and saves what it used
        c.post(f"/conversations/{cid}/messages", json={"content": "a"})
        assert seen[-1] == (get_settings().ollama_model, "medium")
        # picking a model and setting is saved straight away...
        r = c.patch(f"/conversations/{cid}", json={"model": "gemma4:26b", "reasoning": "off"})
        assert (r.json()["model"], r.json()["reasoning"]) == ("gemma4:26b", "off")
        # ...and later messages (and the reopened chat) keep it
        c.post(f"/conversations/{cid}/messages", json={"content": "b"})
        assert seen[-1] == ("gemma4:26b", "off")
        conv = c.get(f"/conversations/{cid}").json()
        assert (conv["model"], conv["reasoning"]) == ("gemma4:26b", "off")
        # a message can name its own; that becomes the chat's choice
        c.post(f"/conversations/{cid}/messages", json={"content": "c", "model": "gpt-oss:20b", "reasoning": "high"})
        c.post(f"/conversations/{cid}/messages", json={"content": "d"})
        assert seen[-1] == ("gpt-oss:20b", "high")
        listed = next(x for x in c.get("/conversations").json() if x["id"] == cid)
        assert listed["reasoning"] == "high"
    finally:
        c.delete(f"/conversations/{cid}")


def test_bad_setting_is_refused_in_plain_words(monkeypatch):
    import app.api.conversations as conv_api

    def refuse(model, reasoning):
        raise conv_api.model_catalog.BadChoice(f"That setting isn't available for {model}.")
    monkeypatch.setattr(conv_api.model_catalog, "resolve", refuse)
    c = TestClient(app)
    cid = c.post("/conversations", json={}).json()["id"]
    try:
        r = c.patch(f"/conversations/{cid}", json={"model": "gpt-oss:20b", "reasoning": "on"})
        assert r.status_code == 400 and r.json()["detail"] == "That setting isn't available for gpt-oss:20b."
    finally:
        c.delete(f"/conversations/{cid}")
