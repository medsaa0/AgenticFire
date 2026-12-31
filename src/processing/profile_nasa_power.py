
from pathlib import Path

import pandas as pd


# --------------------------------------------------
# 1. Configuration
# --------------------------------------------------

INPUT_FILE = Path("data/raw/nasa_power_weather.csv")
OUTPUT_DIR = Path("data/processed")

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 60)
print("       NASA POWER DATA PROFILING")
print("=" * 60)


# --------------------------------------------------
# 2. Chargement des données
# --------------------------------------------------

print("\n[1] Loading NASA POWER data...")

df = pd.read_csv(INPUT_FILE)

print(f"Number of records: {len(df)}")
print(f"Number of columns: {len(df.columns)}")


# --------------------------------------------------
# 3. Structure des données
# --------------------------------------------------

print("\n[2] Dataset structure")

print("\nColumns:")
for column in df.columns:
    print(f"- {column}")

print("\nData types:")
print(df.dtypes)

print("\nFirst 5 records:")
print(df.head())


# --------------------------------------------------
# 4. Valeurs manquantes
# --------------------------------------------------

print("\n[3] Missing values")

missing = df.isnull().sum()

for column, count in missing.items():
    percentage = count / len(df) * 100 if len(df) else 0
    print(f"{column}: {count} ({percentage:.2f}%)")


# --------------------------------------------------
# 5. Doublons
# --------------------------------------------------

print("\n[4] Duplicate records")

duplicate_count = df.duplicated().sum()

print(f"Exact duplicate rows: {duplicate_count}")


# --------------------------------------------------
# 6. Cellules géographiques
# --------------------------------------------------

print("\n[5] Geographic cells")

latitude_candidates = ["latitude", "lat"]
longitude_candidates = ["longitude", "lon", "long"]

lat_col = next(
    (c for c in latitude_candidates if c in df.columns),
    None
)

lon_col = next(
    (c for c in longitude_candidates if c in df.columns),
    None
)

if lat_col and lon_col:
    unique_cells = df[[lat_col, lon_col]].drop_duplicates()

    print(f"Latitude column: {lat_col}")
    print(f"Longitude column: {lon_col}")
    print(f"Unique geographical cells: {len(unique_cells)}")

    records_per_cell = (
        df.groupby([lat_col, lon_col])
        .size()
        .reset_index(name="record_count")
    )

    print("\nRecords per cell:")
    print(records_per_cell.to_string(index=False))

    records_per_cell.to_csv(
        OUTPUT_DIR / "nasa_power_cell_summary.csv",
        index=False
    )
else:
    print("Latitude/longitude columns not detected.")
    print("Check the column names above.")


# --------------------------------------------------
# 7. Dates
# --------------------------------------------------

print("\n[6] Date coverage")

time_candidates = ["time", "datetime", "date", "timestamp"]

time_col = next(
    (c for c in time_candidates if c in df.columns),
    None
)

if time_col:
    dates = pd.to_datetime(df[time_col], errors="coerce")

    print(f"Time column: {time_col}")
    print(f"Valid dates: {dates.notna().sum()}")
    print(f"Invalid dates: {dates.isna().sum()}")

    if dates.notna().any():
        print(f"Start date: {dates.min()}")
        print(f"End date: {dates.max()}")
else:
    print("No recognizable time column detected.")


# --------------------------------------------------
# 8. Statistiques numériques
# --------------------------------------------------

print("\n[7] Numerical statistics")

numeric_df = df.select_dtypes(include="number")

if not numeric_df.empty:
    print(numeric_df.describe().round(2).to_string())
else:
    print("No numerical columns detected.")


# --------------------------------------------------
# 9. Sauvegarde du rapport
# --------------------------------------------------

report_path = OUTPUT_DIR / "nasa_power_profile.txt"

with open(report_path, "w", encoding="utf-8") as file:
    file.write("NASA POWER DATA PROFILE\n")
    file.write("=" * 50 + "\n\n")

    file.write(f"Records: {len(df)}\n")
    file.write(f"Columns: {len(df.columns)}\n")
    file.write(f"Exact duplicates: {duplicate_count}\n\n")

    file.write("COLUMNS:\n")
    file.write(str(df.dtypes))
    file.write("\n\nMISSING VALUES:\n")
    file.write(str(missing))
    file.write("\n\nNUMERICAL STATISTICS:\n")
    file.write(str(numeric_df.describe()))

print(f"\nReport saved: {report_path}")

print("\n" + "=" * 60)
print("NASA POWER PROFILING COMPLETED")
print("=" * 60)
