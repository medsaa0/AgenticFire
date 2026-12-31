from datetime import timedelta

import pandas as pd

from utils.api_helpers import require

API = "https://archive-api.open-meteo.com/v1/archive"
UNITS = {"temperature_2m": "°C", "relative_humidity_2m": "%", "wind_speed_10m": "km/h",
         "wind_direction_10m": "°", "precipitation": "mm", "rain": "mm", "apparent_temperature": "°C"}


def parse(item, point):
    hourly = item["hourly"]
    require(item["utc_offset_seconds"] == 0 and item["timezone"] in ("GMT", "UTC"), "Non-UTC response")
    require(set(UNITS) <= hourly.keys() and isinstance(hourly["time"], list)
            and len(hourly["time"]) > 0, "Empty or incomplete hourly response")
    require(all(isinstance(hourly[k], list) and len(hourly[k]) == len(hourly["time"])
                for k in UNITS), "Inconsistent hourly arrays")
    frame = pd.DataFrame({k: hourly[k] for k in ["time", *UNITS]})
    frame["latitude"], frame["longitude"] = item["latitude"], item["longitude"]
    frame["requested_lat"], frame["requested_lon"] = point
    frame["elevation_m"] = item.get("elevation")
    frame["time_standard"] = "UTC"
    for field in UNITS:
        frame[field + "_unit"] = item["hourly_units"].get(field)
    return frame


def ingest(client, cfg, points):
    frames = []
    points = list(dict.fromkeys(points))
    for i in range(0, len(points), 25):
        batch = points[i:i + 25]
        with client.attempt(f"batch {i // 25 + 1}"):
            response = client.fetch(API, {
                "latitude": ",".join(str(lat) for lat, _ in batch),
                "longitude": ",".join(str(lon) for _, lon in batch),
                "start_date": str(cfg.start - timedelta(days=1)), "end_date": str(cfg.day),
                "timezone": "GMT", "hourly": ",".join(UNITS), "wind_speed_unit": "kmh",
                "temperature_unit": "celsius", "precipitation_unit": "mm",
            }, ttl=3600)
            items = response if isinstance(response, list) else [response]
            require(len(items) == len(batch), "Location count mismatch")
            for point, item in zip(batch, items):
                with client.attempt(str(point)):
                    frames.append(parse(item, point))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
