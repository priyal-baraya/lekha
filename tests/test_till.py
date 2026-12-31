"""Tests for services/till.py: finding a book at the till, the basket's
rules, and the line that says when the sale will be recorded.

The basket is plain Python, so these tests run without Streamlit or a
browser. Each test builds its own small shop.
"""

import threading
import time
from datetime import datetime

import pytest

from services import ValidationError
from services.books import BookInput, add_book
from services.sales import SaleLine, cancel_sale, latest_sales, record_sale
from services.till import Basket, recorded_as, till_search

NOW = datetime(2026, 11, 12, 16, 45)        # Thursday afternoon


@pytest.fixture
def shop(empty_db):
    def book(title, author, price, stock, isbn=None):
        book_id = add_book(empty_db, BookInput(title=title, author=author, genre="Fiction", selling_price=price,
                                               stock_quantity=stock, isbn=isbn))
        return next(b for b in till_search(empty_db, title).books if b["book_id"] == book_id)

    books = {
        "malgudi": book("Malgudi Days", "R. K. Narayan", "300", 5, isbn="9780143039655"),
        "guide": book("The Guide", "R. K. Narayan", "299", 2),
        "train": book("Train to Pakistan", "Khushwant Singh", "350", 8),
        "gitanjali": book("Gitanjali", "Rabindranath Tagore", "300", 0),
    }
    return empty_db, books


# ---------- Finding a book ----------

def test_one_title_match(shop):
    conn, _ = shop
    found = till_search(conn, "train")
    assert [b["title"] for b in found.books] == ["Train to Pakistan"] and found.total == 1


def test_author_matches_every_book_by_them(shop):
    conn, _ = shop
    assert {b["title"] for b in till_search(conn, "narayan").books} == {"Malgudi Days", "The Guide"}


def test_a_scanned_isbn_finds_exactly_that_book(shop):
    conn, _ = shop
    found = till_search(conn, "978-0-14-303965-5")              # typed with dashes
    assert [b["title"] for b in found.books] == ["Malgudi Days"] and found.by_isbn


def test_an_unknown_isbn_finds_nothing(shop):
    conn, _ = shop
    found = till_search(conn, "9780000000002")
    assert found.books == [] and found.total == 0


def test_an_empty_search_finds_nothing_rather_than_everything(shop):
    conn, _ = shop
    assert till_search(conn, "   ").books == []


def test_search_shows_a_few_and_counts_the_rest(shop):
    conn, _ = shop
    found = till_search(conn, "a", limit=2)
    assert len(found.books) == 2 and found.total == 4


# ---------- The basket ----------

def test_adding_a_book_twice_makes_two_copies(shop):
    _, books = shop
    basket = Basket()
    assert basket.add(books["malgudi"]) is None
    assert basket.add(books["malgudi"]) is None
    assert basket.copies == 2 and basket.total_paise == 60_000


def test_an_out_of_stock_book_cant_be_added(shop):
    _, books = shop
    basket = Basket()
    assert basket.add(books["gitanjali"]) == "Gitanjali can't be sold until it's restocked."
    assert basket.copies == 0


def test_the_basket_never_holds_more_than_the_shelf(shop):
    _, books = shop
    basket = Basket()
    basket.add(books["guide"])
    basket.add(books["guide"])
    assert basket.add(books["guide"]) == "Only 2 copies of The Guide are in stock, and both are in this sale."
    assert basket.more(books["guide"]["book_id"]) is not None
    assert basket.copies == 2


def test_one_more_and_one_fewer(shop):
    _, books = shop
    basket = Basket()
    book_id = books["train"]["book_id"]
    basket.add(books["train"])
    basket.more(book_id)
    basket.more(book_id)
    basket.fewer(book_id)
    assert basket.lines[book_id].quantity == 2


def test_one_fewer_stops_at_one_copy(shop):
    _, books = shop
    basket = Basket()
    book_id = books["train"]["book_id"]
    basket.add(books["train"])
    basket.fewer(book_id)
    assert basket.lines[book_id].quantity == 1               # Remove takes it out, not "one fewer"


def test_remove_and_clear(shop):
    _, books = shop
    basket = Basket()
    basket.add(books["train"])
    basket.add(books["malgudi"])
    basket.remove(books["train"]["book_id"])
    assert list(basket.lines) == [books["malgudi"]["book_id"]]
    basket.clear()
    assert basket.copies == 0 and not basket


