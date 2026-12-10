"""Chat attachments: parsers, upload API, chat-only tools and isolation (no LLM needed)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from app.agent import tools as agent_tools
from app.agent.graph import _config, compact_history, get_graph, get_history, with_attachments
from app.agent.prompts import build_system_prompt
from app.api.conversations import link_attachments
from app.config import get_settings
from app.ingestion.parsers import get_parser
from app.main import app

client = TestClient(app)


def cfg(conversation_id: str) -> dict:
    return {"configurable": {"thread_id": conversation_id}}


@pytest.fixture
def conversation():
    cid = client.post("/conversations", json={"title": "pytest attachments"}).json()["id"]
    yield cid
    client.delete(f"/conversations/{cid}")


def upload(cid: str, *items: tuple[str, bytes], send: bool = True):
    """Upload into the chat's composer and (by default) send the files with a message, as the
    UI does; until they are sent the assistant cannot see them."""
    r = client.post(f"/conversations/{cid}/attachments", files=[("files", (n, b)) for n, b in items])
    if send and r.status_code == 201:
        link_attachments(uuid.UUID(cid), [f["id"] for f in r.json()])
    return r


def add_turn(cid: str, *messages) -> None:
    """Write messages into the saved chat state directly (no LLM)."""
    get_graph(get_settings().ollama_model).update_state(_config(cid), {"messages": list(messages)}, as_node="agent")


# ---------------------------------------------------------------- parsers
def test_pdf_docx_csv_parsers(samples_dir, answer_key):
    pdf = get_parser("pdf")(samples_dir / "acme_msa_summary.pdf")
    assert "net 45 days" in pdf.text and "90 days written notice" in pdf.text and "--- Page 1 ---" in pdf.text

    docx = get_parser("docx")(samples_dir / "board_update_q4.docx")
    assert docx.text.startswith("# Q4 2026 Board Update")
    assert "Second FPGA supplier | Arjun Mehta | Feb 2027" in docx.text

    csv = get_parser("csv")(samples_dir / "regional_budget_2027.csv")
    rows = csv.sheets[0].rows
    assert sum(r["budget_2027_usd"] for r in rows) == answer_key["q9_attachments"]["csv_total_budget"]


def test_semicolon_csv_and_text(tmp_path):
    p = tmp_path / "eu.csv"
    p.write_text("Land;Umsatz\nDE;100\nFR;200\n", encoding="utf-8")
    sheet = get_parser("csv")(p).sheets[0]
    assert [c.key for c in sheet.columns] == ["land", "umsatz"] and sheet.rows[1]["umsatz"] == 200

    t = tmp_path / "notes.txt"
    t.write_bytes("Caf\xe9 notes".encode("cp1252"))  # not UTF-8: falls back cleanly
    assert get_parser("txt")(t).text == "Café notes"


def test_pdf_without_text_reports_error(tmp_path):
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    p = tmp_path / "scan.pdf"
    with p.open("wb") as fh:
        w.write(fh)
    result = get_parser("pdf")(p)
    assert result.text == "" and "scanned" in result.errors[0]


# ---------------------------------------------------------------- upload API
def test_upload_all_types(conversation, samples_dir):
    files = [(n, (samples_dir / n).read_bytes()) for n in ("acme_msa_summary.pdf", "board_update_q4.docx", "regional_budget_2027.csv")]
    files.append(("photo.png", b"\x89PNG\r\n\x1a\nfake"))
    files.append(("scan.pdf", b"%PDF-1.4 not really a pdf"))
    r = upload(conversation, *files)
    assert r.status_code == 201, r.text
    status = {f["original_name"]: f["status"] for f in r.json()}
    assert status == {
        "acme_msa_summary.pdf": "ready", "board_update_q4.docx": "ready", "regional_budget_2027.csv": "ready",
        "photo.png": "failed", "scan.pdf": "failed",
    }
    png = next(f for f in r.json() if f["original_name"] == "photo.png")
    assert "Unsupported" in png["error"]

    conv = client.get(f"/conversations/{conversation}").json()
    assert len(conv["attachments"]) == 5


def test_attachments_never_reach_the_drive(conversation):
    name = "chat_only_secret_report.csv"
    upload(conversation, (name, b"Item,Amount\nA,1\nB,2\n"))
    # No Drive listing, dataset tool or system-prompt dataset list mentions the chat file.
    for d in client.get("/datasets").json():
        assert all(f["original_name"] != name for f in client.get(f"/datasets/{d['id']}/files").json())
        assert name not in agent_tools.list_snapshots.invoke({"dataset": d["name"]})
    assert name not in agent_tools.list_datasets.invoke({})
    prompt = build_system_prompt(None)
    assert name not in prompt


# ---------------------------------------------------------------- chat tools
def test_chat_tools_read_and_query(conversation, samples_dir, answer_key):
    upload(conversation, *[(n, (samples_dir / n).read_bytes())
                           for n in ("acme_msa_summary.pdf", "board_update_q4.docx", "regional_budget_2027.csv")])
    c = cfg(conversation)

    listing = agent_tools.list_chat_files.invoke({}, config=c)
    assert "acme_msa_summary.pdf" in listing and "query_chat_data" in listing and "TABLE" in listing

    pdf = agent_tools.read_chat_file.invoke({"file_name": "acme msa"}, config=c)
    assert "net 45" in pdf and "[End of file]" in pdf

    memo = agent_tools.read_chat_file.invoke({"file_name": "board_update_q4.docx"}, config=c)
    assert "1,240 employees" in memo

    # Two spreadsheets in one chat are NOT stacked: tables are prefixed by file name.
    top = agent_tools.query_chat_data.invoke(
        {"sql": "SELECT region FROM regional_budget_2027 ORDER BY budget_2027_usd DESC LIMIT 1"}, config=c
    )
    assert answer_key["q9_attachments"]["csv_largest_budget_region"] in top

    prompt = build_system_prompt(conversation)
    assert "acme_msa_summary.pdf" in prompt and "regional_budget_2027.csv" in prompt


def test_read_chat_file_pages_through_long_text(conversation):
    long_text = ("line of text\n" * 2000).encode()
    upload(conversation, ("long.txt", long_text))
    c = cfg(conversation)
    first = agent_tools.read_chat_file.invoke({"file_name": "long.txt"}, config=c)
    assert f"offset={agent_tools.READ_CHUNK_CHARS}" in first
    second = agent_tools.read_chat_file.invoke({"file_name": "long.txt", "offset": 24000}, config=c)
    assert "[End of file]" in second


def test_two_spreadsheets_get_file_prefixed_tables(conversation, samples_dir):
    upload(conversation,
           ("orders_2026-12-08.xlsx", (samples_dir / "orders_2026-12-08.xlsx").read_bytes()),
           ("regional_budget_2027.csv", (samples_dir / "regional_budget_2027.csv").read_bytes()))
    listing = agent_tools.list_chat_files.invoke({}, config=cfg(conversation))
    assert "TABLE orders_2026_12_08_orders" in listing
    assert "TABLE regional_budget_2027  " in listing


def test_chats_are_isolated(samples_dir):
    a = client.post("/conversations", json={}).json()["id"]
    b = client.post("/conversations", json={}).json()["id"]
    try:
        upload(a, ("acme_msa_summary.pdf", (samples_dir / "acme_msa_summary.pdf").read_bytes()))
        assert "acme_msa_summary.pdf" in agent_tools.list_chat_files.invoke({}, config=cfg(a))
        assert agent_tools.list_chat_files.invoke({}, config=cfg(b)) == "No files are attached to this chat."
        assert "No readable attached file" in agent_tools.read_chat_file.invoke({"file_name": "acme_msa_summary.pdf"}, config=cfg(b))
        assert "acme_msa_summary.pdf" not in build_system_prompt(b)
    finally:
        client.delete(f"/conversations/{a}")
        client.delete(f"/conversations/{b}")


def test_delete_attachment_and_conversation_remove_files(samples_dir):
    cid = client.post("/conversations", json={}).json()["id"]
    before = {p.name for p in get_settings().data_path.iterdir()}
    files = upload(cid, ("a.pdf", (samples_dir / "acme_msa_summary.pdf").read_bytes()),
                   ("b.csv", (samples_dir / "regional_budget_2027.csv").read_bytes()), send=False).json()
    assert len({p.name for p in get_settings().data_path.iterdir()} - before) == 2

    # A file still in the composer can be removed ...
    assert client.delete(f"/conversations/{cid}/attachments/{files[0]['id']}").status_code == 204
    assert len(client.get(f"/conversations/{cid}/attachments").json()) == 1
    # ... one that was sent is part of the chat and goes only with the chat.
    link_attachments(uuid.UUID(cid), [files[1]["id"]])
    assert client.delete(f"/conversations/{cid}/attachments/{files[1]['id']}").status_code == 409
    assert client.delete(f"/conversations/{cid}").status_code == 204
    assert {p.name for p in get_settings().data_path.iterdir()} == before


# ---------------------------------------------------------------- files belong to a message
def test_waiting_files_are_invisible_until_sent(conversation, samples_dir):
    r = upload(conversation, ("acme_msa_summary.pdf", (samples_dir / "acme_msa_summary.pdf").read_bytes()), send=False)
    fid = r.json()[0]["id"]
    assert r.json()[0]["message_index"] is None
    conv = client.get(f"/conversations/{conversation}").json()
    assert [f["id"] for f in conv["staged"]] == [fid]
    assert agent_tools.list_chat_files.invoke({}, config=cfg(conversation)) == "No files are attached to this chat."
    assert "acme_msa_summary.pdf" not in build_system_prompt(conversation)

    assert link_attachments(uuid.UUID(conversation), [fid]) == [fid]
    assert client.get(f"/conversations/{conversation}").json()["staged"] == []
    assert "attached with the user's message 1" in build_system_prompt(conversation)


def test_cannot_send_another_chats_file(samples_dir):
    a = client.post("/conversations", json={}).json()["id"]
    b = client.post("/conversations", json={}).json()["id"]
    try:
        fid = upload(a, ("x.txt", b"secret"), send=False).json()[0]["id"]
        r = client.post(f"/conversations/{b}/messages", json={"content": "read it", "attachment_ids": [fid]})
        assert r.status_code == 400
    finally:
        client.delete(f"/conversations/{a}")
        client.delete(f"/conversations/{b}")


def test_history_shows_files_on_the_message_they_came_with(conversation, samples_dir):
    add_turn(conversation, HumanMessage("Hi"), AIMessage("Hello!"))
    fid = upload(conversation, ("acme_msa_summary.pdf", (samples_dir / "acme_msa_summary.pdf").read_bytes()),
                 send=False).json()[0]["id"]
    link_attachments(uuid.UUID(conversation), [fid])  # second message -> index 1
    add_turn(conversation, HumanMessage("Summarise this", additional_kwargs={"attachment_ids": [fid]}),
             AIMessage("It is an MSA."))

    msgs = get_history(conversation)
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert msgs[0]["attachments"] == []
    assert [f["name"] for f in msgs[2]["attachments"]] == ["acme_msa_summary.pdf"]
    assert msgs[2]["content"] == "Summarise this"  # the stored message is only what the user typed
    assert msgs[3]["sources"] == [{"kind": "file", "name": "acme_msa_summary.pdf"}]


def test_file_content_goes_into_its_own_message_only(conversation, samples_dir):
    fid = upload(conversation, ("acme_msa_summary.pdf", (samples_dir / "acme_msa_summary.pdf").read_bytes()),
                 send=False).json()[0]["id"]
    link_attachments(uuid.UUID(conversation), [fid])
    first = [HumanMessage("Summarise this", additional_kwargs={"attachment_ids": [fid]})]
    sent = with_attachments(conversation, compact_history(first))
    assert "[Files attached to this message]" in sent[0].content and "net 45" in sent[0].content
    assert sent[0].content.endswith("Summarise this")

    later = [*first, AIMessage("It is an MSA with net 45 terms."), HumanMessage("And the fee?")]
    sent = with_attachments(conversation, compact_history(later))
    assert all("[Files attached to this message]" not in m.content for m in sent)  # not repeated later


def test_spreadsheet_attachment_gives_schema_and_sample_not_all_rows(conversation, samples_dir):
    fid = upload(conversation, ("regional_budget_2027.csv", (samples_dir / "regional_budget_2027.csv").read_bytes()),
                 send=False).json()[0]["id"]
    link_attachments(uuid.UUID(conversation), [fid])
    ctx = agent_tools.attachment_context(conversation, [fid])
    assert "TABLE regional_budget_2027" in ctx and "query_chat_data" in ctx and "First rows" in ctx


def test_long_text_attachment_is_cut_with_a_pointer_to_the_rest(conversation):
    fid = upload(conversation, ("long.txt", ("word " * 10_000).encode()), send=False).json()[0]["id"]
    link_attachments(uuid.UUID(conversation), [fid])
    ctx = agent_tools.attachment_context(conversation, [fid])
    assert f"only the first {agent_tools.ATTACH_TEXT_CHARS:,}" in ctx and len(ctx) < agent_tools.ATTACH_TEXT_CHARS + 500


# ---------------------------------------------------------------- preview / download
PNG = bytes.fromhex("89504e470d0a1a0a") + b"fake"


def test_file_content_download_and_text(conversation, samples_dir):
    pdf = (samples_dir / "acme_msa_summary.pdf").read_bytes()
    files = upload(conversation, ("acme_msa_summary.pdf", pdf), ("page.html", b"<script>alert(1)</script>"),
                   ("Bericht über €.txt", "Grüße".encode()), ("photo.png", PNG), send=False).json()
    ids = {f["original_name"]: f["id"] for f in files}

    # PDF: shown inline, byte for byte the original
    r = client.get(f"/files/{ids['acme_msa_summary.pdf']}/content")
    assert r.status_code == 200 and r.content == pdf
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"].startswith("inline;")
    assert r.headers["x-content-type-options"] == "nosniff"
    # ...and saved when asked
    r = client.get(f"/files/{ids['acme_msa_summary.pdf']}/content?download=true")
    assert r.headers["content-disposition"].startswith("attachment;")

    # HTML is never shown inline, and not as HTML
    r = client.get(f"/files/{ids['page.html']}/content")
    assert r.headers["content-disposition"].startswith("attachment;")
    assert "html" not in r.headers["content-type"]

    # A non-ASCII name survives the download
    r = client.get(f"/files/{ids['Bericht über €.txt']}/content?download=true")
    assert "filename*=UTF-8''Bericht%20%C3%BCber%20%E2%82%AC.txt" in r.headers["content-disposition"]

    # Extracted text for the panel
    t = client.get(f"/files/{ids['acme_msa_summary.pdf']}/text").json()
    assert t["name"] == "acme_msa_summary.pdf" and t["char_count"] > 100 and not t["truncated"]
    assert client.get(f"/files/{ids['photo.png']}/text").status_code == 404
    r = client.get(f"/files/{ids['photo.png']}/content")
    assert r.headers["content-type"] == "image/png" and r.headers["content-disposition"].startswith("inline;")


def test_file_content_missing(conversation):
    assert client.get("/files/999999999/content").status_code == 404
    assert client.get("/files/999999999/text").status_code == 404
