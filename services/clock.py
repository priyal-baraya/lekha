"""The current time, in one place: always Indian time.

A shop's sales are stamped with the time on the shop's wall, wherever
Lekha itself runs. The hosted Lekha runs on a computer set to UTC, 5½
hours behind India: asking that computer for the time saved evening
sales in the afternoon and started "today" at 5:30 in the morning.

Everything in Lekha asks clock.now() rather than datetime.now(), so
tests can also fix the time ("a Thursday at 16:45") and check figures
like "today so far" exactly.
"""

from datetime import datetime, timedelta, timezone

# India has one time zone and no summer time, so the offset never changes.
INDIA = timezone(timedelta(hours=5, minutes=30), "IST")


def now() -> datetime:
    """The time in India, to the second, without a zone attached (as the
    databases store it: sql/schema.sql)."""
    return datetime.now(INDIA).replace(tzinfo=None, microsecond=0)
