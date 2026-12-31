from io import BytesIO
import os

import pandas as pd

from utils.api_helpers import require
from utils.config import BBOX

API = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
SOURCES = {"VIIRS_SNPP_NRT": "N", "VIIRS_NOAA20_NRT": "N20", "VIIRS_NOAA21_NRT": "N21"}
FIELDS = "latitude longitude bright_ti4 scan track acq_date acq_time satellite instrument confidence version bright_ti5 frp daynight".split()


def ingest(client, cfg):
    key = os.getenv("NASA_FIRMS_MAP_KEY", "").strip()
    require(key, "NASA_FIRMS_MAP_KEY missing")
    area = ",".join(map(str, BBOX))
    frames = []
    for source in SOURCES:
        with client.attempt(source):
            url = f"{API}/{key}/{source}/{area}/{cfg.days}/{cfg.start}"
            payload = client.fetch(url, csv_key=key)
            require(payload.strip(), "Empty FIRMS response")
            data = pd.read_csv(BytesIO(payload), dtype=str)
            require(set(FIELDS) <= set(data), "Invalid FIRMS CSV header or API error")
            if data.empty:
                client.note(source, "No detections (header only)")
            data["source"] = source
            frames.append(data)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
