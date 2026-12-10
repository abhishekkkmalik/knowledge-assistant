"""Generate sample Excel files for the POC, plus an answer key for checking the bot.

Creates in <project>/samples/:
  exec_sales_report_2026-12-07.xlsx, _08, _09   (daily snapshots, dataset "Exec Sales Report")
  orders_2026-12-08.xlsx, orders_2026-12-09.xlsx (daily increments, dataset "Daily Orders")
  answer_key.json                                (expected answers for the demo questions)

Deterministic (fixed seed), so the numbers are the same on every run.

    cd backend
    .venv\\Scripts\\python evals\\generate_samples.py
"""

import json
import random
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

OUT_DIR = Path(__file__).resolve().parents[2] / "samples"
SEED = 42

REGIONS = ["NA", "EMEA", "APAC", "LATAM"]
MONTHLY_TARGET = {"NA": 2_400_000, "EMEA": 1_800_000, "APAC": 1_500_000, "LATAM": 700_000}
STAGES_OPEN = ["Prospecting", "Qualification", "Proposal", "Negotiation"]
CUSTOMERS = [
    "Acme Corp", "Globex", "Initech", "Umbrella Ltd", "Stark Industries", "Wayne Enterprises",
    "Hooli", "Vandelay Imports", "Soylent Co", "Tyrell Corp", "Cyberdyne", "Wonka Industries",
    "Oscorp", "Massive Dynamic", "Gringotts", "Aperture Labs",
]
OWNERS = ["Priya Sharma", "Daniel Kim", "Sofia Rossi", "Arjun Mehta", "Emma Clarke", "Lucas Silva"]
PRODUCTS = {  # product: unit price (USD)
    "Oscilloscope X200": 4_200.0,
    "Signal Analyzer S9": 7_800.0,
    "Network Tester N5": 2_950.0,
    "Power Supply P30": 640.0,
    "Probe Kit K2": 185.0,
}

HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
TITLE_FONT = Font(bold=True, size=14)
USD = '"$"#,##0'
PCT = "0.0%"
DAYS = [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9)]


# ---------------------------------------------------------------- helpers
def write_header(ws, row: int, headers: list[str]) -> None:
    for col, text in enumerate(headers, start=1):
        cell = ws.cell(row=row, column=col, value=text)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")


def autosize(ws) -> None:
    merged = {c.coordinate for rng in ws.merged_cells.ranges for row in ws[rng.coord] for c in row}
    for col_idx, column_cells in enumerate(ws.columns, start=1):
        length = max(
            (len(str(c.value)) for c in column_cells if c.value is not None and c.coordinate not in merged),
            default=0,
        )
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(12, length + 2), 45)


# ---------------------------------------------------------------- exec sales data
def build_pipeline_history(rng: random.Random) -> list[list[dict]]:
    """Return one list of deals per day; deals move through stages over the days."""
    deals = []
    for i in range(1, 41):
        deals.append(
            {
                "deal_id": f"D-{1000 + i}",
                "customer": rng.choice(CUSTOMERS),
                "region": rng.choice(REGIONS),
                "stage": rng.choice(STAGES_OPEN + ["Closed Won", "Closed Lost"]),
                "amount": rng.randrange(20_000, 400_000, 5_000),
                "expected_close": date(2026, 12, 15) + timedelta(days=rng.randrange(0, 75)),
                "owner": rng.choice(OWNERS),
            }
        )

    history = [[dict(d) for d in deals]]
    for _ in DAYS[1:]:
        today = [dict(d) for d in history[-1]]
        for d in today:
            if d["stage"] in ("Closed Won", "Closed Lost"):
                continue
            if rng.random() < 0.3:  # ~30% of open deals move each day
                idx = STAGES_OPEN.index(d["stage"])
                if idx < len(STAGES_OPEN) - 1:
                    d["stage"] = STAGES_OPEN[idx + 1]
                else:
                    d["stage"] = "Closed Won" if rng.random() < 0.65 else "Closed Lost"
        history.append(today)
    return history