def test_the_basket_becomes_sale_lines_at_the_price_shown(shop):
    _, books = shop
    basket = Basket()
    basket.add(books["malgudi"])
    basket.add(books["train"])
    basket.more(books["malgudi"]["book_id"])
    assert basket.sale_lines() == [
        SaleLine(books["malgudi"]["book_id"], 2, 30_000),
        SaleLine(books["train"]["book_id"], 1, 35_000),
    ]


# ---------- When the sale is recorded ----------

def test_recorded_as_now_says_nothing():
    assert recorded_as(None, NOW) == ""            # a sale for now needs no line


def test_recorded_as_an_earlier_time():
    assert recorded_as(datetime(2026, 11, 10, 9, 5), NOW) == "Recorded as Tuesday 10 Nov, 09:05."


# ---------- Recent sales ----------

def test_recent_sales_list_every_sale_with_copies(shop):
    conn, books = shop
    first = record_sale(conn, [SaleLine(books["malgudi"]["book_id"], 2, 30_000)],
                        sale_datetime=datetime(2026, 10, 1, 10, 0), now=NOW)
    second = record_sale(conn, [SaleLine(books["train"]["book_id"], 1, 35_000)], now=NOW)
    cancel_sale(conn, second, "Rang up twice", now=NOW)
    rows = latest_sales(conn, limit=10)                       # no start date: all of them
    assert [(row["sale_id"], row["copies"], row["status"]) for row in rows] == [
        (second, 1, "cancelled"), (first, 2, "completed"),
    ]


# ---------- Found in the January 2027 review ----------

def test_a_scanned_barcode_finds_a_book_saved_with_its_10_digit_isbn(shop):
    """Scanners send the 13-digit form; older books are often typed in with 10."""
    conn, _ = shop
    old = add_book(conn, BookInput(title="Old edition", author="Someone", genre="Fiction", isbn="0-306-40615-2",
                                   selling_price="100", stock_quantity=1))
    found = till_search(conn, "9780306406157")
    assert [book["book_id"] for book in found.books] == [old] and found.by_isbn
    assert [book["book_id"] for book in till_search(conn, "0306406152").books] == [old]


def test_adding_again_uses_the_stock_on_the_shelf_now(shop):
    """A delivery recorded while the sale is open can be sold in it."""
    _, books = shop
    basket = Basket()
    basket.add(books["guide"])
    basket.add(books["guide"])
    assert basket.add({**books["guide"], "stock_quantity": 5}) is None
    assert basket.copies == 3


def test_selling_empties_the_basket_and_remembers_the_sale(shop):
    _, books = shop
    basket = Basket()
    basket.add(books["malgudi"])
    basket.when = datetime(2026, 11, 1, 10, 0)
    asked = []
    basket.sell(lambda lines, when: asked.append((lines, when)) or 7)
    assert asked == [([SaleLine(books["malgudi"]["book_id"], 1, 30_000)], datetime(2026, 11, 1, 10, 0))]
    assert not basket and basket.when is None
    assert basket.last_sale == {"sale_id": 7, "copies": 1, "total_paise": 30_000, "undone": False}


def test_two_clicks_at_the_same_moment_sell_once(shop):
    """Streamlit runs both at the same time: the second starts while the first is still saving."""
    _, books = shop
    basket = Basket()
    basket.add(books["malgudi"])
    saved, saving, clicks = [], threading.Event(), []

    def slow_save(lines, when):
        saving.set()
        time.sleep(0.2)
        saved.append(lines)
        return len(saved)

    for _ in range(2):
        clicks.append(threading.Thread(target=basket.sell, args=(slow_save,)))
        clicks[-1].start()
        saving.wait(2)
    for click in clicks:
        click.join(5)
    assert len(saved) == 1 and basket.last_sale["copies"] == 1


def test_a_refused_sale_leaves_the_basket_as_it_was(shop):
    _, books = shop
    basket = Basket()
    basket.add(books["malgudi"])

    def refuse(lines, when):
        raise ValidationError(["The price changed."])

    with pytest.raises(ValidationError):
        basket.sell(refuse)
    assert basket.copies == 1 and basket.last_sale is None
