"""Pandas/NumPy analytics and Matplotlib chart exports for AccessNexus."""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from . import config


def load_source_frames(data_dir: Path = config.DATA_DIR) -> dict[str, pd.DataFrame]:
    """Load source CSV files with Pandas; retain blanks for explicit quality profiling."""
    files = {
        "requests": data_dir / "requests.csv",
        "attendance": data_dir / "attendance.csv",
        "capacity": data_dir / "capacity.csv",
    }
    return {
        name: pd.read_csv(path, dtype=str, keep_default_na=False)
        for name, path in files.items()
    }


def profile_sources(data_dir: Path = config.DATA_DIR) -> dict:
    """Summarise missing cells and duplicate rows in each source file."""
    profile = {}
    for name, frame in load_source_frames(data_dir).items():
        profile[name] = {
            "rows": int(len(frame)),
            "columns": list(frame.columns),
            "missing_by_column": {
                str(column): int(frame[column].astype(str).str.strip().eq("").sum())
                for column in frame.columns
            },
            "duplicate_rows": int(frame.duplicated().sum()),
        }
    return profile


def appointment_frame(records: list[dict]) -> pd.DataFrame:
    """Convert the cleaned application records into a typed Pandas DataFrame."""
    frame = pd.DataFrame(records)
    if frame.empty:
        return frame
    if "wait" in frame.columns:
        frame["wait"] = pd.to_numeric(frame["wait"], errors="coerce")
    for column in ("req", "appt"):
        if column in frame.columns:
            frame[column] = pd.to_datetime(frame[column], errors="coerce")
    return frame


def pandas_summary(records: list[dict]) -> dict:
    """Pandas descriptive statistics and NumPy summary calculations."""
    frame = appointment_frame(records)
    if frame.empty:
        return {
            "total_bookings": 0, "average_wait_days": None,
            "median_wait_days": None, "wait_std_days": None,
            "service_counts": [], "outcome_counts": []
        }

    waits = frame["wait"].dropna().to_numpy(dtype=float) if "wait" in frame else np.array([])
    service_counts = (
        frame["service"].value_counts(dropna=False)
        .rename_axis("service").reset_index(name="bookings").to_dict(orient="records")
    )
    outcome_counts = (
        frame["outcome"].value_counts(dropna=False)
        .rename_axis("outcome").reset_index(name="bookings").to_dict(orient="records")
    )
    return {
        "total_bookings": int(len(frame)),
        "average_wait_days": round(float(np.mean(waits)), 2) if waits.size else None,
        "median_wait_days": round(float(np.median(waits)), 2) if waits.size else None,
        "wait_std_days": round(float(np.std(waits, ddof=0)), 2) if waits.size else None,
        "service_counts": service_counts,
        "outcome_counts": outcome_counts,
    }


def export_charts(metrics: dict, output_dir: Path) -> list[str]:
    """Save report-ready Matplotlib PNGs; does not modify the dashboard UI."""
    output_dir.mkdir(parents=True, exist_ok=True)
    created = []
    services = metrics.get("services", [])

    if services:
        labels = [item["service"] for item in services]
        waits = [item["wait_median"] or 0 for item in services]
        fig, ax = plt.subplots(figsize=(9, 4.5))
        ax.bar(labels, waits)
        ax.set(title="AccessNexus — Median Waiting Time by Service", ylabel="Days")
        ax.tick_params(axis="x", rotation=25)
        fig.tight_layout()
        target = output_dir / "median_wait_by_service.png"
        fig.savefig(target, dpi=150)
        plt.close(fig)
        created.append(str(target))

        utilisation = [item["utilisation"] or 0 for item in services]
        fig, ax = plt.subplots(figsize=(9, 4.5))
        ax.bar(labels, utilisation)
        ax.set(title="AccessNexus — Capacity Utilisation by Service", ylabel="Percent")
        ax.tick_params(axis="x", rotation=25)
        fig.tight_layout()
        target = output_dir / "capacity_utilisation_by_service.png"
        fig.savefig(target, dpi=150)
        plt.close(fig)
        created.append(str(target))

    weekly = metrics.get("weekly", [])
    if weekly:
        x_values = [item["week"] for item in weekly]
        y_values = [item["noshow_rate"] or 0 for item in weekly]
        fig, ax = plt.subplots(figsize=(9, 4))
        ax.plot(x_values, y_values, marker="o")
        ax.set(title="AccessNexus — Weekly No-show Trend",
               xlabel="Week starting", ylabel="No-show rate (%)")
        ax.tick_params(axis="x", rotation=35)
        ax.grid(True, alpha=0.25)
        fig.tight_layout()
        target = output_dir / "weekly_no_show_trend.png"
        fig.savefig(target, dpi=150)
        plt.close(fig)
        created.append(str(target))
    return created
