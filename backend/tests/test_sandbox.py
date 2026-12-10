from datetime import date

import pytest

from app.agent.sandbox import QueryError, dataset_sandbox


@pytest.fixture
def exec_sb(exec_dataset):
    with dataset_sandbox(exec_dataset) as sb:
        yield sb


# ---------------------------------------------------------------- structure
def test_tables_stack_all_snapshots(exec_sb):
    assert set(exec_sb.tables) == {"summary", "regional_sales", "pipeline"}
    rs = exec_sb.tables["regional_sales"]
    assert rs.snapshots == ["2026-12-07", "2026-12-08", "2026-12-09"]
    assert rs.row_count == 12
    r = exec_sb.query("SELECT _snapshot_date, count(*) FROM regional_sales GROUP BY 1 ORDER BY 1")
    assert r.rows == [["2026-12-07", 4], ["2026-12-08", 4], ["2026-12-09", 4]]


def test_schema_drift_columns_are_null_where_missing(exec_sb):
    cols = {c["key"]: c for c in exec_sb.tables["regional_sales"].columns}
    assert cols["forecast_usd"]["present_in"] == ["2026-12-09"]
    assert cols["deals_won"]["present_in"] == ["2026-12-07", "2026-12-08"]
    r = exec_sb.query(
        "SELECT _snapshot_date, forecast_usd FROM regional_sales WHERE region = 'APAC' ORDER BY 1"
    )
    assert [row[1] for row in r.rows] == [None, None, 1225000]


def test_schema_text_mentions_types_formats_and_drift(exec_sb):
    s = exec_sb.schema_text()
    assert "TABLE regional_sales" in s
    assert "revenue_usd DOUBLE" in s
    assert "percent stored as fraction" in s
    assert "only in 2026-12-09" in s


def test_context_notes_name_snapshots_and_partial_columns(exec_sb):
    notes = exec_sb.context_notes(
        "SELECT region, forecast_usd FROM regional_sales WHERE _snapshot_date = (SELECT max(_snapshot_date) FROM regional_sales)"
    )
    assert any("regional_sales holds snapshots 2026-12-07, 2026-12-08, 2026-12-09 (latest 2026-12-09)" in n for n in notes)
    assert any("forecast_usd" in n and "only in snapshot(s) 2026-12-09" in n and "2026-12-07, 2026-12-08" in n for n in notes)
    # Columns present everywhere and tables not referenced add nothing.
    assert exec_sb.context_notes("SELECT revenue_usd FROM regional_sales") == [notes[0]]
    assert exec_sb.context_notes("SELECT 1") == []


def test_snapshot_filter(exec_dataset):
    with dataset_sandbox(exec_dataset, [date(2026, 12, 9)]) as sb:
        assert sb.tables["regional_sales"].snapshots == ["2026-12-09"]
        assert sb.query("SELECT count(*) FROM pipeline").rows == [[40]]


# ---------------------------------------------------------------- answers from the answer key
def test_q1_latest_total_revenue(exec_sb, answer_key):
    r = exec_sb.query(
        "SELECT value FROM summary WHERE metric = 'Total Revenue (USD)' "
        "AND _snapshot_date = (SELECT max(_snapshot_date) FROM summary)"
    )
    assert r.rows == [[answer_key["q1_total_revenue_latest"]]]


def test_q2_lowest_attainment_latest(exec_sb, answer_key):
    r = exec_sb.query(
        "SELECT region FROM regional_sales WHERE _snapshot_date = (SELECT max(_snapshot_date) FROM regional_sales) "
        "ORDER BY attainment_pct LIMIT 1"
    )
    assert r.rows == [[answer_key["q2_lowest_attainment_region_latest"]["region"]]]


