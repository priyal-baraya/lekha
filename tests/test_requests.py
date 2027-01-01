"""How many times each page asks Turso, on the hosted Lekha.

Every request crosses the internet, so pages were slow when they repeated
work: one query per book cover, the same totals fetched three times. These
are the most each page may make; a page that needs more should say why.
"""

import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import database
import turso
from services import accounts, clock
from services.books import BookInput, add_book
from services.sales import SaleLine, record_sale
from tests.fake_turso import FakeTurso
from ui import session

PROJECT = Path(__file__).parent.parent


@pytest.fixture
def requests(tmp_path, monkeypatch):
    """A shop on a stand-in Turso with two months of sales, and a list that
    grows by one for every request made to it."""
    made = []

    class Counting(FakeTurso):
        def pipeline(self, body):
            made.append(body)
            return super().pipeline(body)

    monkeypatch.setenv("LEKHA_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(database, "_turso_connection", lambda target: turso.Connection(Counting(str(target))))
    # As when hosted: each database's tables are checked once per run of Lekha.
    monkeypatch.setattr(database, "_set_up", set())
    monkeypatch.setattr(database, "_already_set_up", lambda path: str(path) in database._set_up)
    monkeypatch.setattr(database, "_remember_set_up", lambda path: database._set_up.add(str(path)))
    with database.connect_accounts() as acc:
        owner = accounts.create_user(acc, "asha", "Asha", "a long enough one")
        shop = accounts.create_shop(acc, owner, "Kitab Ghar")
        stamp = accounts.credential_stamp(acc, owner)
    with database.connect(database.ensure_shop_database(shop)) as conn:
        books = [add_book(conn, BookInput(title=f"Book {n}", author="Someone", genre="Fiction" if n % 2 else "Poetry",
                                          selling_price="100", stock_quantity=100, reorder_level=2)) for n in range(7)]
        for days in (0, 1, 2, 9, 20, 40):
            record_sale(conn, [SaleLine(book, 1, 10_000) for book in books],
                        sale_datetime=clock.now() - timedelta(days=days), recorded_by=owner)
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=60)
    app.session_state[session.USER], app.session_state[session.STAMP] = owner, stamp
    app.session_state[session.METHOD] = "password"
    app.run()
    return app, made


@pytest.mark.parametrize("page, most", [
    ("overview", 12), ("books", 5), ("sales", 3), ("inventory", 5), ("insights", 12), ("team", 5), ("settings", 4),
])
def test_a_page_asks_turso_no_more_than_it_needs(requests, page, most):
    app, made = requests
    made.clear()
    app.switch_page(f"views/{page}.py").run()
    assert not app.exception and not app.error
    assert 0 < len(made) <= most


def test_foreign_keys_are_enforced_without_asking_for_it_each_time(requests):
    """Turso always enforces them, so database.py doesn't spend a request on it."""
    with database.connect(database.shop_path(1)) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO sale_items (sale_id, book_id, quantity, unit_price_paise) VALUES (1, 999, 1, 1)")
