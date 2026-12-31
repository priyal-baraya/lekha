"""The time is India's, wherever Lekha runs (services/clock.py)."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from services import accounts, clock
from services.inventory import correct_stock
from services.sales import SaleLine, cancel_sale, record_sale

PROJECT = Path(__file__).parent.parent


def test_now_is_indian_time_even_when_the_computer_is_on_utc():
    """The hosted Lekha's computer runs on UTC, 5½ hours behind the shop."""
    india = datetime.now(UTC).replace(tzinfo=None) + timedelta(hours=5, minutes=30)
    assert abs(clock.now() - india) < timedelta(seconds=5)
    assert clock.now().tzinfo is None and clock.now().microsecond == 0       # as the database stores it


def test_nothing_else_reads_the_computers_clock():
    files = [PROJECT / "app.py", *(PROJECT / "services").glob("*.py"), *(PROJECT / "views").glob("*.py"),
             *(PROJECT / "ui").glob("*.py")]
    readers = {path.name for path in files
               if re.search(r"datetime\.now\(|date\.today\(|utcnow", path.read_text(encoding="utf-8"))}
    assert readers == {"clock.py"}


@pytest.fixture
def quarter_past_nine(monkeypatch):
    moment = datetime(2026, 11, 12, 21, 15)
    monkeypatch.setattr(clock, "now", lambda: moment)
    return moment


def test_sales_corrections_and_accounts_are_stamped_with_that_time(sample_db, tmp_path, quarter_past_nine):
    # A sale from an hour ago isn't "in the future", as it was on the hosted Lekha.
    earlier = quarter_past_nine - timedelta(hours=1)
    book, stock, price = sample_db.execute(
        "SELECT book_id, stock_quantity, selling_price_paise FROM books WHERE stock_quantity > 2 LIMIT 1").fetchone()
    record_sale(sample_db, [SaleLine(book, 1, price)], sale_datetime=earlier)
    sale = record_sale(sample_db, [SaleLine(book, 1, price)])
    cancel_sale(sample_db, sale, "Test")
    correct_stock(sample_db, book, stock - 1, 0, "shelf_count")
    stamp = "2026-11-12 21:15:00"
    assert sample_db.execute("SELECT sale_datetime FROM sales WHERE sale_id = ?", (sale,)).fetchone()[0] == stamp
    assert sample_db.execute("SELECT cancelled_at FROM sale_cancellations WHERE sale_id = ?", (sale,)).fetchone()[0] == stamp
    assert sample_db.execute("SELECT MAX(adjusted_at) FROM stock_adjustments").fetchone()[0] == stamp
    from database import connect_accounts
    with connect_accounts(tmp_path / "accounts.db") as acc:
        user = accounts.create_user(acc, "asha", "Asha", "a long enough one")
        assert acc.execute("SELECT created_at FROM users WHERE user_id = ?", (user,)).fetchone()[0] == stamp
