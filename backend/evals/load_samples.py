"""Load the sample files into the running API (creates the two datasets if missing).

    cd backend
    .venv\\Scripts\\python evals\\load_samples.py [--api http://127.0.0.1:8000]
"""

import argparse
import time
from pathlib import Path

import httpx

SAMPLES = Path(__file__).resolve().parents[2] / "samples"
DATASETS = [
    ("Exec Sales Report",
     "Daily executive sales snapshot: Summary KPIs, revenue vs target by region, and the deal pipeline. "
     "Each file is the full month-to-date report as of its snapshot date.",
     "exec_sales_report_*.xlsx"),
    ("Daily Orders",
     "Daily order log. Each file contains only that day's new orders; together they form the full history.",
     "orders_*.xlsx"),
]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def main(api: str) -> None:
    with httpx.Client(base_url=api, timeout=60) as client:
        existing = {d["name"]: d for d in client.get("/datasets").raise_for_status().json()}
        for name, description, pattern in DATASETS:
            ds = existing.get(name) or client.post(
                "/datasets", json={"name": name, "description": description}
            ).raise_for_status().json()
            paths = sorted(SAMPLES.glob(pattern))
            files = [("files", (p.name, p.read_bytes(), XLSX)) for p in paths]
            results = client.post(f"/datasets/{ds['id']}/files", files=files).raise_for_status().json()
            for r in results:
                print(f"  {name:<18} {r['original_name']:<36} {r['snapshot_date']}  {r['status']}")

        # Wait for background parsing to finish.
        for _ in range(30):
            pending = [
                f for d in client.get("/datasets").json()
                for f in client.get(f"/datasets/{d['id']}/files").json() if f["status"] == "processing"
            ]
            if not pending:
                break
            time.sleep(0.5)

        print()
        for d in client.get("/datasets").json():
            print(f"{d['name']}: {d['file_count']} files, latest snapshot {d['latest_snapshot']}")
            for f in client.get(f"/datasets/{d['id']}/files").json():
                sheets = ", ".join(f"{s['sheet_name']}({s['row_count']})" for s in f["sheets"])
                print(f"   {f['snapshot_date']}  {f['status']:<8} {sheets}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    main(parser.parse_args().api)