def build_regional_history(rng: random.Random) -> list[dict]:
    """Month-to-date revenue per region, growing each day."""
    revenue = {r: MONTHLY_TARGET[r] * rng.uniform(0.18, 0.30) for r in REGIONS}
    deals_won = {r: rng.randint(6, 18) for r in REGIONS}
    history = []
    for _ in DAYS:
        history.append(
            {r: {"revenue": round(revenue[r], -2), "deals_won": deals_won[r]} for r in REGIONS}
        )
        for r in REGIONS:
            revenue[r] *= rng.uniform(1.03, 1.09)
            deals_won[r] += rng.randint(0, 3)
    return history


def write_exec_report(day: date, idx: int, regional: dict, pipeline: list[dict]) -> dict:
    wb = Workbook()
    is_last = idx == len(DAYS) - 1

    # ---- Regional Sales
    ws_reg = wb.active
    ws_reg.title = "Regional Sales"
    won_header = "Deals Closed" if is_last else "Deals Won"  # renamed on the last day
    headers = ["Region", "Revenue (USD)", "Target (USD)", "Attainment %", won_header]
    if is_last:
        headers.append("Forecast (USD)")  # new column on the last day
    write_header(ws_reg, 1, headers)
    reg_rows = {}
    for r_i, region in enumerate(REGIONS, start=2):
        rev = regional[region]["revenue"]
        tgt = MONTHLY_TARGET[region]
        att = rev / tgt
        row = [region, rev, tgt, att, regional[region]["deals_won"]]
        forecast = None
        if is_last:
            forecast = round(rev * 1.0 / (day.day / 31), -3)  # naive month-end run-rate
            row.append(forecast)
        for c_i, val in enumerate(row, start=1):
            cell = ws_reg.cell(row=r_i, column=c_i, value=val)
            if c_i in (2, 3, 6):
                cell.number_format = USD
            if c_i == 4:
                cell.number_format = PCT
        reg_rows[region] = {
            "revenue": rev, "target": tgt, "attainment": round(att, 4),
            "deals_won": regional[region]["deals_won"], "forecast": forecast,
        }
    autosize(ws_reg)

    # ---- Pipeline
    ws_pipe = wb.create_sheet("Pipeline")
    write_header(ws_pipe, 1, ["Deal ID", "Customer", "Region", "Stage", "Amount (USD)", "Expected Close", "Owner"])
    for r_i, d in enumerate(pipeline, start=2):
        values = [d["deal_id"], d["customer"], d["region"], d["stage"], d["amount"], d["expected_close"], d["owner"]]
        for c_i, val in enumerate(values, start=1):
            cell = ws_pipe.cell(row=r_i, column=c_i, value=val)
            if c_i == 5:
                cell.number_format = USD
            if c_i == 6:
                cell.number_format = "dd-mmm-yyyy"
    autosize(ws_pipe)

    # ---- Summary (first sheet): merged title row + blank row above the headers
    total_revenue = sum(v["revenue"] for v in reg_rows.values())
    total_won = sum(v["deals_won"] for v in reg_rows.values())
    open_value = sum(d["amount"] for d in pipeline if d["stage"] in STAGES_OPEN)
    won = sum(1 for d in pipeline if d["stage"] == "Closed Won")
    lost = sum(1 for d in pipeline if d["stage"] == "Closed Lost")
    win_rate = won / (won + lost) if (won + lost) else 0.0

    ws_sum = wb.create_sheet("Summary", 0)
    ws_sum.merge_cells("A1:C1")
    ws_sum["A1"] = f"Executive Sales Summary – {day.strftime('%d %b %Y')}"
    ws_sum["A1"].font = TITLE_FONT
    # row 2 intentionally blank
    write_header(ws_sum, 3, ["Metric", "Value", "Comment"])
    summary_rows = [
        ("Total Revenue (USD)", total_revenue, USD, "Month to date, all regions"),
        ("Deals Won", total_won, None, "Month to date"),
        ("Open Pipeline Value (USD)", open_value, USD, "Deals not yet closed"),
        ("Win Rate %", win_rate, PCT, "Closed won / all closed deals in pipeline sheet"),
    ]
    for r_i, (metric, value, fmt, comment) in enumerate(summary_rows, start=4):
        ws_sum.cell(row=r_i, column=1, value=metric)
        cell = ws_sum.cell(row=r_i, column=2, value=value)
        if fmt:
            cell.number_format = fmt
        ws_sum.cell(row=r_i, column=3, value=comment)
    autosize(ws_sum)

    # ---- Extra quirks: a hidden helper sheet on day 2, an empty sheet on day 3
    if idx == 1:
        ws_hidden = wb.create_sheet("Lookup")
        ws_hidden.append(["Code", "Region"])
        for r in REGIONS:
            ws_hidden.append([r[:2], r])
        ws_hidden.sheet_state = "hidden"
    if is_last:
        wb.create_sheet("Notes")  # left empty on purpose

    path = OUT_DIR / f"exec_sales_report_{day.isoformat()}.xlsx"
    wb.save(path)
    return {
        "file": path.name,
        "total_revenue": total_revenue,
        "deals_won": total_won,
        "open_pipeline_value": open_value,
        "win_rate": round(win_rate, 4),
        "regional": reg_rows,
    }


