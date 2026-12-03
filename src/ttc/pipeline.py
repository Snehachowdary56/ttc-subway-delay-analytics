"""Run the whole pipeline: raw files -> clean and validate -> monitor -> report.

    PYTHONPATH=src python -m ttc.pipeline

Exit code 1 when a critical data quality alert fires (the reports are left unchanged in that case).
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ttc.clean import clean
from ttc.monitor import check_run, has_critical, to_rows
from ttc.report import tables, write_charts, write_excel

RAW, OUT = Path("data/raw"), Path("output")
MON = OUT / "monitoring"


def _append(path: Path, rows: list[dict], columns: list[str] | None = None) -> pd.DataFrame:
    old = pd.read_csv(path) if path.exists() and path.stat().st_size > 1 else pd.DataFrame(columns=columns)
    new = pd.concat([old, pd.DataFrame(rows)], ignore_index=True) if rows else old
    path.parent.mkdir(parents=True, exist_ok=True)
    new.to_csv(path, index=False)
    return new


def run() -> int:
    raw = pd.read_csv(RAW / "ttc_subway_delays_since_2025.csv")
    codes = pd.read_csv(RAW / "delay_codes.csv")
    df, q = clean(raw, codes)
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    runs_path = MON / "quality_runs.csv"
    previous = pd.read_csv(runs_path).iloc[-1].to_dict() if runs_path.exists() else None
    alerts = check_run(q, previous)
    runs = _append(runs_path, [{"run_at": run_at, **q, "alerts": len(alerts),
                                "status": "FAILED" if has_critical(alerts) else "OK"}])
    all_alerts = _append(MON / "quality_alerts.csv", to_rows(alerts, run_at),
                         ["run_at", "rule", "severity", "value", "threshold", "message"])
    for a in alerts:
        print(f"[{a.severity}] {a.rule}: {a.message}")
    if has_critical(alerts):
        print("Critical data quality alert: reports not refreshed.")
        return 1

    (OUT / "powerbi").mkdir(parents=True, exist_ok=True)
    df.drop(columns=["timestamp"]).to_csv(OUT / "powerbi" / "ttc_delays_clean.csv", index=False)
    t = tables(df)
    write_excel(t, q, runs, all_alerts, OUT / "ttc_delay_report.xlsx")
    write_charts(t, OUT / "charts")
    summary = {"run_at": run_at, "quality": q, "kpis": dict(zip(t["KPIs"]["metric"], t["KPIs"]["value"])), "alerts": len(alerts)}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(run())
