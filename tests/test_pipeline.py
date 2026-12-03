from datetime import date

import pandas as pd
import pytest

from ttc.clean import clean, standard_line, standard_location, fix_text
from ttc.monitor import check_run, has_critical
from ttc.report import tables

CODES = pd.DataFrame({"_id": [1, 2, 3], "CODE": ["MUIR", "PUTIS", "EUBK"],
                      "DESCRIPTION": ["INJURED CUSTOMER", "ICE/SNOW", "BRAKES â\u0080\u0093 FAULT"]})


def raw(rows):
    cols = ["_id", "Date", "Time", "Day", "Station", "Code", "Min Delay", "Min Gap", "Bound", "Line", "Vehicle"]
    return pd.DataFrame([[i, *r] for i, r in enumerate(rows, 1)], columns=cols)


SAMPLE = raw([
    ["2025-01-01", "08:10", "Wednesday", "BLOOR STATION", "MUIR", 5, 9, "N", "YU", 5001],
    ["2025-01-01", "08:10", "Wednesday", "BLOOR STATION", "MUIR", 5, 9, "N", "YU", 5001],   # exact duplicate
    ["2025-01-02", "17:30", "Monday", "PIONEER VILLAGE STATIO", "PUTIS", 300, 305, "S", "YUS", 5002],  # wrong day, long delay
    ["2025-01-03", "06:00", "Friday", "LINE 2 - BLOOR DANFORT", "XXXXX", 0, 0, None, "YU / BD", 0],   # unknown code
    ["2025-02-04", "12:00", "Tuesday", "GREENWOOD YARD", "EUBK", 4, 2, "B", "BD", 5003],       # delay > gap
    ["2025-02-05", "23:00", "Wednesday", "KENNEDY BD STATION", "MUIR", 3, 6, "E", None, 5004],  # missing line
])


def test_clean_counts_every_fix():
    out, q = clean(SAMPLE, CODES)
    assert q["raw_rows"] == 6 and q["duplicate_rows_removed"] == 1 and q["clean_rows"] == 5
    assert q["day_name_mismatches_fixed"] == 1
    assert q["long_delays_flagged"] == 1 and q["delay_exceeds_gap_flagged"] == 1
    assert q["codes_not_in_code_list"] == 1 and q["line_missing"] == 1
    assert out.loc[out["code"] == "XXXXX", "description"].item() == "Code not in published code list"
    assert out["caused_delay"].sum() == 4


def test_line_names_are_standardized():
    assert standard_line("YUS") == standard_line("LINE 1") == "Line 1 Yonge-University"
    assert standard_line("YU / BD") == standard_line("BD/YUS") == "Multiple lines"
    assert standard_line("95 YORK MILLS") == "Other (bus route or non-subway)"
    assert standard_line(None) == "Unknown"


def test_station_names_are_standardized():
    assert standard_location("PIONEER VILLAGE STATIO") == ("PIONEER VILLAGE STATION", "Station")
    assert standard_location("LINE 2 - BLOOR DANFORT")[1] == "Line-wide"
    assert standard_location("GREENWOOD YARD")[1] == "Yard or carhouse"


def test_double_encoded_dash_is_repaired():
    assert fix_text(pd.Series(["BRAKES â\u0080\u0093 FAULT"]))[0] == "BRAKES - FAULT"


def test_missing_column_is_rejected():
    with pytest.raises(ValueError, match="missing columns"):
        clean(SAMPLE.drop(columns="Code"), CODES)


def test_monitor_flags_stale_and_shrinking_data():
    _, q = clean(SAMPLE, CODES)
    assert not has_critical(check_run(q, today=date(2025, 3, 1), thresholds={"max_unknown_code_pct": 100, "max_unknown_line_pct": 100, "max_duplicate_pct": 100}))
    stale = check_run(q, today=date(2025, 8, 1))
    assert "freshness" in {a.rule for a in stale} and has_critical(stale)
    shrink = check_run(q, previous={"raw_rows": 100}, today=date(2025, 3, 1))
    assert "row_drop" in {a.rule for a in shrink}
    warn = {a.rule for a in check_run(q, today=date(2025, 3, 1))}
    assert {"duplicates", "unknown_codes", "missing_line"} <= warn


def test_report_tables_add_up():
    out, _ = clean(SAMPLE, CODES)
    t = tables(out)
    assert t["By line"]["delay_minutes"].sum() == out["delay_min"].sum() == 312
    assert t["Monthly"]["incidents"].sum() == 5


def test_monitoring_logs_survive_a_run_with_no_alerts(tmp_path):
    from ttc.pipeline import _append
    cols = ["run_at", "rule", "severity", "value", "threshold", "message"]
    p = tmp_path / "alerts.csv"
    _append(p, [], cols)                       # first run, no alerts: header only
    _append(p, [], cols)                       # second run must still read the file
    out = _append(p, [{"run_at": "x", "rule": "freshness", "severity": "critical", "value": 80, "threshold": 75, "message": "m"}], cols)
    assert list(out.columns) == cols and len(out) == 1