# ---------------------------------------------------------------- daily orders
def write_orders(rng: random.Random, day: date, start_id: int, count: int) -> dict:
    wb = Workbook()
    ws = wb.active
    ws.title = "Orders"
    write_header(ws, 1, ["Order ID", "Order Date", "Customer", "Product", "Qty", "Unit Price (USD)", "Total (USD)", "Region"])
    totals_by_product: dict[str, int] = {}
    revenue = 0.0
    for i in range(count):
        product = rng.choice(list(PRODUCTS))
        qty = rng.randint(1, 12)
        price = PRODUCTS[product]
        total = qty * price
        revenue += total
        totals_by_product[product] = totals_by_product.get(product, 0) + qty
        row = [f"O-{start_id + i}", day, rng.choice(CUSTOMERS), product, qty, price, total, rng.choice(REGIONS)]
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(row=i + 2, column=c_i, value=val)
            if c_i == 2:
                cell.number_format = "yyyy-mm-dd"
            if c_i in (6, 7):
                cell.number_format = '"$"#,##0.00'
    autosize(ws)
    path = OUT_DIR / f"orders_{day.isoformat()}.xlsx"
    wb.save(path)
    top_product = max(totals_by_product, key=totals_by_product.get)
    return {
        "file": path.name,
        "orders": count,
        "revenue": revenue,
        "units_by_product": totals_by_product,
        "top_product_by_units": top_product,
    }


# ---------------------------------------------------------------- chat attachments
CONTRACT_LINES = [
    "MASTER SERVICES AGREEMENT - SUMMARY OF KEY TERMS",
    "Parties: Acme Corp (Customer) and Keytech Solutions (Supplier)",
    "Effective date: 1 January 2027. Initial term: 24 months, renewing yearly unless terminated.",
    "Annual service fee: $480,000, invoiced quarterly in advance.",
    "Payment terms: net 45 days from invoice date. Late payments accrue 1.5% interest per month.",
    "Service level: 99.5% monthly availability. Credits of 5% of the monthly fee per 0.5% shortfall.",
    "Termination: either party may terminate for convenience with 90 days written notice.",
    "Liability cap: 12 months of fees paid. Governing law: State of Delaware.",
]


def _pdf_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_contract_pdf() -> Path:
    """Minimal one-page text PDF written by hand (no extra library needed)."""
    content = "BT /F1 11 Tf 56 760 Td 15 TL\n" + "\n".join(f"({_pdf_escape(l)}) '" for l in CONTRACT_LINES) + "\nET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path = OUT_DIR / "acme_msa_summary.pdf"
    path.write_bytes(bytes(out))
    return path


def write_board_memo_docx() -> Path:
    import docx

    doc = docx.Document()
    doc.add_heading("Q4 2026 Board Update", level=1)
    doc.add_paragraph("Prepared for the Board of Directors, December 2026.")
    doc.add_heading("Highlights", level=2)
    doc.add_paragraph("Revenue grew 18% year over year, driven by APAC and the new Signal Analyzer S9.")
    doc.add_paragraph("Headcount ended the quarter at 1,240 employees.")
    doc.add_heading("Risks", level=2)
    doc.add_paragraph("Supply constraints on FPGA components may delay Q1 2027 shipments by up to 6 weeks.")
    table = doc.add_table(rows=1, cols=3)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text, table.rows[0].cells[2].text = "Priority", "Owner", "Due"
    for row in [("Expand APAC sales team", "Sofia Rossi", "Mar 2027"), ("Second FPGA supplier", "Arjun Mehta", "Feb 2027")]:
        cells = table.add_row().cells
        for c, v in zip(cells, row):
            c.text = v
    path = OUT_DIR / "board_update_q4.docx"
    doc.save(path)
    return path


