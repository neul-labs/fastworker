"""cron_next agrees with the minute-scanning reference on random schedules."""

import random
from datetime import datetime, timedelta


def reference_cron_next(expression, from_time):
    from fastworker.tasks.schedules import _parse_cron_field

    minute_field, hour_field, dom_field, month_field, dow_field = expression.split()
    minutes = _parse_cron_field(minute_field, 0, 59)
    hours = _parse_cron_field(hour_field, 0, 23)
    doms = _parse_cron_field(dom_field, 1, 31)
    months = _parse_cron_field(month_field, 1, 12)
    dows = _parse_cron_field(dow_field, 0, 6)
    candidate = from_time.replace(second=0, microsecond=0) + timedelta(minutes=1)
    end = from_time + timedelta(days=730)
    while candidate <= end:
        if (
            candidate.month in months
            and candidate.day in doms
            and candidate.hour in hours
            and candidate.minute in minutes
            and candidate.weekday() in dows
        ):
            return candidate
        candidate += timedelta(minutes=1)
    return None


def test_fast_cron_matches_reference():
    from fastworker.tasks.schedules import cron_next

    rng = random.Random(7)
    start = datetime(2026, 3, 1, 12, 0)
    for _ in range(40):
        expression = " ".join(
            [
                str(rng.choice([0, 15, 30, 45])),
                str(rng.choice([0, 6, 12, 18])),
                str(rng.choice([1, 15, 28])),
                str(rng.choice([1, 4, 10])),
                str(rng.choice([0, 3, 6])),
            ]
        )
        t = start + timedelta(days=rng.randint(0, 60), minutes=rng.randint(0, 1440))
        assert cron_next(expression, t) == reference_cron_next(expression, t)


def test_sparse_cron_is_fast():
    import time

    from fastworker.tasks.schedules import cron_next

    before = time.perf_counter()
    result = cron_next("0 0 29 2 *", datetime(2026, 3, 1))
    elapsed = time.perf_counter() - before
    assert result is not None
    assert elapsed < 0.01
