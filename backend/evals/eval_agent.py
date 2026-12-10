"""Run demo questions 1-8 against one or more models and score them with the answer key.

Each question runs in a fresh conversation. A check passes when the expected facts
(numbers within 0.5%, names) appear in the answer. Results go to docs/eval-results.md.

    cd backend
    .venv\\Scripts\\python evals\\eval_agent.py --models llama3.1:8b gpt-oss:20b
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
KEY = json.loads((ROOT / "samples" / "answer_key.json").read_text(encoding="utf-8"))
OUT = ROOT / "docs" / "eval-results.md"


_LOOKALIKES = str.maketrans({"‐": "-", "‑": "-", "−": "-", " ": " ", " ": " ", " ": " "})


def normalize(text: str) -> str:
    return (text or "").translate(_LOOKALIKES)


def numbers_in(text: str) -> list[float]:
    found = []
    for m in re.finditer(r"-?\$?\d[\d,]*(?:\.\d+)?\s*(%|k|K|m|M|million)?", text):
        raw = m.group(0)
        suffix = (m.group(1) or "").lower()
        num = re.sub(r"[^\d.\-]", "", raw.replace(suffix, "") if suffix else raw)
        try:
            value = float(num)
        except ValueError:
            continue
        if suffix == "k":
            value *= 1_000
        elif suffix in ("m", "million"):
            value *= 1_000_000
        found.append(value)
    return found


def has_number(text: str, expected: float, tol: float = 0.005) -> bool:
    return any(abs(n - expected) <= abs(expected) * tol + 0.01 for n in numbers_in(text))


def has_percent(text: str, fraction: float) -> bool:
    return has_number(text, round(fraction * 100, 1), tol=0.01) or has_number(text, fraction, tol=0.01)


def has_text(text: str, needle: str) -> bool:
    return needle.lower() in text.lower()


q4 = KEY["q4_revenue_by_region_per_snapshot"]
q5 = KEY["q5_deals_moved_stage_8_to_9"]
QUESTIONS = [
    ("What's the total revenue in the latest Exec Sales Report?",
     [("total $1,594,300", lambda a: has_number(a, KEY["q1_total_revenue_latest"]))]),
    ("Which region has the lowest target attainment right now?",
     [("EMEA", lambda a: has_text(a, KEY["q2_lowest_attainment_region_latest"]["region"])),
      ("20.3%", lambda a: has_percent(a, KEY["q2_lowest_attainment_region_latest"]["attainment"]))]),
    ("How did EMEA revenue change from 7 Dec to 9 Dec?",
     [("329,400 -> 366,100", lambda a: has_number(a, 329400) and has_number(a, 366100)),
      ("+36,700 or +11.1%", lambda a: has_number(a, 36700) or has_percent(a, KEY["q3_emea_revenue_change_7_to_9"]["change_pct"]))]),
    ("Show revenue by region for every snapshot, as a table.",
     [(f"all 12 values", lambda a: all(has_number(a, v, tol=0.0001) for day in q4.values() for v in day.values()))]),
    ("Which pipeline deals moved stage between 8 Dec and 9 Dec?",
     [(f"all {len(q5)} deal IDs", lambda a: all(has_text(a, m["deal_id"]) for m in q5)),
      ("no extra deals", lambda a: len(set(re.findall(r"D-\d{4}", a)) - {m["deal_id"] for m in q5}) == 0)]),
    ("What were total orders and revenue across all days in Daily Orders?",
     [("62 orders", lambda a: has_number(a, KEY["q6_daily_orders_all_days"]["orders"], tol=0)),
      ("$1,292,095", lambda a: has_number(a, KEY["q6_daily_orders_all_days"]["revenue"]))]),
    ("Which product sold the most units on 9 Dec in Daily Orders?",
     [("Signal Analyzer S9", lambda a: has_text(a, KEY["q7_top_product_by_units_dec_9"]["product"])),
      ("78 units", lambda a: has_number(a, KEY["q7_top_product_by_units_dec_9"]["units"], tol=0))]),
    ("What's the forecast for APAC?",
     [("$1,225,000", lambda a: has_number(a, KEY["q8_apac_forecast"]["value"])),
      ("mentions 9 Dec", lambda a: bool(re.search(r"2026-12-09|9(th)?\s*Dec|Dec(ember)?\s*9|09[-/ ]12", a, re.I)))]),
]


A9 = KEY["q9_attachments"]
ATTACHMENT_QUESTIONS = [
    ("What are the payment terms and the termination notice period in the attached agreement?",
     [("net 45", lambda a: has_number(a, 45, tol=0)), ("90 days", lambda a: has_number(a, 90, tol=0))]),
    ("According to the board update, what was the headcount and what supply risk is mentioned?",
     [("1,240", lambda a: has_number(a, A9["docx_headcount"], tol=0)), ("6 weeks / FPGA", lambda a: has_text(a, "FPGA") and has_number(a, 6, tol=0))]),
    ("Which region has the largest 2027 budget in the attached CSV, and what is the total 2027 budget?",
     [("NA", lambda a: bool(re.search(r"\bNA\b", a))), ("$26,500,000", lambda a: has_number(a, A9["csv_total_budget"]))]),
    ("Compare APAC's 2027 budget in the attached CSV with APAC's latest month-to-date revenue in the Exec Sales Report.",
     [("budget $6,900,000", lambda a: has_number(a, 6_900_000)), ("revenue $355,600", lambda a: has_number(a, 355_600))]),
    # Asked after re-opening the chat: must remember which agreement "that agreement" is.
    ("And what is the annual fee in that agreement?",
     [("$480,000", lambda a: has_number(a, A9["pdf_annual_fee"]))]),
]


def run_attachments(client: httpx.Client, model: str) -> list[dict]:
    conv = client.post("/conversations", json={"title": f"eval attachments {model}"}).raise_for_status().json()
    files = [("files", (n, (ROOT / "samples" / n).read_bytes())) for n in A9["files"]]
    uploaded = client.post(f"/conversations/{conv['id']}/attachments", files=files).raise_for_status().json()
    print("  attached:", ", ".join(f"{f['original_name']}={f['status']}" for f in uploaded))
    out = []
    for i, (question, checks) in enumerate(ATTACHMENT_QUESTIONS, start=1):
        if i == len(ATTACHMENT_QUESTIONS):
            history = client.get(f"/conversations/{conv['id']}").raise_for_status().json()["messages"]
            print(f"  re-opened chat: {len(history)} messages in saved history")
        r = client.post(f"/conversations/{conv['id']}/messages", json={"content": question, "model": model}).raise_for_status().json()
        passed = [(label, bool(fn(normalize(r["answer"])))) for label, fn in checks]
        ok = all(p for _, p in passed)
        out.append({"q": f"A{i}", "question": question, "answer": r["answer"], "seconds": r["seconds"],
                    "tools": [t["tool"] for t in r["trace"]], "checks": passed, "ok": ok})
        print(f"A{i} {'PASS' if ok else 'FAIL'} {r['seconds']:>6.1f}s  tools={len(r['trace'])}  "
              + ", ".join(f"{l}:{'ok' if p else 'x'}" for l, p in passed))
    client.delete(f"/conversations/{conv['id']}")
    return out


def run(api: str, models: list[str], attachments: bool = False, skip_drive: bool = False) -> None:
    results = {m: [] for m in models}
    with httpx.Client(base_url=api, timeout=900) as client:
        for model in models:
            print(f"\n=== {model}")
            for i, (question, checks) in enumerate([] if skip_drive else QUESTIONS, start=1):
                conv = client.post("/conversations", json={"title": f"eval {model} Q{i}"}).raise_for_status().json()
                try:
                    r = client.post(f"/conversations/{conv['id']}/messages",
                                    json={"content": question, "model": model}).raise_for_status().json()
                    answer, seconds, tools = r["answer"], r["seconds"], [t["tool"] for t in r["trace"]]
                except Exception as exc:
                    answer, seconds, tools = f"ERROR: {exc}", 0.0, []
                passed = [(label, bool(fn(normalize(answer)))) for label, fn in checks]
                ok = all(p for _, p in passed)
                results[model].append({"q": f"Q{i}", "question": question, "answer": answer, "seconds": seconds,
                                       "tools": tools, "checks": passed, "ok": ok})
                print(f"Q{i} {'PASS' if ok else 'FAIL'} {seconds:>6.1f}s  tools={len(tools)}  "
                      + ", ".join(f"{l}:{'ok' if p else 'x'}" for l, p in passed))
                client.delete(f"/conversations/{conv['id']}")
            if attachments:
                print("  -- chat attachments (one conversation)")
                results[model] += run_attachments(client, model)

    n = len(results[models[0]])
    lines = [f"# Agent evaluation ({datetime.now():%Y-%m-%d %H:%M})", "",
             "Q = Drive questions (fresh chat each). A = chat-attachment questions (one chat; A5 asked after re-opening it).", "",
             "| # | Question | " + " | ".join(models) + " |",
             "|---|---|" + "---|" * len(models)]
    for i in range(n):
        cells = [f"{'✅' if results[m][i]['ok'] else '❌'} {results[m][i]['seconds']:.0f}s, {len(results[m][i]['tools'])} tools"
                 for m in models]
        lines.append(f"| {results[models[0]][i]['q']} | {results[models[0]][i]['question']} | " + " | ".join(cells) + " |")
    lines.append("| | **Score / avg time** | " + " | ".join(
        f"**{sum(r['ok'] for r in results[m])}/{n}**, {sum(r['seconds'] for r in results[m]) / max(n, 1):.0f}s avg"
        for m in models) + " |")
    lines += ["", "## Answers", ""]
    for m in models:
        lines.append(f"### {m}")
        for r in results[m]:
            checks = ", ".join(f"{l} {'✅' if p else '❌'}" for l, p in r["checks"])
            lines += [f"**{r['q']}. {r['question']}** ({r['seconds']:.0f}s; tools: {' → '.join(r['tools']) or 'none'}; {checks})",
                      "", "> " + r["answer"].replace("\n", "\n> "), ""]
    out = OUT.with_name("eval-results-attachments.md") if skip_drive else OUT
    out.parent.mkdir(parents=True, exist_ok=True)  # docs/ is not in git
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {out}")
    for m in models:
        print(f"{m}: {sum(r['ok'] for r in results[m])}/{n}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://127.0.0.1:8000")
    p.add_argument("--models", nargs="+", default=["gpt-oss:20b"])
    p.add_argument("--attachments", action="store_true", help="also run the chat-attachment scenario")
    p.add_argument("--skip-drive", action="store_true", help="skip the 8 Drive questions")
    a = p.parse_args()
    run(a.api, a.models, attachments=a.attachments, skip_drive=a.skip_drive)
