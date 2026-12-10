from pathlib import Path

import pytest
from openpyxl import Workbook

from app.ingestion.parsers import get_parser
from app.ingestion.parsers.excel import parse_excel, parse_numeric_string, to_key


def sheet(result, name):
    return next(s for s in result.sheets if s.sheet_name == name)


def col(sheet_, key):
    return next(c for c in sheet_.columns if c.key == key)


# ---------------------------------------------------------------- helpers
@pytest.mark.parametrize(
    "header,key",
    [
        ("Revenue (USD)", "revenue_usd"),
        ("Attainment %", "attainment_pct"),
        ("Deal ID", "deal_id"),
        ("2026 Target", "c_2026_target"),
        ("   ", "column"),
    ],
)
def test_to_key(header, key):
    assert to_key(header) == key


@pytest.mark.parametrize(
    "text,value",
    [("$1,200", 1200), ("20%", 0.2), ("(500)", -500), ("1.5", 1.5), ("abc", None), ("D-1001", None)],
)
def test_parse_numeric_string(text, value):
    assert parse_numeric_string(text) == value


def test_registry_knows_xlsx():
    assert get_parser("xlsx") is parse_excel
    assert get_parser(".XLSX") is parse_excel
    assert get_parser("png") is None


# ---------------------------------------------------------------- sample files
def test_summary_sheet_skips_merged_title_and_blank_row(samples_dir, answer_key):
    result = parse_excel(samples_dir / "exec_sales_report_2026-12-09.xlsx")
    s = sheet(result, "Summary")
    assert s.header_row == 3
    assert [c.name for c in s.columns] == ["Metric", "Value", "Comment"]
    assert len(s.rows) == 4
    total = next(r for r in s.rows if r["metric"] == "Total Revenue (USD)")
    assert total["value"] == answer_key["q1_total_revenue_latest"]
    # The Value column mixes currency, a count and a percent: no single display format.
    assert col(s, "value").format is None


def test_regional_sales_types_and_formats(samples_dir):
    result = parse_excel(samples_dir / "exec_sales_report_2026-12-07.xlsx")
    s = sheet(result, "Regional Sales")
    assert s.table_name == "regional_sales"
    assert col(s, "region").type == "text"
    assert col(s, "revenue_usd").type == "number"
    assert col(s, "revenue_usd").format == "currency"
    assert col(s, "attainment_pct").format == "percent"
    assert len(s.rows) == 4


def test_values_match_answer_key(samples_dir, answer_key):
    for day, expected in answer_key["q4_revenue_by_region_per_snapshot"].items():
        s = sheet(parse_excel(samples_dir / f"exec_sales_report_{day}.xlsx"), "Regional Sales")
        actual = {r["region"]: r["revenue_usd"] for r in s.rows}
        assert actual == expected


def test_schema_drift_rename_and_new_column(samples_dir):
    day7 = sheet(parse_excel(samples_dir / "exec_sales_report_2026-12-07.xlsx"), "Regional Sales")
    day9 = sheet(parse_excel(samples_dir / "exec_sales_report_2026-12-09.xlsx"), "Regional Sales")
    keys7 = {c.key for c in day7.columns}
    keys9 = {c.key for c in day9.columns}
    assert "deals_won" in keys7 and "deals_won" not in keys9
    assert {"deals_closed", "forecast_usd"} <= keys9


def test_hidden_sheet_skipped_with_warning(samples_dir):
    result = parse_excel(samples_dir / "exec_sales_report_2026-12-08.xlsx")
    assert "Lookup" not in [s.sheet_name for s in result.sheets]
    assert any("Lookup" in w and "hidden" in w for w in result.warnings)


def test_empty_sheet_skipped_with_warning(samples_dir):
    result = parse_excel(samples_dir / "exec_sales_report_2026-12-09.xlsx")
    assert "Notes" not in [s.sheet_name for s in result.sheets]
    assert any("Notes" in w and "empty" in w for w in result.warnings)
    assert result.errors == []


def test_pipeline_dates_become_iso(samples_dir):
    s = sheet(parse_excel(samples_dir / "exec_sales_report_2026-12-07.xlsx"), "Pipeline")
    assert len(s.rows) == 40
    assert col(s, "expected_close").type == "date"
    assert all(len(r["expected_close"]) == 10 for r in s.rows)  # YYYY-MM-DD


def test_orders_increment_files(samples_dir, answer_key):
    rows = []
    for name in ("orders_2026-12-08.xlsx", "orders_2026-12-09.xlsx"):
        rows += sheet(parse_excel(samples_dir / name), "Orders").rows
    assert len(rows) == answer_key["q6_daily_orders_all_days"]["orders"]
    assert sum(r["total_usd"] for r in rows) == pytest.approx(answer_key["q6_daily_orders_all_days"]["revenue"])


# ---------------------------------------------------------------- edge cases
def _save(tmp_path: Path, build) -> Path:
    wb = Workbook()
    build(wb)
    path = tmp_path / "edge.xlsx"
    wb.save(path)
    return path


def test_blank_and_duplicate_headers(tmp_path):
    def build(wb):
        ws = wb.active
        ws.append(["Name", "Amount", None, "Amount"])
        ws.append(["a", 1, "x", 2])
        ws.append(["b", 3, "y", 4])

    s = parse_excel(_save(tmp_path, build)).sheets[0]
    assert [c.key for c in s.columns] == ["name", "amount", "column_3", "amount_2"]
    assert s.rows[1] == {"name": "b", "amount": 3, "column_3": "y", "amount_2": 4}
    assert any("Blank header" in w for w in s.warnings)


def test_numeric_strings_become_numbers(tmp_path):
    def build(wb):
        ws = wb.active
        ws.append(["Item", "Price", "Share"])
        ws.append(["a", "$1,200", "25%"])
        ws.append(["b", "$800", "75%"])

    s = parse_excel(_save(tmp_path, build)).sheets[0]
    assert col(s, "price").type == "number"
    assert [r["price"] for r in s.rows] == [1200, 800]
    assert [r["share"] for r in s.rows] == [0.25, 0.75]


def test_mixed_column_stays_text(tmp_path):
    def build(wb):
        ws = wb.active
        ws.append(["Code", "Value"])
        ws.append(["A1", 10])
        ws.append(["B2", "n/a"])

    s = parse_excel(_save(tmp_path, build)).sheets[0]
    assert col(s, "value").type == "text"


def test_empty_workbook_gives_no_sheets_no_crash(tmp_path):
    result = parse_excel(_save(tmp_path, lambda wb: None))
    assert result.sheets == []
    assert any("empty" in w for w in result.warnings)


def test_empty_rows_and_columns_dropped(tmp_path):
    def build(wb):
        ws = wb.active
        ws["C3"] = "Region"
        ws["D3"] = "Sales"
        ws["C5"] = "NA"
        ws["D5"] = 10
        ws["C6"] = "EMEA"
        ws["D6"] = 20

    s = parse_excel(_save(tmp_path, build)).sheets[0]
    assert s.header_row == 3
    assert s.rows == [{"region": "NA", "sales": 10}, {"region": "EMEA", "sales": 20}]
    assert s.row_numbers == [5, 6]
