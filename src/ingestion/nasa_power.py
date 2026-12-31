from datetime import timedelta
import logging
import time

import pandas as pd

from utils.api_helpers import require
from utils.config import BBOX

API = "https://power.larc.nasa.gov/api/temporal/hourly/point"
UNITS = {"T2M": "C", "RH2M": "%", "WS10M": "m/s", "PRECTOTCORR": "mm/hour"}


def cells(points):
    west, south, east, north = BBOX
    return sorted({(max(south, min(north, round(lat / 0.5) * 0.5)),
                    max(west, min(east, round(lon / 0.625) * 0.625))) for lat, lon in points})


def parse(data, point):
    header = data["header"]
    require(header["time_standard"] == "UTC", "POWER returned non-UTC time")
    series = data["properties"]["parameter"]
    require(all(isinstance(series.get(k), dict) and series[k] for k in UNITS),
            "Missing hourly parameters")
    frame = pd.DataFrame({k: series[k] for k in UNITS})
    frame.index.name = "time"
    frame = frame.reset_index()
    lon, lat = data["geometry"]["coordinates"][:2]
    require(abs(lat - point[0]) < 0.001 and abs(lon - point[1]) < 0.001, "Coordinate mismatch")
    frame["latitude"], frame["longitude"] = lat, lon
    frame["time_standard"] = header["time_standard"]
    frame["fill_value"] = float(header["fill_value"])
    frame["model_sources"] = ",".join(header.get("sources", []))
    for field in UNITS:
        frame[field + "_unit"] = data["parameters"][field]["units"]
    return frame


def ingest(client, cfg, points):
    frames = []
    failures = 0
    grid = cells(points)
    for index, point in enumerate(grid, start=1):
        if index % 10 == 0:
            logging.info("POWER cell %d of %d", index, len(grid))
        if failures >= 3:
            client.note("remaining points", "Stopped after three consecutive failures", "error")
            break
        with client.attempt(str(point)):
            failures += 1
            count = client.requests
            data = client.fetch(API, {
                "community": "AG", "parameters": ",".join(UNITS), "format": "JSON",
                "latitude": point[0], "longitude": point[1], "time-standard": "UTC",
                "start": (cfg.start - timedelta(days=4)).strftime("%Y%m%d"),
                "end": cfg.day.strftime("%Y%m%d"),
            }, ttl=6 * 3600)
            if client.requests > count:
                time.sleep(1)
            frames.append(parse(data, point))
            failures = 0
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
