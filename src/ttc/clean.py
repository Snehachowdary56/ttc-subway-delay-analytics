"""Clean, standardize and validate TTC subway delay records, counting every fix in a quality report.

The raw file is the City's operational log: one row per incident, typed by staff. It has free-text line and station
names (dozens of spellings, cut off at 22 characters), codes that are missing from the code list, exact duplicate rows,
day names that disagree with the date, and a few very long delays. Nothing is silently dropped except exact
duplicates; every other problem is standardized or flagged, and counted.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

LINE_NAMES = {
    "YU": "Line 1 Yonge-University",
    "BD": "Line 2 Bloor-Danforth",
    "SRT": "Line 3 Scarborough (closed)",
    "SHP": "Line 4 Sheppard",
}
CATEGORY = {  # first two letters of the TTC delay code
    "EU": "Rolling stock (train equipment)",
    "PU": "Infrastructure (signals, track, power)",
    "TU": "Operations (crew and control)",
    "SU": "Security and police",
    "MU": "Passengers, external and other",
}
LONG_DELAY_MIN = 180          # flagged for review, not removed (real closures can run for hours)
RAW_COLUMNS = ["Date", "Time", "Day", "Station", "Code", "Min Delay", "Min Gap", "Bound", "Line", "Vehicle"]


def fix_text(s: pd.Series) -> pd.Series:
    """Repair the double-encoded dashes in the code list ('â\x80\x93' -> '-') and tidy spaces."""
    s = s.astype(str).str.replace("â\u0080\u0093", "-", regex=False).str.replace("â\u0080\u0099", "'", regex=False)
    s = s.str.replace("â", "-", regex=False).str.replace("\u0080|\u0093|\u0099|\u009c|\u009d", "", regex=True)
    return s.str.replace(r"\s+", " ", regex=True).str.strip()


def standard_line(raw: object) -> str:
    """'YU', 'YUS', 'LINE 1' -> Line 1; 'YU/BD', 'YUS / BD' -> Multiple lines; bus routes -> Other."""
    if raw is None or (isinstance(raw, float) and np.isnan(raw)) or str(raw).strip() == "":
        return "Unknown"
    s = str(raw).upper().replace(" ", "")
    s = s.replace("LINES", "").replace("YUS", "YU")
    if s in ("LINE1",):
        s = "YU"
    if s in ("LINE2",):
        s = "BD"
    parts = {p for p in re.split(r"[/,&]", s) if p}
    known = parts & set(LINE_NAMES)
    if len(known) > 1:
        return "Multiple lines"
    if len(known) == 1 and parts <= set(LINE_NAMES):
        return LINE_NAMES[known.pop()]
    return "Other (bus route or non-subway)"


def standard_location(raw: object) -> tuple[str, str]:
    """Return (location, location_type). Station names are cut off at 22 characters in the source."""
    s = re.sub(r"\s+", " ", str(raw).upper().replace("-", " ")).strip()
    s = re.sub(r"\bSTAT\w*$", "STATION", s)                       # 'PIONEER VILLAGE STATIO' -> '... STATION'
    s = re.sub(r"\bSTN\b", "STATION", s)
    if "YARD" in s or "CARHOUSE" in s or "WYE" in s:
        return s, "Yard or carhouse"
    if "STATION" in s:
        return s[: s.index("STATION") + len("STATION")], "Station"
    if re.search(r"\bLINE\b|SUBWAY|YONGE UNIVERSITY|BLOOR DANFORTH|YONGE/UNIVERSITY|TORONTO TRANSIT", s):
        return "LINE-WIDE / SYSTEM", "Line-wide"
    return s, "Other location"


def clean(raw: pd.DataFrame, codes: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    missing_cols = [c for c in RAW_COLUMNS if c not in raw.columns]
    if missing_cols:
        raise ValueError(f"Source file is missing columns: {missing_cols}")
    q: dict = {"raw_rows": int(len(raw))}
    df = raw[RAW_COLUMNS].copy()

    # 1. exact duplicates (same incident typed twice)
    dup = df.duplicated()
    q["duplicate_rows_removed"] = int(dup.sum())
    df = df[~dup].copy()

    # 2. timestamps; the date is trusted over the typed day name
    df["timestamp"] = pd.to_datetime(df["Date"] + " " + df["Time"], format="%Y-%m-%d %H:%M", errors="coerce")
    q["unparseable_timestamps"] = int(df["timestamp"].isna().sum())
    df = df[df["timestamp"].notna()].copy()
    q["day_name_mismatches_fixed"] = int((df["timestamp"].dt.day_name() != df["Day"]).sum())

    # 3. numbers
    for c in ("Min Delay", "Min Gap"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    q["negative_or_missing_minutes"] = int((df["Min Delay"].isna() | (df["Min Delay"] < 0)).sum())
    df["Min Delay"] = df["Min Delay"].clip(lower=0).fillna(0)
    df["Min Gap"] = df["Min Gap"].clip(lower=0).fillna(0)
    df["long_delay_flag"] = df["Min Delay"] > LONG_DELAY_MIN
    q["long_delays_flagged"] = int(df["long_delay_flag"].sum())
    df["delay_exceeds_gap_flag"] = df["Min Delay"] > df["Min Gap"]
    q["delay_exceeds_gap_flagged"] = int(df["delay_exceeds_gap_flag"].sum())

    # 4. line names
    q["line_spellings_raw"] = int(df["Line"].nunique(dropna=True))
    q["line_missing"] = int(df["Line"].isna().sum())
    df["line"] = df["Line"].map(standard_line)
    q["line_values_clean"] = int(df["line"].nunique())

    # 5. stations
    q["location_spellings_raw"] = int(df["Station"].nunique())
    loc = df["Station"].map(standard_location)
    df["location"] = loc.str[0]
    df["location_type"] = loc.str[1]
    q["location_values_clean"] = int(df["location"].nunique())

    # 6. direction
    df["direction"] = df["Bound"].where(df["Bound"].isin(list("NSEW")), "Unknown")
    q["direction_missing_or_invalid"] = int((df["direction"] == "Unknown").sum())

    # 7. delay codes -> description and category
    c = codes.rename(columns=str.upper)[["CODE", "DESCRIPTION"]].drop_duplicates("CODE")
    c["DESCRIPTION"] = fix_text(c["DESCRIPTION"])
    df = df.merge(c, how="left", left_on="Code", right_on="CODE").drop(columns="CODE")
    unknown = df["DESCRIPTION"].isna()
    q["codes_not_in_code_list"] = int(unknown.sum())
    q["distinct_unknown_codes"] = int(df.loc[unknown, "Code"].nunique())
    df["description"] = df["DESCRIPTION"].fillna("Code not in published code list")
    df["category"] = df["Code"].str[:2].map(CATEGORY).fillna("Unclassified")

    out = pd.DataFrame({
        "timestamp": df["timestamp"], "date": df["timestamp"].dt.date.astype(str),
        "month": df["timestamp"].dt.to_period("M").astype(str), "hour": df["timestamp"].dt.hour,
        "weekday": df["timestamp"].dt.day_name(), "line": df["line"], "location": df["location"],
        "location_type": df["location_type"], "direction": df["direction"], "code": df["Code"],
        "description": df["description"], "category": df["category"],
        "delay_min": df["Min Delay"].astype(int), "gap_min": df["Min Gap"].astype(int),
        "caused_delay": (df["Min Delay"] > 0).astype(int), "vehicle": df["Vehicle"],
        "long_delay_flag": df["long_delay_flag"].astype(int), "delay_exceeds_gap_flag": df["delay_exceeds_gap_flag"].astype(int),
    }).sort_values("timestamp").reset_index(drop=True)

    q.update(clean_rows=int(len(out)), first_date=out["date"].min(), last_date=out["date"].max(),
             rows_standardized=int(q["line_missing"] + q["direction_missing_or_invalid"] + q["codes_not_in_code_list"]))
    return out, q
