import datetime as dt

import pytest

from access import metrics

WK = dt.date(2026, 3, 16)


def rec(i, service="Legal Aid", outcome="Attended", wait=5, week=WK):
    return dict(id=f"B{i}", service=service, outcome=outcome, wait=wait, week=week.isoformat(),
                appt=(week + dt.timedelta(days=2)).isoformat(), bucket="4-7 days", flags=[])


def test_pct_and_percentile():
    assert metrics.pct(1, 4) == 25.0
    assert metrics.pct(1, 0) is None
    assert metrics.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], .9) == 9
    assert metrics.percentile([], .9) is None


def test_wilson_interval_is_sensible():
    lo, hi = metrics.wilson_ci(20, 100)
    assert lo < 20 < hi and 13 < lo < 14 and 28 < hi < 29                   # known value: 13.3% to 28.9%
    assert metrics.wilson_ci(0, 0) is None
    lo0, hi0 = metrics.wilson_ci(0, 10)
    assert lo0 == 0.0 and hi0 > 0                                           # never negative, never a zero-width interval


def test_rates_use_known_outcomes_only():
    rows = [rec(1), rec(2), rec(3, outcome="No-show"), rec(4, outcome="Cancelled"),
            rec(5, outcome="Unknown"), rec(6, outcome="No record")]
    s = metrics.service_stats("Legal Aid", rows, {("Legal Aid", WK): 10}, [WK])
    assert s["known_outcomes"] == 4
    assert s["noshow_rate"] == 25.0 and s["cancel_rate"] == 25.0
    assert s["bookings"] == 6


def test_utilisation_excludes_cancelled_and_counts_overbooking():
    rows = [rec(1), rec(2, outcome="No-show"), rec(3, outcome="Cancelled"), rec(4)]
    s = metrics.service_stats("Legal Aid", rows, {("Legal Aid", WK): 3}, [WK])
    assert s["slots_used"] == 3 and s["capacity"] == 3 and s["utilisation"] == 100.0
    assert s["effective_util"] == pytest.approx(66.7, abs=.05)              # 2 attended / 3 slots
    assert s["overbooked_weeks"] == 0                                       # 3 used is not > 3 slots
    s2 = metrics.service_stats("Legal Aid", rows, {("Legal Aid", WK): 2}, [WK])
    assert s2["overbooked_weeks"] == 1


def test_weeks_without_capacity_are_excluded_not_zeroed():
    other = WK + dt.timedelta(days=7)
    rows = [rec(1), rec(2, week=other)]
    s = metrics.service_stats("Legal Aid", rows, {("Legal Aid", WK): 4}, [WK, other])
    assert s["capacity"] == 4 and s["slots_used"] == 1 and s["weeks_missing_capacity"] == 1


def test_wait_statistics_ignore_missing_waits():
    rows = [rec(1, wait=2), rec(2, wait=4), rec(3, wait=None), rec(4, wait=30)]
    s = metrics.service_stats("Legal Aid", rows, {}, [])
    assert s["with_wait"] == 3 and s["wait_median"] == 4 and s["wait_mean"] == 12.0
