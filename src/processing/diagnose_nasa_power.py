
import pandas as pd

FILE = "data/raw/nasa_power_weather.csv"

df = pd.read_csv(FILE)

variables = ["T2M", "RH2M", "WS10M", "PRECTOTCORR"]

print("\n========== 1. AVAILABILITY BY DATE ==========\n")

df["time"] = pd.to_datetime(df["time"], utc=True)

df["date"] = df["time"].dt.date

print(
    df.groupby("date")[variables]
    .agg(lambda x: x.notna().sum())
    .to_string()
)

print("\n========== 2. AVAILABILITY BY CELL ==========\n")

cell_report = (
    df.groupby(["latitude", "longitude"])
    [variables]
    .agg(["count", "min", "max"])
)

print(cell_report.to_string())

print("\n========== 3. AVAILABILITY BY HOUR ==========\n")

df["hour"] = df["time"].dt.hour

hour_report = (
    df.groupby("hour")[variables]
    .count()
)

print(hour_report.to_string())

print("\n========== 4. EXAMPLES OF MISSING VALUES ==========\n")

missing = df[df["T2M"].isna()]

print(missing.head(15).to_string(index=False))

print("\n========== 5. EXAMPLES OF AVAILABLE VALUES ==========\n")

available = df[df["T2M"].notna()]

print(available.head(15).to_string(index=False))

print("\n========== 6. MISSING PATTERNS ==========\n")

print(
    df[variables]
    .isna()
    .value_counts()
    .to_string()
)

print("\nDiagnostic completed.")
