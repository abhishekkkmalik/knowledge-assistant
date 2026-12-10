"""Latency benchmark for the chat endpoint, using Ollama's own per-call timings.

Cases (plan, Step 1.1):
  1 cold      every model unloaded, then "Hi, how are you?" (pays the model load)
  2 greeting  warm "How are you?" in a new chat
  3 data      Q1 in a new chat
  4 follow-up a chat with Q4 and Q3 first, then "And what about LATAM?" (long history)
  5 switch    same chat, next question with the OTHER model
  6 back      same chat, next question with the default model again

Results go to docs/latency-results.json (keyed by --label) and a comparison table
across all labels to docs/latency.md. Only the chats this script creates are deleted.

    cd backend
    .venv\\Scripts\\python evals\\bench_latency.py --label baseline
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
JSON_OUT = ROOT / "docs" / "latency-results.json"
MD_OUT = ROOT / "docs" / "latency.md"
CASES = ["cold", "greeting", "data", "follow-up", "switch", "back"]
LABELS = {
    "cold": "First message, model not loaded",
    "greeting": "\"How are you?\" (warm)",
    "data": "Q1 total revenue (new chat)",
    "follow-up": "Follow-up after 2 data answers",
    "switch": "Next question on the other model",
    "back": "Next question back on the default model",
}


def loaded_models(ollama: str) -> list[str]:
    return [m["name"] for m in httpx.get(f"{ollama}/api/ps", timeout=10).json().get("models", [])]


def unload_all(ollama: str) -> None:
    for name in loaded_models(ollama):
        httpx.post(f"{ollama}/api/generate", json={"model": name, "keep_alive": 0}, timeout=60)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://127.0.0.1:8000/api")
    p.add_argument("--ollama", default="http://127.0.0.1:11434")
    p.add_argument("--label", required=True)
    p.add_argument("--no-unload", action="store_true",
                   help="don't unload models first: 'cold' is then the first message after a server (re)start")
    a = p.parse_args()

    created: list[str] = []
    results: dict[str, dict] = {}
    with httpx.Client(base_url=a.api, timeout=900) as client:
        models = client.get("/models").json()
        default = models["default"]
        other = next((m for m in models["installed"] if m != default), None)

        def chat() -> str:
            cid = client.post("/conversations", json={"title": f"bench {a.label}"}).raise_for_status().json()["id"]
            created.append(cid)
            return cid

        def ask(case: str, cid: str, text: str, model: str | None = None, record: bool = True) -> None:
            body = {"content": text, **({"model": model} if model else {})}
            r = client.post(f"/conversations/{cid}/messages", json=body).raise_for_status().json()
            if not record:
                print(f"  (setup) {r['seconds']:.1f}s", flush=True)
                return
            row = {"seconds": r["seconds"], "tools": len(r["trace"]), "model": r["model"],
                   **r.get("stats", {}), "loaded_after": loaded_models(a.ollama)}
            results[case] = row
            print(f"{case:<10} {row['seconds']:>6.1f}s  model={row['model']}  tools={row['tools']}  "
                  f"load={row.get('load_s')}s prompt={row.get('prompt_tokens')}tok/{row.get('prompt_s')}s "
                  f"output={row.get('output_tokens')}tok/{row.get('output_s')}s  loaded={row['loaded_after']}", flush=True)

        try:
            if not a.no_unload:
                unload_all(a.ollama)
            ask("cold", chat(), "Hi, how are you?")
            ask("greeting", chat(), "How are you?")
            ask("data", chat(), "What's the total revenue in the latest Exec Sales Report?")
            long_chat = chat()
            ask("follow-up", long_chat, "Show revenue by region for every snapshot, as a table.", record=False)
            ask("follow-up", long_chat, "How did EMEA revenue change from 7 Dec to 9 Dec?", record=False)
            ask("follow-up", long_chat, "And what about LATAM?")
            if other:
                ask("switch", long_chat, "And APAC?", model=other)
                ask("back", long_chat, "And NA?", model=default)
        finally:
            for cid in created:
                client.delete(f"/conversations/{cid}")

    all_runs = json.loads(JSON_OUT.read_text(encoding="utf-8")) if JSON_OUT.exists() else {}
    all_runs[a.label] = {"at": f"{datetime.now():%Y-%m-%d %H:%M}", "default": default, "other": other, "cases": results}
    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)  # docs/ is not in git
    JSON_OUT.write_text(json.dumps(all_runs, indent=2), encoding="utf-8")
    write_markdown(all_runs)
    print(f"\nWrote {JSON_OUT.name} and {MD_OUT.name}")


def write_markdown(all_runs: dict) -> None:
    labels = list(all_runs)
    lines = ["# Chat latency", "",
             "Total seconds per answer (tool calls in brackets). Measured by `evals/bench_latency.py`.", "",
             "| Case | " + " | ".join(f"{l} ({all_runs[l]['at']})" for l in labels) + " |",
             "|---|" + "---|" * len(labels)]
    for case in CASES:
        cells = []
        for l in labels:
            r = all_runs[l]["cases"].get(case)
            cells.append(f"{r['seconds']:.1f}s ({r['tools']})" if r else "—")
        lines.append(f"| {LABELS[case]} | " + " | ".join(cells) + " |")
    lines += ["", "## Breakdown (Ollama timings)", ""]
    for l in labels:
        lines += [f"### {l}", "", "| Case | Model | Load | Prompt tokens / s | Output tokens / s | LLM calls | Loaded after |",
                  "|---|---|---|---|---|---|---|"]
        for case in CASES:
            r = all_runs[l]["cases"].get(case)
            if r:
                lines.append(f"| {case} | {r['model']} | {r.get('load_s')}s | {r.get('prompt_tokens')} / {r.get('prompt_s')}s | "
                             f"{r.get('output_tokens')} / {r.get('output_s')}s | {r.get('llm_calls')} | {', '.join(r['loaded_after'])} |")
        lines.append("")
    MD_OUT.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
