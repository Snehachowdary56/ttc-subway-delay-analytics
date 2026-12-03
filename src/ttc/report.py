"""Analysis tables, Excel report (with native Excel charts), PNG charts and the Power BI source file."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from openpyxl import load_workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
NAVY, BLUE = "1F3A68", "#2a6fdb"


def _agg(df: pd.DataFrame, by) -> pd.DataFrame:
    g = df.groupby(by, observed=True).agg(incidents=("code", "size"), delay_incidents=("caused_delay", "sum"),
                                          delay_minutes=("delay_min", "sum"))
    g["avg_delay_min"] = (g["delay_minutes"] / g["delay_incidents"].where(g["delay_incidents"] > 0)).round(1)
    g["share_of_delay_minutes_pct"] = (100 * g["delay_minutes"] / max(df["delay_min"].sum(), 1)).round(1)
    return g.reset_index()


def tables(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    d = df[df["caused_delay"] == 1]
    kpi = {
        "Incidents logged": len(df),
        "Incidents that caused a delay": int(df["caused_delay"].sum()),
        "Share of incidents causing a delay (%)": round(100 * df["caused_delay"].mean(), 1),
        "Total delay minutes": int(df["delay_min"].sum()),
        "Total delay hours": round(df["delay_min"].sum() / 60, 1),
        "Average delay per delaying incident (min)": round(d["delay_min"].mean(), 1),
        "Median delay per delaying incident (min)": float(d["delay_min"].median()),
        "Period": f'{df["date"].min()} to {df["date"].max()}',
    }
    monthly = _agg(df, "month")
    stations = _agg(df[df["location_type"] == "Station"], "location").sort_values("delay_minutes", ascending=False).head(15)
    codes = _agg(df, ["code", "description", "category"]).sort_values("delay_minutes", ascending=False).head(15)
    hourly = _agg(df, "hour")
    weekday = _agg(df.assign(weekday=pd.Categorical(df["weekday"], WEEKDAYS, ordered=True)), "weekday")
    # same months in both years, so the comparison is fair
    last_month = int(df["month"].max()[5:7])
    ytd = df[df["timestamp"].dt.month <= last_month].assign(year=lambda x: x["timestamp"].dt.year)
    yoy = _agg(ytd, ["year", "line"]).pivot(index="line", columns="year", values="delay_minutes").fillna(0).astype(int)
    years = sorted(yoy.columns)
    if len(years) == 2:
        yoy["change_pct"] = (100 * (yoy[years[1]] - yoy[years[0]]) / yoy[years[0]].where(yoy[years[0]] > 0)).round(1)
    yoy.columns = [f"delay_minutes_{c}_jan_to_{last_month:02d}" if isinstance(c, (int,)) or str(c).isdigit() else c for c in yoy.columns]
    return {
        "KPIs": pd.DataFrame(list(kpi.items()), columns=["metric", "value"]),
        "Monthly": monthly,
        "By line": _agg(df, "line").sort_values("delay_minutes", ascending=False),
        "By cause category": _agg(df, "category").sort_values("delay_minutes", ascending=False),
        "Top causes": codes,
        "Top stations": stations,
        "By hour": hourly,
        "By weekday": weekday,
        "Year over year": yoy.reset_index(),
    }


def write_excel(t: dict[str, pd.DataFrame], quality: dict, runs: pd.DataFrame, alerts: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    readme = pd.DataFrame({"About this report": [
        "TTC subway delay report, built automatically from City of Toronto Open Data (TTC Subway Delay Data since 2025).",
        f"Records: {quality['clean_rows']:,} incidents, {quality['first_date']} to {quality['last_date']}.",
        "An incident can have 0 delay minutes (logged but trains kept running). 'Delay incidents' have 1+ minutes.",
        "Data quality: what the pipeline fixed or flagged in this run. Monitoring: every run and every alert.",
        "Source: https://open.toronto.ca/dataset/ttc-subway-delay-data/ (Open Government Licence - Toronto).",
    ]})
    sheets = {"README": readme, **t,
              "Data quality": pd.DataFrame(list(quality.items()), columns=["check", "value"]),
              "Monitoring runs": runs, "Alerts": alerts if len(alerts) else pd.DataFrame({"message": ["No alerts in any run."]})}
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, frame in sheets.items():
            frame.to_excel(xw, sheet_name=name, index=False)
    wb = load_workbook(path)
    for ws in wb.worksheets:
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF", name="Arial")
            cell.fill = PatternFill("solid", fgColor=NAVY)
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.font = Font(name="Arial")
                if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                    cell.number_format = "#,##0.0" if isinstance(cell.value, float) else "#,##0"
        for i, col in enumerate(ws.columns, 1):
            width = max(len(str(c.value)) if c.value is not None else 0 for c in col)
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, width + 2), 70)
        ws.freeze_panes = "A2"

    def chart(sheet, kind, title, cat_col, val_col, anchor, y_title):
        ws = wb[sheet]
        n = ws.max_row
        c = LineChart() if kind == "line" else BarChart()
        if kind == "barh":
            c.type = "bar"
        c.title, c.y_axis.title = title, y_title
        c.add_data(Reference(ws, min_col=val_col, min_row=1, max_row=n), titles_from_data=True)
        c.set_categories(Reference(ws, min_col=cat_col, min_row=2, max_row=n))
        c.legend = None
        c.roundedCorners = False
        c.x_axis.delete = False
        c.y_axis.delete = False
        c.height, c.width = 8, 18
        ws.add_chart(c, anchor)

    chart("Monthly", "line", "Delay minutes by month", 1, 4, "H2", "minutes")
    chart("By cause category", "barh", "Delay minutes by cause", 1, 4, "H2", "minutes")
    chart("Top stations", "barh", "Top 15 stations by delay minutes", 1, 4, "H2", "minutes")
    chart("By hour", "bar", "Delay incidents by hour of day", 1, 3, "H2", "incidents")
    wb.save(path)


def write_charts(t: dict[str, pd.DataFrame], out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": "#e5e5e5", "axes.axisbelow": True})
    files = []

    m = t["Monthly"]
    fig, ax = plt.subplots(figsize=(9, 3.6))
    ax.plot(m["month"], m["delay_minutes"] / 60, color=BLUE, lw=2, marker="o", ms=3)
    ax.set_title("Subway delay hours by month", loc="left", fontweight="bold")
    ax.set_ylabel("hours"); ax.tick_params(axis="x", rotation=60, labelsize=8)
    files.append(out / "monthly_delay_hours.png"); fig.tight_layout(); fig.savefig(files[-1], dpi=150); plt.close(fig)

    for key, fname, title in [("By cause category", "delay_by_cause.png", "Delay minutes by cause category"),
                              ("Top stations", "top_stations.png", "Top 15 stations by delay minutes")]:
        x = t[key].iloc[::-1]
        label = x.columns[0]
        fig, ax = plt.subplots(figsize=(9, 0.32 * len(x) + 1.2))
        ax.barh(x[label].astype(str), x["delay_minutes"], color=BLUE, height=0.6)
        ax.set_title(title, loc="left", fontweight="bold"); ax.set_xlabel("delay minutes"); ax.grid(axis="y", visible=False)
        files.append(out / fname); fig.tight_layout(); fig.savefig(files[-1], dpi=150); plt.close(fig)

    h = t["By hour"]
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.bar(h["hour"], h["delay_incidents"], color=BLUE, width=0.7)
    ax.set_title("Delay incidents by hour of day", loc="left", fontweight="bold"); ax.set_xlabel("hour"); ax.set_xticks(range(0, 24, 2))
    ax.grid(axis="x", visible=False)
    files.append(out / "delays_by_hour.png"); fig.tight_layout(); fig.savefig(files[-1], dpi=150); plt.close(fig)
    return files