def test_q3_emea_change(exec_sb, answer_key):
    r = exec_sb.query(
        """
        SELECT max(revenue_usd) FILTER (WHERE _snapshot_date = DATE '2026-12-09')
             - max(revenue_usd) FILTER (WHERE _snapshot_date = DATE '2026-12-07')
        FROM regional_sales WHERE region = 'EMEA'
        """
    )
    assert r.rows == [[answer_key["q3_emea_revenue_change_7_to_9"]["change"]]]


def test_q5_deals_moved_stage(exec_sb, answer_key):
    r = exec_sb.query(
        """
        SELECT a.deal_id, a.stage, b.stage
        FROM pipeline a JOIN pipeline b ON a.deal_id = b.deal_id
        WHERE a._snapshot_date = DATE '2026-12-08' AND b._snapshot_date = DATE '2026-12-09' AND a.stage <> b.stage
        ORDER BY a.deal_id
        """
    )
    expected = [[m["deal_id"], m["from"], m["to"]] for m in answer_key["q5_deals_moved_stage_8_to_9"]]
    assert r.rows == expected


def test_q6_q7_orders(orders_dataset, answer_key):
    with dataset_sandbox(orders_dataset) as sb:
        r = sb.query("SELECT count(*), sum(total_usd) FROM orders")
        assert r.rows == [[answer_key["q6_daily_orders_all_days"]["orders"],
                           pytest.approx(answer_key["q6_daily_orders_all_days"]["revenue"])]]
        top = sb.query(
            "SELECT product, sum(qty) u FROM orders WHERE _snapshot_date = DATE '2026-12-09' "
            "GROUP BY 1 ORDER BY u DESC LIMIT 1"
        )
        assert top.rows == [[answer_key["q7_top_product_by_units_dec_9"]["product"],
                             answer_key["q7_top_product_by_units_dec_9"]["units"]]]


def test_dates_are_real_dates(exec_sb):
    r = exec_sb.query("SELECT min(expected_close) < DATE '2027-12-31' FROM pipeline")
    assert r.rows == [[True]]


# ---------------------------------------------------------------- safety
@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO pipeline (deal_id) VALUES ('x')",
        "DELETE FROM pipeline",
        "DROP TABLE pipeline",
        "UPDATE pipeline SET stage = 'x'",
        "CREATE TABLE x AS SELECT 1",
        "COPY pipeline TO 'C:/temp/out.csv'",
        "ATTACH 'C:/temp/other.db'",
        "PRAGMA database_list",
        "SET enable_external_access = true",
        "SELECT 1; DROP TABLE pipeline",
        "",
    ],
)
def test_rejects_non_select(exec_sb, sql):
    with pytest.raises(QueryError):
        exec_sb.query(sql)
    assert exec_sb.query("SELECT count(*) FROM pipeline").rows == [[120]]  # data untouched


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_csv('C:/Windows/win.ini')",
        "SELECT * FROM read_text('C:/Windows/win.ini')",
        "SELECT * FROM 'C:/Windows/win.ini'",
        "SELECT * FROM read_json('https://example.com/x.json')",
    ],
)
def test_blocks_file_and_network_access(exec_sb, sql):
    with pytest.raises(QueryError):
        exec_sb.query(sql)


def test_row_cap_and_truncation(exec_sb):
    r = exec_sb.query("SELECT * FROM pipeline", max_rows=50)
    assert r.row_count == 50 and r.truncated is True


def test_helpful_error_for_unknown_column(exec_sb):
    with pytest.raises(QueryError) as exc:
        exec_sb.query("SELECT revenue FROM regional_sales")
    assert "revenue" in str(exc.value)


def test_timeout_interrupts_long_query(exec_sb, monkeypatch):
    import app.agent.sandbox as sandbox_mod

    monkeypatch.setattr(sandbox_mod, "TIMEOUT_SECONDS", 1)
    with pytest.raises(QueryError) as exc:
        exec_sb.query("SELECT count(*) FROM range(10000000000) a, range(1000) b")
    assert "longer than" in str(exc.value)


def test_semicolon_at_end_is_fine(exec_sb):
    assert exec_sb.query("SELECT 1;").rows == [[1]]
