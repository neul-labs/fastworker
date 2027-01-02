"""Tests for schedule configuration and cron parsing."""

from datetime import datetime

import pytest

from fastworker.tasks.schedules import (
    ScheduleConfig,
    _parse_cron_field,
    compute_next_eta,
    cron_next,
)


class TestParseCronField:
    def test_star(self):
        assert _parse_cron_field("*", 0, 5) == {0, 1, 2, 3, 4, 5}

    def test_single_value(self):
        assert _parse_cron_field("3", 0, 5) == {3}

    def test_range(self):
        assert _parse_cron_field("1-3", 0, 5) == {1, 2, 3}

    def test_list(self):
        assert _parse_cron_field("1,3,5", 0, 5) == {1, 3, 5}

    def test_step(self):
        assert _parse_cron_field("*/2", 0, 5) == {0, 2, 4}

    def test_range_with_step(self):
        assert _parse_cron_field("1-5/2", 0, 5) == {1, 3, 5}

    def test_out_of_range_rejected(self):
        with pytest.raises(ValueError, match="'7' is not between 0 and 5"):
            _parse_cron_field("3,7", 0, 5)


class TestCronNext:
    def test_every_minute(self):
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = cron_next("* * * * *", now)
        assert result == datetime(2026, 1, 1, 12, 1)

    def test_specific_minute(self):
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = cron_next("30 * * * *", now)
        assert result == datetime(2026, 1, 1, 12, 30)

    def test_next_hour(self):
        now = datetime(2026, 1, 1, 12, 30, 0)
        result = cron_next("15 * * * *", now)
        assert result == datetime(2026, 1, 1, 13, 15)

    def test_every_5_minutes(self):
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = cron_next("*/5 * * * *", now)
        assert result == datetime(2026, 1, 1, 12, 5)

    def test_daily_at_midnight(self):
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = cron_next("0 0 * * *", now)
        assert result == datetime(2026, 1, 2, 0, 0)

    def test_weekdays_only(self):
        now = datetime(2026, 1, 2, 12, 0, 0)  # Friday
        result = cron_next("0 9 * * 1-5", now)
        assert result == datetime(2026, 1, 5, 9, 0)  # Monday

    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            ("0 3 * * 0", datetime(2026, 1, 4, 3, 0)),  # Sunday
            ("0 3 * * 7", datetime(2026, 1, 4, 3, 0)),  # also Sunday
            ("0 9 * * 6", datetime(2026, 1, 3, 9, 0)),  # Saturday
            ("0 9 * * 6-7", datetime(2026, 1, 3, 9, 0)),
        ],
    )
    def test_day_of_week_numbering(self, expression, expected):
        now = datetime(2026, 1, 2, 12, 0, 0)  # Friday
        assert cron_next(expression, now) == expected

    @pytest.mark.parametrize(
        ("expression", "now", "expected"),
        [
            # Both restricted: the 1st of the month, or a Monday
            ("0 0 1 * 1", datetime(2026, 1, 6, 12, 0), datetime(2026, 1, 12, 0, 0)),
            ("0 0 1 * 1", datetime(2026, 1, 31, 12, 0), datetime(2026, 2, 1, 0, 0)),
            # Only one restricted
            ("0 0 1 * *", datetime(2026, 1, 6, 12, 0), datetime(2026, 2, 1, 0, 0)),
            ("0 0 * * 1", datetime(2026, 1, 31, 12, 0), datetime(2026, 2, 2, 0, 0)),
            # A step over "*" does not count as restricted: Mondays with an odd date
            ("0 0 */2 * 1", datetime(2026, 1, 6, 12, 0), datetime(2026, 1, 19, 0, 0)),
        ],
    )
    def test_day_of_month_and_day_of_week(self, expression, now, expected):
        assert cron_next(expression, now) == expected

    def test_invalid_expression(self):
        with pytest.raises(ValueError, match="must have 5 fields"):
            cron_next("* * * *", datetime.now())


class TestScheduleConfig:
    def test_interval_only(self):
        config = ScheduleConfig(repeat_interval=60)
        assert config.repeat_interval == 60
        assert config.cron_expression is None

    def test_cron_only(self):
        config = ScheduleConfig(cron_expression="*/5 * * * *")
        assert config.cron_expression == "*/5 * * * *"

    def test_both_raises(self):
        with pytest.raises(ValueError, match="Cannot specify both"):
            ScheduleConfig(repeat_interval=60, cron_expression="* * * * *")

    def test_neither_raises(self):
        with pytest.raises(ValueError, match="Must specify"):
            ScheduleConfig()

    def test_negative_interval_raises(self):
        with pytest.raises(ValueError, match="must be positive"):
            ScheduleConfig(repeat_interval=-1)

    def test_with_repeat_count(self):
        config = ScheduleConfig(repeat_interval=60, repeat_count=10)
        assert config.repeat_count == 10


class TestComputeNextEta:
    def test_interval_first_run(self):
        config = ScheduleConfig(repeat_interval=60)
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = compute_next_eta(config, now, 0)
        assert result == datetime(2026, 1, 1, 12, 1, 0)

    def test_repeat_count_exceeded(self):
        config = ScheduleConfig(repeat_interval=60, repeat_count=3)
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = compute_next_eta(config, now, 3)
        assert result is None

    def test_repeat_count_not_exceeded(self):
        config = ScheduleConfig(repeat_interval=60, repeat_count=3)
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = compute_next_eta(config, now, 2)
        assert result is not None

    def test_repeat_until_passed(self):
        config = ScheduleConfig(
            repeat_interval=60,
            repeat_until=datetime(2026, 1, 1, 12, 30, 0),
        )
        now = datetime(2026, 1, 1, 12, 31, 0)
        result = compute_next_eta(config, now, 0)
        assert result is None

    def test_cron_based(self):
        config = ScheduleConfig(cron_expression="0 * * * *")
        now = datetime(2026, 1, 1, 12, 0, 0)
        result = compute_next_eta(config, now, 0)
        assert result == datetime(2026, 1, 1, 13, 0)


class TestInvalidCron:
    @pytest.mark.parametrize(
        ("expression", "field"),
        [
            ("60 * * * *", "minute"),
            ("* 24 * * *", "hour"),
            ("* * 0 * *", "day-of-month"),
            ("* * * 13 *", "month"),
            ("* * * * 8", "day-of-week"),
            ("*/0 * * * *", "minute"),
            ("*/-5 * * * *", "minute"),
            ("a * * * *", "minute"),
            ("0 9 * * MON", "day-of-week"),
            ("1- * * * *", "minute"),
            ("1,,2 * * * *", "minute"),
            ("1/2/3 * * * *", "minute"),
            ("50-70 * * * *", "minute"),
            ("* 17-9 * * *", "hour"),
        ],
    )
    def test_rejected_when_created(self, expression, field):
        with pytest.raises(ValueError, match=f"Invalid cron {field} field"):
            ScheduleConfig(cron_expression=expression)

    def test_wrong_number_of_fields_rejected_when_created(self):
        with pytest.raises(ValueError, match="5 fields"):
            ScheduleConfig(cron_expression="* * * *")

    @pytest.mark.parametrize("expression", ["*/15 9-17 * * 1-5", "0 0 1,15 * 7", "5-5 * * * *"])
    def test_valid_expressions_accepted(self, expression):
        assert ScheduleConfig(cron_expression=expression).cron_expression == expression

    def test_task_decorator_fails_at_import_time(self):
        from fastworker.tasks.registry import task

        with pytest.raises(ValueError, match="minute"):

            @task(cron="60 * * * *")
            def never_registered():
                pass