BUDGET_ROWS = [("NA", 9_800_000, 120), ("EMEA", 7_200_000, 95), ("APAC", 6_900_000, 88), ("LATAM", 2_600_000, 31)]


def write_budget_csv() -> Path:
    path = OUT_DIR / "regional_budget_2027.csv"
    lines = ["Region,Budget 2027 (USD),Planned Headcount"]
    lines += [f'{r},"${b:,}",{h}' for r, b, h in BUDGET_ROWS]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------- main
def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)

    regional_hist = build_regional_history(rng)
    pipeline_hist = build_pipeline_history(rng)
    exec_results = [
        write_exec_report(day, i, regional_hist[i], pipeline_hist[i]) for i, day in enumerate(DAYS)
    ]

    order_results = [
        write_orders(rng, DAYS[1], 5001, 30),
        write_orders(rng, DAYS[2], 5031, 32),
    ]
    attachments = [write_contract_pdf().name, write_board_memo_docx().name, write_budget_csv().name]

    # ---- answer key for the demo questions
    latest = exec_results[-1]
    lowest_att = min(latest["regional"], key=lambda r: latest["regional"][r]["attainment"])
    emea_7 = exec_results[0]["regional"]["EMEA"]["revenue"]
    emea_9 = latest["regional"]["EMEA"]["revenue"]
    moved = [
        {"deal_id": b["deal_id"], "from": a["stage"], "to": b["stage"]}
        for a, b in zip(pipeline_hist[1], pipeline_hist[2])
        if a["stage"] != b["stage"]
    ]
    answer_key = {
        "q1_total_revenue_latest": latest["total_revenue"],
        "q2_lowest_attainment_region_latest": {
            "region": lowest_att,
            "attainment": latest["regional"][lowest_att]["attainment"],
        },
        "q3_emea_revenue_change_7_to_9": {
            "dec_7": emea_7, "dec_9": emea_9,
            "change": emea_9 - emea_7, "change_pct": round((emea_9 - emea_7) / emea_7, 4),
        },
        "q4_revenue_by_region_per_snapshot": {
            DAYS[i].isoformat(): {r: v["revenue"] for r, v in res["regional"].items()}
            for i, res in enumerate(exec_results)
        },
        "q5_deals_moved_stage_8_to_9": moved,
        "q6_daily_orders_all_days": {
            "orders": sum(o["orders"] for o in order_results),
            "revenue": sum(o["revenue"] for o in order_results),
        },
        "q7_top_product_by_units_dec_9": {
            "product": order_results[1]["top_product_by_units"],
            "units": order_results[1]["units_by_product"][order_results[1]["top_product_by_units"]],
        },
        "q8_apac_forecast": {
            "only_in_snapshot": DAYS[2].isoformat(),
            "value": latest["regional"]["APAC"]["forecast"],
        },
        "q9_attachments": {
            "files": attachments,
            "pdf_payment_terms": "net 45",
            "pdf_termination_notice_days": 90,
            "pdf_annual_fee": 480000,
            "docx_headcount": 1240,
            "docx_supply_risk_weeks": 6,
            "csv_largest_budget_region": max(BUDGET_ROWS, key=lambda r: r[1])[0],
            "csv_total_budget": sum(r[1] for r in BUDGET_ROWS),
            "csv_total_headcount": sum(r[2] for r in BUDGET_ROWS),
        },
        "snapshots": {DAYS[i].isoformat(): res for i, res in enumerate(exec_results)},
        "orders": order_results,
    }
    (OUT_DIR / "answer_key.json").write_text(json.dumps(answer_key, indent=2, default=str), encoding="utf-8")

    print(f"Wrote samples to {OUT_DIR}")
    for p in sorted(OUT_DIR.iterdir()):
        print(f"  {p.name}  ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
