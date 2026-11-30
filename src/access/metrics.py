"""Measures: waiting intervals, no-show / cancellation rates, capacity utilisation, comparisons."""
import datetime as dt
import math
import statistics
from typing import Optional

from . import config
from .cleaning import monday_of


def pct(num: int, den: int) -> Optional[float]:
    return round(100 * num / den, 1) if den else None


def wilson_ci(successes: int, n: int, z: float = 1.96) -> Optional[tuple[float, float]]:
    """95% Wilson score interval for a proportion, in percent. Better than normal approx for small n."""
    if not n:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1)


def percentile(values: list, p: float):
    """Nearest-rank percentile (p in 0..1)."""
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


def week_range(records: list[dict]) -> list[dt.date]:
    dates = [dt.date.fromisoformat(r["appt"]) for r in records if r["appt"]]
    week, last = monday_of(min(dates)), monday_of(max(dates))
    out = []
    while week <= last:
        out.append(week)
        week += dt.timedelta(days=7)
    return out


def service_stats(service: Optional[str], rows: list[dict], capacity: dict, weeks: list[dt.date]) -> dict:
    """All measures for one service (or, with service=None, wait/outcome measures for any set of rows)."""
    waits = [r["wait"] for r in rows if r["wait"] is not None]
    known = [r for r in rows if r["outcome"] in config.KNOWN_OUTCOMES]
    attended = sum(r["outcome"] == "Attended" for r in known)
    no_show = sum(r["outcome"] == "No-show" for r in known)
    cancelled = sum(r["outcome"] == "Cancelled" for r in known)

    cap_total = used_total = attended_total = overbooked = weeks_missing = 0
    if service:
        by_week: dict[str, list[dict]] = {}
        for r in rows:
            by_week.setdefault(r["week"], []).append(r)
        for wk in weeks:
            slots = capacity.get((service, wk))
            if slots is None:
                weeks_missing += 1
                continue
            wrows = by_week.get(wk.isoformat(), [])
            used = sum(r["outcome"] != "Cancelled" for r in wrows)     # a slot is held unless cancelled
            cap_total += slots
            used_total += used
            attended_total += sum(r["outcome"] == "Attended" for r in wrows)
            overbooked += used > slots

    return dict(
        service=service or "All services", bookings=len(rows), with_wait=len(waits),
        wait_mean=round(statistics.mean(waits), 1) if waits else None,
        wait_median=statistics.median(waits) if waits else None,
        wait_p90=percentile(waits, .9),
        known_outcomes=len(known), attended=attended, no_show=no_show, cancelled=cancelled,
        noshow_rate=pct(no_show, len(known)), noshow_ci=wilson_ci(no_show, len(known)),
        cancel_rate=pct(cancelled, len(known)), cancel_ci=wilson_ci(cancelled, len(known)),
        capacity=cap_total, slots_used=used_total, attended_slots=attended_total,
        utilisation=pct(used_total, cap_total), effective_util=pct(attended_total, cap_total),
        overbooked_weeks=overbooked, weeks_missing_capacity=weeks_missing,
    )


