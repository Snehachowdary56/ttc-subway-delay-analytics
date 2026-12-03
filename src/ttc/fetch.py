"""Download TTC subway delay data from the City of Toronto Open Data portal (CKAN API).

Source: https://open.toronto.ca/dataset/ttc-subway-delay-data/ (Open Government Licence - Toronto).
Files land in data/raw/ unchanged; everything downstream reads from there.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

CKAN = "https://ckan0.cf.opendata.inter.prod-toronto.ca/api/3/action/package_show?id=ttc-subway-delay-data"
WANTED = {
    "TTC Subway Delay Data since 2025.csv": "ttc_subway_delays_since_2025.csv",
    "Code Descriptions.csv": "delay_codes.csv",
}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ttc-subway-delay-analytics"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def fetch(out_dir: str | Path = "data/raw") -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    meta = json.loads(_get(CKAN))["result"]
    log = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": []}
    for res in meta["resources"]:
        name = res["name"]
        if name in WANTED:
            body = _get(res["url"])
            (out / WANTED[name]).write_bytes(body)
            log["files"].append({"file": WANTED[name], "source_url": res["url"], "bytes": len(body),
                                 "last_modified": res.get("last_modified")})
    missing = set(WANTED.values()) - {f["file"] for f in log["files"]}
    if missing:
        raise SystemExit(f"Not found on the portal: {sorted(missing)}")
    (out / "fetch_log.json").write_text(json.dumps(log, indent=2))
    return log


if __name__ == "__main__":
    print(json.dumps(fetch(sys.argv[1] if len(sys.argv) > 1 else "data/raw"), indent=2))
