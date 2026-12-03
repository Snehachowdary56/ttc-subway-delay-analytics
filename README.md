# TTC Subway Delay Analytics

![ci](https://github.com/Snehachowdary56/ttc-subway-delay-analytics/actions/workflows/ci.yml/badge.svg)

A data pipeline, monitoring and reporting project on **real operational data**: every delay incident logged on
Toronto's subway (TTC) since January 2025, published monthly by the City of Toronto.

- **Pipeline.** Collects the City's files, then cleanses, standardizes, validates and transforms them into one clean table.
- **Data quality.** Every fix and every flagged record is counted in a quality report for each run.
- **Monitoring.** Each run is checked against thresholds. A critical problem stops the run, so reports are never refreshed from bad data, and GitHub emails an alert.
- **Automated reporting.** A scheduled GitHub Actions job refreshes the data and reports every month with no manual steps.
- **Dashboards.** An Excel report with charts and a Power BI dashboard built on the clean table.

Data: [TTC Subway Delay Data](https://open.toronto.ca/dataset/ttc-subway-delay-data/), City of Toronto Open Data,
Open Government Licence - Toronto. **50,682 records, 2025-01-01 to 2026-10-31.**

## Power BI dashboard

![Power BI dashboard](powerbi/dashboard.png)

Built in Power BI Desktop on `output/powerbi/ttc_delays_clean.csv`, loaded from this repo's raw GitHub URL, so it
picks up each monthly refresh. KPI cards (incidents, delay incidents, share causing a delay, delay hours, average
delay), delay hours by month, by cause category and by line. Clicking a bar filters the other visuals.
DAX measures: [`powerbi/measures.dax`](powerbi/measures.dax). Report file: [`powerbi/TTC_Subway_Delays.pbix`](powerbi/TTC_Subway_Delays.pbix) (open in Power BI Desktop; Refresh pulls the latest data).

## Architecture

```
City of Toronto Open Data (CKAN API)
        │  src/ttc/fetch.py           collection: delay records + delay code list, with a fetch log
        ▼
data/raw/  ──►  src/ttc/clean.py      cleansing, standardization, validation, transformation
        │                             (quality report: every fix counted)
        ▼
src/ttc/monitor.py                    thresholds: freshness, format, volume, duplicates, unknown codes, missing lines
        │   critical alert ──► run fails, reports unchanged, GitHub emails the owner
        ▼
src/ttc/report.py
   ├── output/powerbi/ttc_delays_clean.csv   Power BI source (one clean row per incident)
   ├── output/ttc_delay_report.xlsx          13-sheet Excel report with native Excel charts
   ├── output/charts/*.png
   └── output/monitoring/                    quality_runs.csv (every run), quality_alerts.csv (every alert)

.github/workflows/refresh.yml   monthly: fetch ──► pipeline ──► commit refreshed data and reports
.github/workflows/ci.yml        7 tests on every push
```

## Data quality: what the raw file needed

The file is typed by staff during operations, so it is messy. Nothing is silently dropped except exact duplicates;
everything else is standardized or flagged, and counted in `output/monitoring/quality_runs.csv`.

| Check | Found in the raw file | What the pipeline does |
|---|---|---|
| Exact duplicate rows | 66 | removed |
| Subway line spellings (`YU`, `YUS`, `YU / BD`, `LINE 1`, bus routes...) | 40 spellings | standardized to 7 values |
| Location spellings (cut off at 22 characters: `PIONEER VILLAGE STATIO`) | 1,280 spellings | standardized to 605, typed as station, line-wide, yard or other |
| Delay codes missing from the published code list | 2,233 rows, 11 codes | kept, labelled "Code not in published code list" |
| Day name disagrees with the date | 63 | the date is trusted |
| Missing line | 202 | labelled Unknown |
| Missing or invalid direction | 17,703 | labelled Unknown |
| Delays over 3 hours | 24 | flagged for review, kept (real storm closures) |
| Delay longer than the gap between trains | 804 | flagged as inconsistent, kept |
| Double-encoded dashes in the code list (`â`) | all affected descriptions | repaired |

Result: **50,616 clean incidents**.

## Monitoring

| Rule | Severity | Fires when |
|---|---|---|
| freshness | critical | latest record is more than 75 days old (the monthly refresh was missed) |
| unparseable_timestamps | critical | any date or time can't be read (the file layout changed) |
| row_drop | critical | the cumulative file shrank more than 2% since the last run |
| duplicates | warning | more than 1% of rows are exact duplicates |
| unknown_codes | warning | more than 6% of rows use codes missing from the code list (now 4.4%) |
| missing_line | warning | more than 1% of rows have no line (now 0.4%) |

## Findings (January 2025 to October 2026)

| KPI | Value |
|---|---|
| Incidents logged | 50,616 |
| Incidents that caused a delay | 17,291 (34.2%) |
| Total delay | 131,819 minutes (2,197 hours) |
| Average / median delay per delaying incident | 7.6 / 5 minutes |

1. **Most delay is not caused by equipment.** Passenger-related and external causes (34.7%) and security and police
   (26.0%) make up 60.7% of delay minutes. Infrastructure is 22.6%; train equipment only 8.5%.
2. **The top single cause is disorderly patrons** (`SUDP`): 12,902 minutes, 9.8% of all delay.
3. **One storm doubled January 2026.** Delay hours hit 206 in January 2026, about twice a normal month. 25-26 January
   alone (ice, snow and weather codes) caused 5,198 minutes, 42% of the month.
4. **Line 2 got worse, Line 1 improved.** Comparing January to October in both years, Line 2 Bloor-Danforth delay
   minutes rose 27.2% (22,343 to 28,411), mostly from passenger-related and infrastructure causes; Line 1 fell 8.8%.
5. **Delays follow the rush hours** (peaks at 6, 8 and 17:00), but **Sunday delays last longest**: 10.1 minutes on
   average vs about 7.2 on weekdays.
6. **Kipling, Eglinton and Kennedy** are the top 3 stations by delay minutes.

![Delay hours by month](output/charts/monthly_delay_hours.png)
![Delay by cause](output/charts/delay_by_cause.png)
![Top stations](output/charts/top_stations.png)
![Delays by hour](output/charts/delays_by_hour.png)

## Run it

```
pip install -r requirements.txt
PYTHONPATH=src python -m ttc.fetch        # download the latest files (or use the committed ones in data/raw)
PYTHONPATH=src python -m ttc.pipeline     # clean, monitor, write reports; exits 1 on a critical alert
python -m pytest -q
```

## Tools

Python (pandas, openpyxl, Matplotlib) · Excel · Power BI · GitHub Actions (scheduled automation, CI) · pytest
