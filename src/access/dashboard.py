"""Render the HTML dashboard (data embedded as JSON).

The same template serves two modes: a static, read-only file (live=False) and the live web app (live=True),
where the page shows the "Add an appointment" form and can record outcomes.
"""
import datetime as dt
import json
from pathlib import Path

from . import config


def build_payload(metrics: dict, clean_result, interpretation: list[str]) -> dict:
    return dict(
        generated=dt.date.today().isoformat(),
        counts=clean_result.raw_counts,
        range=metrics["range"], overall=metrics["overall"], services=metrics["services"],
        weekly=metrics["weekly"], buckets=metrics["buckets"], dist=metrics["dist"],
        by_bucket=metrics["by_bucket"], wait_effect=metrics["wait_effect"],
        issues=clean_result.issues, interpretation=interpretation, records=clean_result.records,
    )


def render_html(payload: dict, live: bool = False) -> str:
    html = config.TEMPLATE_PATH.read_text(encoding="utf-8")
    blob = json.dumps(dict(payload, live=live), separators=(",", ":")).replace("</", "<\\/")
    return html.replace("__DATA__", blob)


def render(metrics: dict, clean_result, interpretation: list[str], out_path: Path = config.DASHBOARD_PATH) -> Path:
    """Write the static (read-only) dashboard file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_html(build_payload(metrics, clean_result, interpretation)), encoding="utf-8")
    return out_path