def compute(records: list[dict], capacity: dict) -> dict:
    """Return every measure used by the dashboard and report."""
    valid = [r for r in records if r["service"] in config.SERVICE_ALIASES]
    weeks = week_range(valid)
    services = [service_stats(s, [r for r in valid if r["service"] == s], capacity, weeks)
                for s in config.SERVICE_ALIASES]

    overall = service_stats(None, valid, capacity, weeks)
    overall["capacity"] = sum(s["capacity"] for s in services)
    overall["slots_used"] = sum(s["slots_used"] for s in services)
    overall["attended_slots"] = sum(s["attended_slots"] for s in services)
    overall["utilisation"] = pct(overall["slots_used"], overall["capacity"])
    overall["effective_util"] = pct(overall["attended_slots"], overall["capacity"])
    overall["overbooked_weeks"] = sum(s["overbooked_weeks"] for s in services)

    # weekly trend (only weeks with capacity data and enough outcomes)
    weekly = []
    for wk in weeks:
        cap_t = used_t = known = ns = 0
        for s in config.SERVICE_ALIASES:
            wrows = [r for r in valid if r["service"] == s and r["week"] == wk.isoformat()]
            known += sum(r["outcome"] in config.KNOWN_OUTCOMES for r in wrows)
            ns += sum(r["outcome"] == "No-show" for r in wrows)
            slots = capacity.get((s, wk))
            if slots is not None:
                cap_t += slots
                used_t += sum(r["outcome"] != "Cancelled" for r in wrows)
        if cap_t and known >= config.MIN_WEEK_RECORDS:
            weekly.append(dict(week=wk.isoformat(), capacity=cap_t, used=used_t, known=known,
                               utilisation=pct(used_t, cap_t), noshow_rate=pct(ns, known)))

    # wait distribution per service
    buckets = [b[0] for b in config.WAIT_BUCKETS]
    dist = {s: {b: 0 for b in buckets} for s in config.SERVICE_ALIASES}
    for r in valid:
        if r["bucket"]:
            dist[r["service"]][r["bucket"]] += 1

    # outcome rates by wait bucket (all services pooled)
    by_bucket = []
    for b in buckets:
        known = [r for r in valid if r["bucket"] == b and r["outcome"] in config.KNOWN_OUTCOMES]
        ns = sum(r["outcome"] == "No-show" for r in known)
        cx = sum(r["outcome"] == "Cancelled" for r in known)
        by_bucket.append(dict(bucket=b, n=len(known), noshow_rate=pct(ns, len(known)), noshow_ci=wilson_ci(ns, len(known)),
                              cancel_rate=pct(cx, len(known))))

    # short vs long wait comparison
    def group(pred):
        k = [r for r in valid if r["wait"] is not None and pred(r["wait"]) and r["outcome"] in config.KNOWN_OUTCOMES]
        ns = sum(r["outcome"] == "No-show" for r in k)
        cx = sum(r["outcome"] == "Cancelled" for r in k)
        return dict(n=len(k), noshow=pct(ns, len(k)), noshow_ci=wilson_ci(ns, len(k)), cancel=pct(cx, len(k)))

    wait_effect = dict(threshold=config.LONG_WAIT_DAYS,
                       short=group(lambda w: w <= config.LONG_WAIT_DAYS),
                       long=group(lambda w: w > config.LONG_WAIT_DAYS))

    dates = [r["appt"] for r in valid if r["appt"]]
    return dict(overall=overall, services=services, weekly=weekly, buckets=buckets, dist=dist,
                by_bucket=by_bucket, wait_effect=wait_effect, range=dict(first=min(dates), last=max(dates)))


def interpret(m: dict, issues: list[dict]) -> list[str]:
    """Plain-language findings generated from the computed measures."""
    s, o, we = m["services"], m["overall"], m["wait_effect"]
    ok = [x for x in s if x["wait_median"] is not None]
    slow, fast = max(ok, key=lambda x: x["wait_median"]), min(ok, key=lambda x: x["wait_median"])
    hi_ns = max(s, key=lambda x: x["noshow_rate"] or 0)
    hi_cx = max(s, key=lambda x: x["cancel_rate"] or 0)
    hi_ut = max(s, key=lambda x: x["utilisation"] or 0)
    lo_ut = min(s, key=lambda x: x["utilisation"] or 1e9)
    by = {i["issue"]: i["records"] for i in issues}
    no_outcome = by.get("Bookings with no attendance record", 0) + by.get("Blank or unrecognised outcome", 0)
    bad_dates = by.get("Missing request date", 0) + by.get("Appointment dated before request", 0)
    t = we["threshold"]
    return [
        f"Access is uneven: {slow['service']} has the longest median wait ({slow['wait_median']:g} days, 90th percentile "
        f"{slow['wait_p90']} days) compared with {fast['service']} ({fast['wait_median']:g} days).",
        f"Overall, {o['noshow_rate']}% of appointments with a known outcome were no-shows and {o['cancel_rate']}% were cancelled. "
        f"No-shows are highest for {hi_ns['service']} ({hi_ns['noshow_rate']}%) and cancellations for {hi_cx['service']} ({hi_cx['cancel_rate']}%).",
        f"Longer waits go with missed care: bookings waiting more than {t} days had a {we['long']['noshow']}% no-show rate and "
        f"{we['long']['cancel']}% cancellation rate, against {we['short']['noshow']}% and {we['short']['cancel']}% for waits of {t} days or less.",
        f"Capacity use ranges from {lo_ut['utilisation']}% ({lo_ut['service']}) to {hi_ut['utilisation']}% ({hi_ut['service']}), yet "
        f"{o['overbooked_weeks']} service-weeks were overbooked. Demand is uneven rather than short overall; slots released by "
        f"cancellations and no-shows could be re-offered to shorten waits.",
        f"Data gaps limit precision: {no_outcome} bookings lack a usable outcome, {bad_dates} have unusable dates and "
        f"{by.get('Bookings in weeks with no capacity row', 0)} fall in weeks with no capacity record. Each measure uses only records where its fields are present.",
    ]
