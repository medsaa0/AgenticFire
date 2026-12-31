"""Phase 1 configuration. Credentials are deliberately excluded from manifests."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
BBOX = (-13, 20, -1, 36)
BASE_POINTS = [(34.03, -6.84), (31.63, -8.0), (30.43, -9.6), (26.75, -11.67)]


@dataclass(frozen=True)
class Settings:
    day: date
    days: int = 5
    open_km: float = 15
    power_km: float = 40
    ndvi_days: int = 30
    cloud_percent: float = 50
    burn_km: float = 5
    burn_months: tuple = ("2022-06", "2022-07", "2022-08", "2022-09")
    sentinel_sites: int = 64
    as_of: str | None = None

    @property
    def start(self):
        return self.day - timedelta(days=self.days - 1)

    def __post_init__(self):
        if not 1 <= self.days <= 10 or not 1 <= self.ndvi_days <= 365:
            raise ValueError("Invalid FIRMS or Sentinel time window")
        if not 0 <= self.cloud_percent <= 100 or self.sentinel_sites < 1:
            raise ValueError("Invalid cloud or site limit")
        if any(not 0 < v <= 100 for v in (self.open_km, self.power_km, self.burn_km)):
            raise ValueError("Spatial radii must be in (0, 100] km")
        for month in self.burn_months:
            date.fromisoformat(month + "-01")

    @classmethod
    def load(cls):
        load_dotenv(ROOT / ".env")
        now = datetime.now(timezone.utc)
        default = cls(now.date())
        args = {"day": default.day, "as_of": now.isoformat()}
        for key, val in vars(default).items():
            if key == "as_of":
                continue
            value = os.getenv("AF_DATE" if key == "day" else "AF_" + key.upper())
            if value:
                if key == "day":
                    args[key] = date.fromisoformat(value)
                elif key == "burn_months":
                    args[key] = tuple(dict.fromkeys(s.strip() for s in value.split(",")))
                else:
                    args[key] = (float if key.endswith("_km") or key == "cloud_percent" else int)(value)
        if args["day"] > now.date():
            raise ValueError("AF_DATE must be today or earlier (UTC)")
        return cls(**args)
