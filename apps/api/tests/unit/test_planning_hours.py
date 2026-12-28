"""OSM opening_hours, the common subset the critic reads (T-124, §10.4 "when parsed").

Anything outside the subset is None, so the critic says "not verified" (info) rather
than guessing an hour.
"""

import pytest

from app.planning.hours import Hours, parse_hours

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)


def test_all_day_every_day() -> None:
    hours = parse_hours("24/7")

    assert hours is not None
    assert all(hours.on(day) == ((0, 1440),) for day in range(7))
    assert hours.fits(SUN, 0, 1440)


def test_a_bare_time_range_is_every_day() -> None:
    hours = parse_hours("08:00-17:30")

    assert hours == Hours((((480, 1050),),) * 7)


def test_weekday_ranges_and_lists() -> None:
    hours = parse_hours("Mo-Fr 09:00-17:00; Sa,Su 10:00-14:00")

    assert hours is not None
    assert hours.on(MON) == hours.on(FRI) == ((540, 1020),)
    assert hours.on(SAT) == hours.on(SUN) == ((600, 840),)


def test_a_range_can_wrap_the_week() -> None:
    hours = parse_hours("Fr-Mo 10:00-18:00")

    assert hours is not None
    assert [bool(hours.on(day)) for day in range(7)] == [True, False, False, False] + [True] * 3


def test_days_no_rule_names_are_closed() -> None:
    hours = parse_hours("Tu-Su 09:30-17:00")

    assert hours is not None
    assert hours.on(MON) == ()
    assert not hours.fits(MON, 600, 660)


def test_a_later_rule_replaces_an_earlier_one_for_its_days() -> None:
    hours = parse_hours("Mo-Su 09:00-18:00; We off; Su closed")

    assert hours is not None
    assert hours.on(WED) == hours.on(SUN) == ()
    assert hours.on(THU) == ((540, 1080),)


def test_split_hours_and_the_whole_visit_must_fit_one_interval() -> None:
    hours = parse_hours("Mo-Sa 09:00-13:00, 16:00-20:00")

    assert hours is not None
    assert hours.on(TUE) == ((540, 780), (960, 1200))
    assert hours.fits(TUE, 600, 720)
    assert not hours.fits(TUE, 720, 1000)  # spans the midday closure


def test_closing_past_midnight_counts_to_the_end_of_the_day() -> None:
    hours = parse_hours("18:00-02:00")

    assert hours is not None and hours.on(FRI) == ((1080, 1440),)


def test_holidays_are_ignored() -> None:
    hours = parse_hours("Mo-Fr 09:00-17:00; PH off")

    assert hours is not None and hours.on(MON) == ((540, 1020),)


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "   ",
        "sunrise-sunset",
        "Jan-Mar 09:00-17:00",
        "Mo-Fr",  # days with no times
        "10:00+",  # open end
        'Mo-Fr 09:00-17:00 "by appointment"',
        "Mo-Fr 25:00-26:00",
        "PH off",  # names no weekday
        "by appointment",
    ],
)
def test_anything_else_is_not_read(text: str | None) -> None:
    assert parse_hours(text) is None
