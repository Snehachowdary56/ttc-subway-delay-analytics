"""Monitoring: check each run's quality report against thresholds, log every run and every alert.

Critical alerts make the pipeline exit with an error, so the scheduled GitHub Actions run fails and GitHub emails
the repository owner; the reports are not overwritten with bad data. Warnings are logged only.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date

THRESHOLDS = {
    "max_days_behind": 75,           # freshness: the City publishes monthly; 75 days means a refresh was missed
    "max_duplicate_pct": 1.0,        # integrity: exact duplicate rows
    "max_unknown_code_pct": 6.0,     # validity: codes missing from the published code list
    "max_unknown_line_pct": 1.0,     # completeness: rows with no line
    "max_unparseable": 0,            # format: unreadable date or time means the file layout changed
    "max_row_drop_pct": 2.0,         # volume: the file is cumulative, so it should never shrink
}


@dataclass
class Alert:
    rule: str
    severity: str
    value: float
    threshold: float
    message: str


def check_run(q: dict, previous: dict | None = None, today: date | None = None, thresholds: dict | None = None) -> list[Alert]:
    t = {**THRESHOLDS, **(thresholds or {})}
    today = today or date.today()
    raw = max(q["raw_rows"], 1)
    alerts: list[Alert] = []

    def add(rule, severity, value, limit, message):
        alerts.append(Alert(rule, severity, round(float(value), 2), float(limit), message))

    behind = (today - date.fromisoformat(q["last_date"])).days
    if behind > t["max_days_behind"]:
        add("freshness", "critical", behind, t["max_days_behind"], f"Latest record is {behind} days old; the monthly refresh may have failed.")
    if q["unparseable_timestamps"] > t["max_unparseable"]:
        add("unparseable_timestamps", "critical", q["unparseable_timestamps"], t["max_unparseable"], "Rows with unreadable dates or times; the file format may have changed.")
    if previous and previous.get("raw_rows"):
        drop = 100 * (previous["raw_rows"] - q["raw_rows"]) / previous["raw_rows"]
        if drop > t["max_row_drop_pct"]:
            add("row_drop", "critical", drop, t["max_row_drop_pct"], f"The source file shrank {drop:.1f}% since the last run; records may be missing.")
    dup_pct = 100 * q["duplicate_rows_removed"] / raw
    if dup_pct > t["max_duplicate_pct"]:
        add("duplicates", "warning", dup_pct, t["max_duplicate_pct"], f"{dup_pct:.2f}% of rows were exact duplicates.")
    unk_pct = 100 * q["codes_not_in_code_list"] / raw
    if unk_pct > t["max_unknown_code_pct"]:
        add("unknown_codes", "warning", unk_pct, t["max_unknown_code_pct"], f"{unk_pct:.1f}% of rows use codes missing from the code list.")
    line_pct = 100 * q["line_missing"] / raw
    if line_pct > t["max_unknown_line_pct"]:
        add("missing_line", "warning", line_pct, t["max_unknown_line_pct"], f"{line_pct:.1f}% of rows have no subway line.")
    return alerts


def to_rows(alerts: list[Alert], run_at: str) -> list[dict]:
    return [{"run_at": run_at, **asdict(a)} for a in alerts]


def has_critical(alerts: list[Alert]) -> bool:
    return any(a.severity == "critical" for a in alerts)
