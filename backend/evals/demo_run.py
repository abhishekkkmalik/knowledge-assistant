"""Step 11 demo run: the 10 demo questions of docs/excel-poc-plan.md section 7, asked the way
a user asks them in the UI (through the /api paths the browser uses), in a few ongoing chats.

The chats are kept, so they can be opened in the UI afterwards.

    phase a  Chat "Demo - Sales report":         Q1, Q2, Q4, Q3 (one ongoing chat)
             Chat "Demo - Pipeline and orders":  Q5, Q6, Q7, Q8 (one ongoing chat)
             Chat "Demo - Attached agreement":   attach acme_msa_summary.pdf, Q9 "Summarise this file."
             + isolation check: the attached file is not in any Drive dataset
    (restart the backend here)
    phase b  Reopen "Demo - Sales report" from saved state, Q10 "And what about LATAM?"
             Reopen "Demo - Attached agreement": attachment still there

    cd backend
    .venv\\Scripts\\python evals\\demo_run.py --phase a
    (restart run.ps1)
    .venv\\Scripts\\python evals\\demo_run.py --phase b      # writes docs/demo-results.md
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_agent import KEY, QUESTIONS, has_number, has_percent, has_text, normalize  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "data" / "demo_state.json"
OUT = ROOT / "docs" / "demo-results.md"

checks = {i + 1: c for i, (_, c) in enumerate(QUESTIONS)}
# Demo wording of Q7 (plan section 7): no dataset named, the agent has to work it out.
Q7_TEXT = "Which product sold the most units on 9 Dec?"
LATAM = KEY["q4_revenue_by_region_per_snapshot"]
latam_7, latam_9 = LATAM["2026-12-07"]["LATAM"], LATAM["2026-12-09"]["LATAM"]
A9 = KEY["q9_attachments"]

Q9 = ("Summarise this file.", [
    ("at least 3 of: net 45, 90 days, $480,000, 99.5%", lambda a: sum([
        has_number(a, 45, tol=0), has_number(a, 90, tol=0),
        has_number(a, A9["pdf_annual_fee"]), has_number(a, 99.5, tol=0.001)]) >= 3),
])
Q10 = ("And what about LATAM?", [
    (f"{latam_7:,.0f} -> {latam_9:,.0f}", lambda a: has_number(a, latam_7) and has_number(a, latam_9)),
    (f"+{latam_9 - latam_7:,.0f} or +{(latam_9 / latam_7 - 1):.1%}",
     lambda a: has_number(a, latam_9 - latam_7) or has_percent(a, latam_9 / latam_7 - 1)),
])


def ask(client: httpx.Client, conv_id: str, label: str, question: str, qchecks) -> dict:
    r = client.post(f"/conversations/{conv_id}/messages", json={"content": question}).raise_for_status().json()
    passed = [(name, bool(fn(normalize(r["answer"])))) for name, fn in qchecks]
    ok = all(p for _, p in passed)
    print(f"{label} {'PASS' if ok else 'FAIL'} {r['seconds']:>6.1f}s tools={len(r['trace'])}  "
          + ", ".join(f"{n}:{'ok' if p else 'x'}" for n, p in passed), flush=True)
    return {"label": label, "question": question, "answer": r["answer"], "seconds": r["seconds"],
            "tools": [t["tool"] for t in r["trace"]], "checks": passed, "ok": ok, "conversation": conv_id}


def new_chat(client: httpx.Client, title: str) -> str:
    return client.post("/conversations", json={"title": title}).raise_for_status().json()["id"]


def phase_a(client: httpx.Client) -> None:
    results, notes = [], []
    sales = new_chat(client, "Demo - Sales report")
    for n in (1, 2, 4, 3):
        results.append(ask(client, sales, f"Q{n}", QUESTIONS[n - 1][0], checks[n]))

    pipe = new_chat(client, "Demo - Pipeline and orders")
    for n in (5, 6, 7, 8):
        text = Q7_TEXT if n == 7 else QUESTIONS[n - 1][0]
        results.append(ask(client, pipe, f"Q{n}", text, checks[n]))

    attach = new_chat(client, "Demo - Attached agreement")
    name = "acme_msa_summary.pdf"
    up = client.post(f"/conversations/{attach}/attachments",
                     files=[("files", (name, (ROOT / "samples" / name).read_bytes(), "application/pdf"))]).raise_for_status().json()
    notes.append(f"Attached `{name}` to chat 3: status `{up[0]['status']}`.")
    results.append(ask(client, attach, "Q9", *Q9))

    drive_names = [f["original_name"] for d in client.get("/datasets").json()
                   for f in client.get(f"/datasets/{d['id']}/files").json()]
    isolated = name not in drive_names
    notes.append(f"Isolation: `{name}` {'is not' if isolated else 'IS'} listed in any Drive dataset "
                 f"({len(drive_names)} Drive files checked).")
    print(notes[-1])

    STATE.parent.mkdir(parents=True, exist_ok=True)  # data/ is not in git
    STATE.write_text(json.dumps({"sales": sales, "pipe": pipe, "attach": attach, "results": results,
                                 "notes": notes}, default=list), encoding="utf-8")
    print(f"\nPhase a done. Restart the backend, then run --phase b.  ({sum(r['ok'] for r in results)}/{len(results)} so far)")


def phase_b(client: httpx.Client) -> None:
    state = json.loads(STATE.read_text(encoding="utf-8"))
    results, notes = state["results"], state["notes"]

    history = client.get(f"/conversations/{state['sales']}").raise_for_status().json()["messages"]
    notes.append(f"After the backend restart, chat 1 reopened with {len(history)} saved messages.")
    print(notes[-1])
    results.append(ask(client, state["sales"], "Q10", *Q10))

    reopened = client.get(f"/conversations/{state['attach']}").raise_for_status().json()
    notes.append(f"After the restart, chat 3 still has its attachment(s): "
                 f"{', '.join(f['original_name'] for f in reopened['attachments']) or 'NONE'}.")
    print(notes[-1])

    order = {f"Q{i}": i for i in range(1, 11)}
    results.sort(key=lambda r: order[r["label"]])
    write_report(results, notes)
    STATE.unlink(missing_ok=True)


def write_report(results: list[dict], notes: list[str]) -> None:
    score = sum(r["ok"] for r in results)
    lines = [f"# Demo run, Step 11 ({datetime.now():%Y-%m-%d %H:%M})", "",
             f"**Score: {score}/{len(results)}** (target ≥ 8/10). Default model, asked through the UI's `/api` paths.",
             "The chats are kept in the app: *Demo - Sales report* (Q1–Q4, Q10), *Demo - Pipeline and orders* (Q5–Q8),",
             "*Demo - Attached agreement* (Q9). Q10 was asked after restarting the backend.", "",
             "| # | Question | Result | Time | Tool calls |", "|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['label']} | {r['question']} | {'✅' if r['ok'] else '❌'} | {r['seconds']:.0f}s | {len(r['tools'])} |")
    lines += ["", "## Checks", ""] + [f"- {n}" for n in notes] + ["", "## Answers", ""]
    for r in results:
        checks_txt = ", ".join(f"{n} {'✅' if p else '❌'}" for n, p in r["checks"])
        lines += [f"### {r['label']}. {r['question']}", "",
                  f"{r['seconds']:.0f}s · tools: {' → '.join(r['tools']) or 'none'} · {checks_txt}", "",
                  "> " + r["answer"].replace("\n", "\n> "), ""]
    OUT.parent.mkdir(parents=True, exist_ok=True)  # docs/ is not in git
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {OUT}: {score}/{len(results)}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://127.0.0.1:8000/api")
    p.add_argument("--phase", choices=["a", "b"], required=True)
    a = p.parse_args()
    with httpx.Client(base_url=a.api, timeout=900) as client:
        (phase_a if a.phase == "a" else phase_b)(client)
