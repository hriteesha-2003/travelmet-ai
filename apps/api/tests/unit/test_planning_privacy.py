"""Notes scrubbing before any LLM sees them (T-123, PLAN-16, §16.6, E15)."""

import pytest

from app.modules.trips.options import MAX_NOTES
from app.planning.privacy import scrub_notes


@pytest.mark.parametrize(
    ("notes", "scrubbed"),
    [
        (
            "Call me on +91 98765 43210 or mail priya.k@example.co.in",
            "Call me on [phone removed] or mail [email removed]",
        ),
        ("SG +65 6123 4567, UK (020) 7946 0958", "SG [phone removed], UK [phone removed]"),
        ("+1-202-555-0143, 9876543210", "[phone removed], [phone removed]"),
        ("mobile 98765.43210!", "mobile [phone removed]!"),
        ("first.last+trip@mail.example.org", "[email removed]"),
        ("2027-01-14 9876543210", "2027-01-14 [phone removed]"),  # a date never shields one
    ],
)
def test_emails_and_phone_numbers_are_removed(notes: str, scrubbed: str) -> None:
    assert scrub_notes(notes) == scrubbed


@pytest.mark.parametrize(
    "notes",
    [
        "Arriving 14-01-2027 10:30, leaving 2027-01-16 at 18:00",
        "14/01/27 and 15.01.2027",
        "Two kids aged 5 and 7; room 12; 3 days",
        "Budget ₹1,500 a night, about 20 km a day",
        "Open 09:30-17:00 is fine",
        "Order no. 1234567",  # 7 digits: too short for a phone number
    ],
)
def test_dates_times_and_small_numbers_are_kept(notes: str) -> None:
    assert scrub_notes(notes) == notes


def test_a_price_range_shaped_like_a_number_is_removed_too() -> None:
    """The documented trade-off: losing a few words beats sending a phone number."""
    assert scrub_notes("budget 1500-2000 a night") == "budget [phone removed] a night"


def test_control_characters_spaces_and_length() -> None:
    assert scrub_notes("one\ntwo\x00\tthree    four\u2028five") == "one two three four five"
    assert scrub_notes("x" * (MAX_NOTES + 100)) == "x" * MAX_NOTES
    assert scrub_notes(None) is None
    assert scrub_notes("   \n ") is None
