
import pandas as pd
from pathlib import Path

file_path = Path("data/raw/firms_morocco_combined.csv")

if not file_path.exists():
    raise FileNotFoundError(
        "Combined CSV not found. Check your ingestion script."
    )

df = pd.read_csv(file_path)

print("=" * 50)
print("AGENTICFIRE - NASA FIRMS DATA PROFILING")
print("=" * 50)

# 1. General information
print("\n1. DATASET INFORMATION")
print("Total detections:", len(df))
print("Columns:", df.columns.tolist())

# 2. Missing values
print("\n2. MISSING VALUES")
print(df.isnull().sum())

# 3. Satellite distribution
print("\n3. DETECTIONS BY SATELLITE")
print(df["source"].value_counts())

# 4. Confidence distribution
print("\n4. CONFIDENCE DISTRIBUTION")
print(df["confidence"].value_counts(dropna=False))

# 5. FRP statistics
print("\n5. FRP STATISTICS")
print(df["frp"].describe())

# 6. Detection dates
print("\n6. DETECTION DATES")
print("First date:", df["acq_date"].min())
print("Last date:", df["acq_date"].max())

# 7. Geographic coverage
print("\n7. GEOGRAPHIC COVERAGE")
print("Latitude:", df["latitude"].min(), "to", df["latitude"].max())
print("Longitude:", df["longitude"].min(), "to", df["longitude"].max())

# 8. Potential duplicate observations
duplicates = df.duplicated(
    subset=["latitude", "longitude", "acq_date", "acq_time", "satellite"]
).sum()

print("\n8. POTENTIAL DUPLICATES")
print("Duplicates:", duplicates)

# 9. Save profiling report
report = {
    "metric": [
        "total_detections",
        "missing_values",
        "potential_duplicates"
    ],
    "value": [
        len(df),
        int(df.isnull().sum().sum()),
        int(duplicates)
    ]
}

pd.DataFrame(report).to_csv(
    "data/processed/firms_profile_report.csv",
    index=False
)

print("\nProfiling report saved successfully!")
