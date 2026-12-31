"""NASA ORNL DAAC TESViS monthly MCD64A1.061 geographic subsets."""
from datetime import date
import logging
import time

import pandas as pd

from utils.api_helpers import require

API = "https://modis.ornl.gov/rst/api/v1/MCD64A1/subset"
BANDS = ("Burn_Date", "Burn_Date_Uncertainty", "QA")


def batches(months):
    current = []
    for month in sorted(months):
        d = date.fromisoformat(month + "-01")
        if current and ((d - current[-1]).days > 31 or len(current) >= 10):
            yield current
            current = []
        current.append(d)
    if current:
        yield current


def ingest(client, cfg, points):
    rows = []
    failures = 0
    for index, (lat, lon) in enumerate(points, start=1):
        logging.info("MODIS subset %d of %d", index, len(points))
        for batch in batches(cfg.burn_months):
            if failures >= 3:
                client.note("remaining sites", "Stopped after three consecutive failures", "error")
                return pd.DataFrame(rows)
            label = f"{lat},{lon} {batch[0]}"
            with client.attempt(label):
                failures += 1
                before = client.requests
                reply = client.fetch(API, {
                    "latitude": lat, "longitude": lon,
                    "kmAboveBelow": 25, "kmLeftRight": 25,
                    "startDate": batch[0].strftime("A%Y%j"), "endDate": batch[-1].strftime("A%Y%j"),
                }, ttl=86400 * 90)
                if client.requests != before:
                    time.sleep(0.6)
                require(isinstance(reply["subset"], list), "Invalid MODIS subset")
                require(abs(float(reply["latitude"]) - lat) < 0.001 and
                        abs(float(reply["longitude"]) - lon) < 0.001, "Subset location mismatch")
                failures = 0
                for month in batch:
                    with client.attempt(f"{label} {month}"):
                        layers = [s for s in reply["subset"] if s["calendar_date"] == str(month)
                                  and s["band"] in BANDS]
                        require(len(layers) == len(BANDS) and {s["band"] for s in layers} == set(BANDS),
                                "Missing or duplicated monthly layers")
                        require(all(s["modis_date"] == month.strftime("A%Y%j") for s in layers),
                                "Mismatched composite date")
                        rows.append(dict(product="MCD64A1.061", month=str(month), latitude=lat,
                                         longitude=lon, tile=layers[0]["tile"], proc_date=layers[0]["proc_date"],
                                         resolution_m=float(reply["cellsize"]), subset=client.files[-1]))
    return pd.DataFrame(rows)
