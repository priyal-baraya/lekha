"""Tests that run the pages themselves, without a browser.

Streamlit's AppTest loads a page script, runs it like a real visit, and
lets the test read what was drawn and click widgets.

Two kinds of test:
  * single pages (views/*.py) run on one temporary shop database through
    LEKHA_DB_PATH, with the visitor's role set directly;
  * the whole app (app.py), with sign-in, shops and roles, runs on a
    temporary data folder through LEKHA_DATA_DIR.
The real data/ folder is never touched.
"""

import html
import json
import re
import sqlite3
import time
import urllib.parse
from datetime import date, datetime
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from database import connect, connect_accounts, ensure_shop_database, get_connection, reset_empty, reset_with_sample_data
from services import accounts, analytics, clock, googlebooks, limits, openlibrary
from services.comparisons import compare_count, compare_money
from services.books import BookInput, add_book
from services.sales import SaleLine, record_sale
from ui import session

PROJECT = Path(__file__).parent.parent
TIMEOUT = 30  # seconds per run; the first run imports pandas and Altair
PASSWORD = "correct horse battery"


# ---------------------------------------------------------------- fixtures

@pytest.fixture
def sample_file(tmp_path, monkeypatch):
    """A fresh copy of the fictional test dataset, and Lekha pointed at it."""
    path = tmp_path / "lekha.db"
    reset_with_sample_data(path)
    monkeypatch.setenv("LEKHA_DB_PATH", str(path))
    return path


@pytest.fixture
def empty_shop(tmp_path, monkeypatch):
    """A new, empty shop, and Lekha pointed at it."""
    path = tmp_path / "shop.db"
    reset_empty(path)
    monkeypatch.setenv("LEKHA_DB_PATH", str(path))
    return path


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """An empty data folder for whole-app tests (accounts and shop files)."""
    monkeypatch.setenv("LEKHA_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("LEKHA_DB_PATH", raising=False)
    return tmp_path


@pytest.fixture
def open_library(monkeypatch):
    """Answer Open Library requests with the real responses saved in
    tests/fixtures, and start with an empty cache of lookups."""
    fixtures = Path(__file__).parent / "fixtures"

    def fake_fetch(url):
        url = urllib.parse.unquote(url)
        if "ISBN:9780006550686" in url:
            name = "openlibrary_isbn_9780006550686.json"
        elif "search.json" in url:
            name = "openlibrary_search_god_of_small_things.json"
        else:
            return {}
        return json.loads((fixtures / name).read_text(encoding="utf-8"))

    monkeypatch.setattr(openlibrary, "fetch_json", fake_fetch)
    st.cache_data.clear()
    yield
    st.cache_data.clear()


# ----------------------------------------------------------------- helpers

def run_page(name: str, role: str = "owner", user_id: int | None = None) -> AppTest:
    """Run one page as someone with this role in the shop."""
    app = AppTest.from_file(str(PROJECT / "views" / f"{name}.py"), default_timeout=TIMEOUT)
    app.session_state[session.ROLE] = role
    if user_id is not None:
        app.session_state[session.USER] = user_id
    app.run()
    return app


def run_app(user_id: int | None = None) -> AppTest:
    """Run the whole app, optionally as an already signed-in person."""
    app = AppTest.from_file(str(PROJECT / "app.py"), default_timeout=TIMEOUT)
    if user_id is not None:
        app.session_state[session.USER] = user_id
        app.session_state[session.METHOD] = "password"
        with connect_accounts() as acc:    # what sign_in() remembers about the password
            app.session_state[session.STAMP] = accounts.credential_stamp(acc, user_id)
    app.run()
    return app


def shown(markdown: str) -> str:
    """Markdown as a person reads it: without the backslashes that ui.plain()
    adds so names and titles show exactly as typed."""
    return re.sub(r"\\(.)", r"\1", markdown).replace("⁠", "")


def all_text(app: AppTest) -> str:
    """Everything the page wrote with markdown, html, info, success or error boxes."""
    parts = [element.value for element in app.markdown]
    # HTML pieces escape characters like ' and &; read them as a person would.
    parts += [html.unescape(str(element.proto.body)) for element in app.get("html")]
    parts += [box.value for box in [*app.info, *app.error, *app.success]]
    return shown("\n".join(parts))


def field(app: AppTest, label: str):
    return next(widget for widget in app.text_input if widget.label == label)


def stock(path: Path, book_id: int) -> int:
    conn = get_connection(path)
    try:
        return conn.execute("SELECT stock_quantity FROM books WHERE book_id = ?", (book_id,)).fetchone()[0]
    finally:
        conn.close()


def person_with_shop(username: str, shop_name: str) -> tuple[int, int]:
    with connect_accounts() as acc:
        user_id = accounts.create_user(acc, username, username.title(), PASSWORD)
        shop_id = accounts.create_shop(acc, user_id, shop_name)
    ensure_shop_database(shop_id)
    return user_id, shop_id


# ---------- Every page opens (as an owner) ----------

@pytest.mark.parametrize(
    "page, expected",
    [
        ("books", "12 books."),
        ("sales", "The basket is empty."),
        ("inventory", "emptiest first."),
        ("insights", "What the numbers suggest"),
    ],
)
def test_page_opens_without_errors(sample_file, fixed_now, page, expected):
    app = run_page(page)
    assert not app.exception, app.exception
    assert not app.error
    text = all_text(app)
    assert expected.replace("<strong>", "**").replace("</strong>", "**") in text or expected in text
    assert "fictional" not in text.lower()          # the app never labels itself as fake data
    assert ">Reorder at<" not in html_bodies(app)    # one level for the shop, so no column for it


# ---------- The example from the brief, through the real page ----------

# ---------- The till (Sales) ----------

def till_shop(username: str = "asha") -> tuple[int, Path, dict]:
    """An owner whose shop has four books: Malgudi Days has an ISBN,
    two books are by R. K. Narayan, and Gitanjali is out of stock."""
    owner, shop = person_with_shop(username, "Kitab Ghar")
    shop_file = ensure_shop_database(shop)
    with connect(shop_file) as conn:
        ids = {
            "malgudi": add_book(conn, BookInput(title="Malgudi Days", author="R. K. Narayan", genre="Fiction",
                                                selling_price="300", stock_quantity=5, isbn="9780143039655")),
            "guide": add_book(conn, BookInput(title="The Guide", author="R. K. Narayan", genre="Fiction",
                                              selling_price="299", stock_quantity=2)),
            "train": add_book(conn, BookInput(title="Train to Pakistan", author="Khushwant Singh", genre="Fiction",
                                              selling_price="350", stock_quantity=8)),
            "gitanjali": add_book(conn, BookInput(title="Gitanjali", author="Rabindranath Tagore", genre="Poetry",
                                                  selling_price="300", stock_quantity=0)),
        }
    return owner, shop_file, ids


def open_till(user_id: int) -> AppTest:
    app = run_app(user_id)
    app.switch_page("views/sales.py").run()
    assert not app.exception
    return app


def find(app: AppTest, text: str) -> None:
    """Type in Find a book and press Enter (what a barcode scanner does too)."""
    app.text_input(key="till_query").set_value(text)
    app.button(key="FormSubmitter:till_search-Find").click().run()
    assert not app.exception


def record_label(app: AppTest) -> str:
    return app.button(key="till_record").label


def test_a_sale_at_the_till_from_search_to_undo(data_dir):
    owner, shop_file, ids = till_shop()
    app = open_till(owner)
    assert "The basket is empty." in html_bodies(app)
    assert "A barcode scanner types the ISBN" not in html_bodies(app)          # no line under the title

    find(app, "train")                                   # one match: straight into the sale
    find(app, "978-0-14-303965-5")                       # a scanned ISBN
    app.button(key=f"till_more_{ids['malgudi']}").click().run()
    assert record_label(app) == "Record sale · ₹950.00"   # 1 × ₹350 + 2 × ₹300
    bodies = html_bodies(app)
    assert "Recorded as now" not in bodies                # no line when the sale is for now
    assert "<span>Total</span>" in bodies and "<span>3 copies</span>" not in bodies

    app.button(key="till_record").click().run()
    assert not app.exception
    bodies = html_bodies(app)
    assert "Sale #1 recorded." in bodies and "3 copies, ₹950.00" in bodies
    assert "Ready for the next customer" not in bodies
    assert "The basket is empty." in bodies
    assert stock(shop_file, ids["malgudi"]) == 3

    app.button(key="till_undo").click().run()            # a mistake: undo it
    assert "Sale #1 undone. Its copies are back in stock." in html_bodies(app)
    assert stock(shop_file, ids["malgudi"]) == 5
    with connect(shop_file) as conn:
        assert conn.execute("SELECT status FROM sales WHERE sale_id = 1").fetchone()[0] == "cancelled"


def test_several_matches_are_listed_to_choose_from(data_dir):
    owner, _, ids = till_shop()
    app = open_till(owner)
    find(app, "narayan")
    assert "2 matches for “narayan”." in html_bodies(app)
    app.button(key=f"till_add_{ids['guide']}").click().run()
    assert record_label(app) == "Record sale · ₹299.00"


def test_no_match_says_what_to_try(data_dir):
    owner, _, _ = till_shop()
    app = open_till(owner)
    find(app, "kafka on the shore")
    bodies = html_bodies(app)
    assert "No book matches “kafka on the shore”." in bodies and "Check the spelling" not in bodies


def test_an_out_of_stock_book_is_refused_with_the_reason(data_dir):
    owner, _, _ = till_shop()
    app = open_till(owner)
    find(app, "gitanjali")
    assert "Gitanjali can't be sold until it's restocked." in html_bodies(app)
    assert not any(button.key == "till_record" for button in app.button)     # nothing to record


def test_the_basket_stops_at_the_copies_on_the_shelf(data_dir):
    owner, _, ids = till_shop()
    app = open_till(owner)
    find(app, "the guide")
    app.button(key=f"till_more_{ids['guide']}").click().run()
    app.button(key=f"till_more_{ids['guide']}").click().run()   # a third copy that isn't there
    assert "Only 2 copies of The Guide are in stock, and both are in this sale." in html_bodies(app)
    assert record_label(app) == "Record sale · ₹598.00"


def test_staff_sales_are_recorded_under_their_name(data_dir):
    owner, shop_file, ids = till_shop()
    with connect_accounts() as acc:
        staff = accounts.create_user(acc, "vikram", "Vikram", PASSWORD)
        accounts.redeem_invitation(acc, staff, accounts.create_invitation(acc, owner, 1))
    app = open_till(staff)
    find(app, "train")
    app.button(key="till_record").click().run()
    with connect(shop_file) as conn:
        assert conn.execute("SELECT recorded_by FROM sales WHERE sale_id = 1").fetchone()[0] == staff


def test_recent_sales_list_the_books_and_cancel_with_a_reason(data_dir):
    owner, shop_file, ids = till_shop()
    with connect(shop_file) as conn:
        record_sale(conn, [SaleLine(ids["malgudi"], 2, 30_000)], recorded_by=owner)
    app = open_till(owner)
    app.session_state["sales_view"] = "Recent sales"
    app.run()
    bodies = html_bodies(app)
    assert "Malgudi Days ×2" in bodies and "Showing the last" not in bodies
    assert "The copies go back into stock" not in bodies
    app.text_input(key="cancel_reason_0").set_value("Customer changed their mind")
    app.button(key="FormSubmitter:cancel_sale-Cancel sale").click().run()
    assert "Choose the sale to cancel." in shown(app.error[0].value)            # none is chosen for you
    assert stock(shop_file, ids["malgudi"]) == 3
    app.selectbox(key="cancel_sale_id_0").select(1)
    app.button(key="FormSubmitter:cancel_sale-Cancel sale").click().run()
    assert not app.exception
    assert "Sale #1 cancelled. Copies returned to stock: Malgudi Days ×2." in all_text(app) + html_bodies(app)
    assert stock(shop_file, ids["malgudi"]) == 5


# ---------- Other pages' main actions ----------

def test_search_filters_the_catalogue(sample_file):
    app = run_page("books")
    app.text_input(key="books_search").set_value("menon").run()
    assert "Showing 2 of 12 books." in all_text(app)


def test_the_catalogue_can_be_searched_by_isbn(sample_file):
    app = run_page("books")
    app.text_input(key="books_search").set_value("000-000-000-0003").run()
    text = all_text(app)
    assert "Showing 1 of 12 books." in text and "The Lighthouse at Kovalam" in text


def test_the_header_button_opens_add_a_book(sample_file):
    app = run_page("books")
    app.button(key="books_add_header").click().run()
    assert app.session_state["books_tab"] == "Add a book"
    assert app.segmented_control(key="add_method").value == "isbn"


def test_stock_correction_through_the_inventory_page(sample_file):
    app = run_page("inventory", user_id=3)
    app.selectbox(key="correct_choice").set_value(1).run()
    app.number_input(key="correct_counted_1_0").set_value(5).run()
    assert "Lekha has 8 in stock, so it will record a change of −3." in all_text(app)   # before saving
    app.button(key="correct_save_1_0").click().run()
    assert not app.exception
    assert stock(sample_file, 1) == 5
    assert any("changed from 8 to 5" in shown(box.value) for box in app.success)
    assert "Shelf count" in all_text(app)                              # in Recent corrections
    assert "The latest 20 changes" not in all_text(app)
    assert "Lekha has 5 in stock too" in all_text(app)                 # the new count, not the old one


def test_a_correction_that_matches_the_count_records_nothing(sample_file):
    app = run_page("inventory", user_id=3)
    app.selectbox(key="correct_choice").set_value(1).run()
    assert "Lekha has 8 in stock too, so there's nothing to record." in all_text(app)
    assert app.button(key="correct_save_1_0").disabled


def test_inventory_with_nothing_to_reorder(empty_shop):
    with connect(empty_shop) as conn:
        add_book(conn, BookInput(title="Malgudi Days", author="R. K. Narayan", genre="Fiction",
                                 selling_price="300", stock_quantity=9, reorder_level=2))
    app = run_page("inventory")
    text = all_text(app)
    assert "Nothing to reorder." in text and "Every book is above its reorder level." not in text
    assert "No corrections yet." in text and "When a shelf count doesn't match" not in text
    for extra in ("What's running low", "At or below their reorder level.", "Count the copies on the shelf"):
        assert extra not in text


INSIGHTS_NOW = datetime(2026, 10, 26, 18, 0)      # Monday, the last day of the sample sales


@pytest.fixture
def insights_clock(monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: INSIGHTS_NOW)


def insights(period: str = "all_time", role: str = "owner") -> AppTest:
    app = run_page("insights", role=role)
    app.selectbox(key="insights_period").set_value(period).run()
    assert not app.exception, app.exception
    return app


def test_insights_all_time_figures_match_hand_calculations(sample_file, insights_clock):
    text = all_text(insights())
    for figure in ("₹11,144", "₹796", "₹3,992", "₹11,144 in revenue, and Fiction brought in 36% of it."):
        assert figure in text, figure
    assert "1 Oct to 26 Oct 2026" in text and "compared with" not in text     # nothing before the first sale
    assert "Revenue by week" in text
    assert "Patterns in your sales, not proof of why." in text
    assert "Only 14 sales in this period, so treat these as hints, not patterns." in text
    assert "Rent and wages aren't included." in text
    assert "Reading between the numbers" not in text                         # no label above the heading
    # Nothing that repeats what's already shown (the owner's review)
    for repeated in ("owners only", "Fiction brought in 36%.", "Dashed bar"):
        assert repeated not in text, repeated


def test_insights_chooses_how_to_group_the_chart(sample_file, insights_clock):
    app = insights("last_7")
    assert "Revenue by day" in all_text(app)
    assert "insights_grain" not in [box.key for box in app.selectbox]       # no "Group sales by" control


def test_insights_compares_with_the_period_before(sample_file, insights_clock):
    text = all_text(insights("last_7"))
    with connect(sample_file) as conn:
        current = analytics.summary(conn, analytics.Period(date(2026, 10, 20), date(2026, 10, 26)))
        before = analytics.summary(conn, analytics.Period(date(2026, 10, 13), date(2026, 10, 19)))
    assert "20 Oct to 26 Oct 2026 · compared with the 7 days before" in text
    assert compare_money(current["revenue_paise"], before["revenue_paise"]).text in text
    assert compare_count(current["transactions"], before["transactions"], by="difference").text in text


def test_insights_best_sellers_show_the_top_five(sample_file, insights_clock):
    app = insights()
    with connect(sample_file) as conn:
        sold = len(analytics.best_sellers(conn, analytics.Period(date(2026, 10, 1), date(2026, 10, 26))))
    bodies = html_bodies(app)
    assert "Most copies sold" in bodies and "The Monsoon Ledger" in bodies
    assert f"Showing 5 of {sold}." in bodies


def test_insights_genre_filter_keeps_every_genre_for_comparison(sample_file, insights_clock):
    app = insights()
    app.selectbox(key="insights_genre").set_value("Children").run()
    bodies = html_bodies(app)
    assert "lekha-genre--muted" in bodies and "Fiction" in bodies            # every genre, Children stands out
    assert "The Clockmaker&#x27;s Cat" in bodies or "The Clockmaker's Cat" in bodies
    assert "The Monsoon Ledger" not in bodies                                # not a Children's book


def test_insights_waits_for_two_weeks_of_history(empty_shop, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 11, 12, 18, 0))
    with connect(empty_shop) as conn:
        book = add_book(conn, BookInput(title="Gitanjali", author="Rabindranath Tagore", genre="Poetry",
                                        selling_price="300", stock_quantity=9, reorder_level=2))
        for day in (10, 11, 12):
            record_sale(conn, [SaleLine(book, 1, 30_000)], sale_datetime=datetime(2026, 11, day, 11, 0))
    text = all_text(run_page("insights"))
    assert "Trends appear after two weeks of sales." in text
    assert "10 Nov to 12 Nov 2026 · your first 3 days" in text and "3 of 14 days" in text
    assert "Two weeks of sales" in text                                      # the card's heading
    assert "Lekha waits for enough sales" not in text and "Which genres earn the most" not in text
    assert "Revenue so far" in text and "₹900" in text
    assert ">Revenue by week<" not in text and "Most copies sold" not in text     # no chart yet


def test_insights_with_no_sales_in_the_period(sample_file, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 12, 20, 12, 0))
    text = all_text(insights("last_7"))
    assert "No completed sales in this period. Try a longer one." in text
    assert "Revenue by" not in text and "What the numbers suggest" not in text


# ---------- Team and Settings ----------

def team_shop() -> tuple[int, int, int]:
    """Asha owns Kitab Ghar; Vikram joined it as staff with an invite code."""
    asha, shop = person_with_shop("asha", "Kitab Ghar")
    with connect_accounts() as acc:
        vikram = accounts.create_user(acc, "vikram", "Vikram", PASSWORD)
        code = accounts.create_invitation(acc, asha, shop, "staff")
        accounts.redeem_invitation(acc, vikram, code)
    return asha, vikram, shop


def open_page(user_id: int, page: str) -> AppTest:
    app = run_app(user_id)
    app.switch_page(f"views/{page}.py").run()
    assert not app.exception, app.exception
    return app


def role(user_id: int, shop: int) -> str | None:
    with connect_accounts() as acc:
        return accounts.role_in(acc, user_id, shop)


def test_team_lists_people_with_their_role_in_words(data_dir):
    asha, _, _ = team_shop()
    app = open_page(asha, "team")
    bodies = html_bodies(app)
    assert "Asha (you)" in bodies and "Vikram" in bodies
    assert ">Owner<" in bodies and ">Staff<" in bodies and bodies.count(">Password<") == 2
    text = all_text(app)
    assert "Who can use this shop" not in text and "The shop's people" not in text   # no extra lines


def test_team_changes_a_role_and_asks_before_removing(data_dir):
    asha, vikram, shop = team_shop()
    app = open_page(asha, "team")
    assert app.button(key="team_apply").disabled                     # nothing chosen yet
    app.segmented_control(key="team_change").set_value("Make owner").run()
    app.button(key="team_apply").click().run()
    assert role(vikram, shop) == "owner" and "Made Vikram an owner." in all_text(app)

    app.segmented_control(key="team_change").set_value("Remove from shop").run()
    app.button(key="team_apply").click().run()
    assert role(vikram, shop) == "owner"                             # not yet: it asks first
    assert "Remove Vikram from Kitab Ghar?" in all_text(app)
    app.button(key="team_remove_yes").click().run()
    assert role(vikram, shop) is None and "Removed Vikram." in all_text(app)


def test_team_invite_code_is_shown_once_and_can_be_cancelled(data_dir):
    asha, _, shop = team_shop()
    app = open_page(asha, "team")
    app.segmented_control(key="team_invite_role").set_value("Owner").run()
    app.button(key="team_invite").click().run()
    bodies = html_bodies(app)
    code = re.search(r'class="lekha-code">([A-Z0-9-]+)<', bodies).group(1)
    assert "Shown once. Works once, for 7 days." in bodies
    with connect_accounts() as acc:
        waiting = accounts.team(acc, asha, shop)["invitations"]
    assert [invite["role"] for invite in waiting] == ["owner"]

    app.run()                                                        # any later visit: the code is gone
    assert code not in html_bodies(app)
    app.button(key=f"revoke_{waiting[0]['invitation_id']}").click().run()
    with connect_accounts() as acc:
        assert accounts.team(acc, asha, shop)["invitations"] == []


def test_settings_owner_saves_the_shop_and_their_name(data_dir):
    asha, _, shop = team_shop()
    with connect(ensure_shop_database(shop)) as conn:
        book = add_book(conn, BookInput(title="Gitanjali", author="Rabindranath Tagore", genre="Poetry",
                                        selling_price="250", stock_quantity=4, reorder_level=2))
    app = open_page(asha, "settings")
    text = all_text(app)
    assert "Your shop and your own account." not in text and "Configuration" not in text
    assert "Used for every book" in text and app.number_input(key="settings_reorder").label == "Reorder level"
    for extra in ("Other tabs signed in with the old password", "Run another bookshop"):    # cut in review
        assert extra not in text, extra

    app.text_input(key="settings_shop_name").set_value("Kitab Ghar Books")
    app.number_input(key="settings_reorder").set_value(5)
    app.button(key="FormSubmitter:shop_settings-Save shop settings").click().run()
    app.text_input(key="settings_display_name").set_value("Asha R.")
    app.button(key="FormSubmitter:display_name-Save name").click().run()
    with connect_accounts() as acc:
        saved = accounts.get_shop(acc, shop)
        assert (saved["name"], saved["default_reorder_level"]) == ("Kitab Ghar Books", 5)
        assert accounts.get_user(acc, asha)["display_name"] == "Asha R."
    with connect(ensure_shop_database(shop)) as conn:          # every book follows the shop's number
        assert conn.execute("SELECT reorder_level FROM books WHERE book_id = ?", (book,)).fetchone()[0] == 5


def test_settings_password_change(data_dir):
    asha, _, _ = team_shop()
    app = open_page(asha, "settings")
    app.text_input(key="settings_current").set_value(PASSWORD)
    app.text_input(key="settings_new").set_value("a brand new passphrase")
    assert app.text_input(key="settings_repeat").label == "Confirm new password"
    app.text_input(key="settings_repeat").set_value("a brand new passphrase")
    app.button(key="FormSubmitter:change_password-Change password").click().run()
    assert "Password changed." in all_text(app)
    with connect_accounts() as acc:
        assert accounts.authenticate(acc, "asha", "a brand new passphrase") == asha


def test_settings_for_staff_has_no_shop_card(data_dir):
    _, vikram, _ = team_shop()
    text = all_text(open_page(vikram, "settings"))
    assert "Save shop settings" not in text and "Default reorder level" not in text
    for card in ("Your account", "Change password", "More shops"):
        assert card in text


# ---------- What staff can and can't see ----------

def test_staff_cannot_edit_books(sample_file):
    app = run_page("books", role="staff")
    assert [tab.label for tab in app.tabs] == ["Browse", "Add a book"]


def test_staff_cannot_correct_stock(sample_file):
    app = run_page("inventory", role="staff")
    text = all_text(app)
    assert "emptiest first." in text                           # can see alerts
    assert "Correct stock" not in text and "Recent corrections" not in text


def test_staff_do_not_see_profit(sample_file, insights_clock):
    text = all_text(insights(role="staff"))
    assert "₹11,144" in text                                   # revenue yes
    assert "Estimated gross profit" not in text and "₹3,992" not in text


def test_staff_cannot_open_the_team_page(sample_file):
    app = run_page("team", role="staff", user_id=1)
    assert any("Only the shop's owners can invite and manage the team" in shown(box.value) for box in app.error)


# ---------- Signing in, the whole app ----------

def test_signed_out_visitors_only_see_sign_in(data_dir):
    app = run_app()
    assert not app.exception and not app.error
    text = all_text(app)
    assert "Reading between the numbers." in text
    assert [tab.label for tab in app.tabs] == ["Sign in", "Create an account"]
    assert "The daily read" not in text                        # no shop data without signing in


def test_sign_in_page_follows_the_design(data_dir):
    app = run_app()
    text = all_text(app)
    bodies = str([e.proto.body for e in app.get("html")])
    assert '<span class="lekha-wordmark__latin">Lekha</span></h1>' in bodies and 'class="lekha-wordmark__logo"' in bodies
    assert "Independent bookstore insights" not in text            # no label above the heading
    assert "Signs out after" not in text            # said when it happens, not in advance (owner's review)
    assert "At least 10 characters." in text and "salted hash" not in text     # Create an account: the rule only
    assert "close or refresh this tab" not in text
    assert "Sign in with Google" not in [button.label for button in app.button]   # Google isn't set up
    assert "A Google sign-in is remembered" not in text


def test_google_sign_in_is_offered_below_the_password_form_when_set_up(data_dir, monkeypatch):
    monkeypatch.setattr(session, "google_configured", lambda: True)
    # The page on its own: the whole app would also ask Google who's signed in.
    app = AppTest.from_file(str(PROJECT / "views" / "signin.py"), default_timeout=TIMEOUT).run()
    assert not app.exception
    google = next(button for button in app.button if button.label == "Sign in with Google")
    assert google.proto.type == "secondary"                       # the password form's button leads
    assert "A Google sign-in is remembered" not in all_text(app)


def test_get_started_follows_the_design(data_dir):
    with connect_accounts() as acc:
        priya = accounts.create_user(acc, "priya", "Priya", PASSWORD)
    app = run_app(priya)
    assert not app.exception
    bodies = " ".join(str(e.proto.body) for e in app.get("html"))
    assert '<h1 class="lekha-pagehead__title">Get started</h1>' in bodies
    assert '<h2 class="lekha-cardhead__title">Start a shop</h2>' in bodies
    assert '<h2 class="lekha-cardhead__title">Join with a code</h2>' in bodies
    text = all_text(app)
    for old_label in ("Your shops", "New shop", "Existing shop"):  # labels above headings are gone
        assert old_label not in text



def test_a_second_shop_with_the_same_name_is_refused(data_dir):
    priya, _ = person_with_shop("priya", "Test Shop")
    app = AppTest.from_file(str(PROJECT / "views" / "get_started.py"), default_timeout=TIMEOUT)
    app.session_state[session.USER] = priya
    app.run()

    field(app, "Shop name").set_value("test shop")
    app.button(key="FormSubmitter:create_shop-Create shop").click().run()

    assert not app.exception
    assert any("You already have a shop called Test Shop." in shown(box.value) for box in app.error)
    with connect_accounts() as acc:
        assert [m.shop_name for m in accounts.memberships(acc, priya)] == ["Test Shop"]

def test_sign_up_create_a_shop_and_land_on_its_overview(data_dir):
    app = run_app()
    field(app, "Your name").set_value("Priya")
    field(app, "Choose a username").set_value("priya")
    field(app, "Choose a password").set_value(PASSWORD)
    field(app, "Confirm password").set_value(PASSWORD)
    app.button(key="FormSubmitter:sign_up-Create account").click().run()
    assert not app.exception
    assert "Start a shop" in all_text(app)                      # signed in, no shop yet

    field(app, "Shop name").set_value("Kitaab Corner")
    app.button(key="FormSubmitter:create_shop-Create shop").click().run()
    assert not app.exception
    text = all_text(app)
    assert app.session_state[session.SHOP_NAME] == "Kitaab Corner" and "Welcome to Lekha!" in text
    assert "Your shop is ready" in text                         # shown here, not on the next page

    with connect_accounts() as acc:
        stored = acc.execute("SELECT password_hash FROM users WHERE username = 'priya'").fetchone()[0]
        assert PASSWORD not in stored
        assert [(m.shop_name, m.role) for m in accounts.memberships(acc, 1)] == [("Kitaab Corner", "owner")]
    assert (data_dir / "shops" / "shop_1.db").exists()



def test_a_shop_whose_database_cant_be_set_up_is_not_created(data_dir, monkeypatch):
    """On the hosted Lekha each shop's Turso database is made in advance;
    with none ready, nothing is half-made."""
    import database

    def no_database(shop_id):
        raise sqlite3.OperationalError("no such database")

    person_with_shop("asha", "First Shop")      # takes shop 1
    app = run_app()
    field(app, "Your name").set_value("Priya")
    field(app, "Choose a username").set_value("priya")
    field(app, "Choose a password").set_value(PASSWORD)
    field(app, "Confirm password").set_value(PASSWORD)
    app.button(key="FormSubmitter:sign_up-Create account").click().run()
    monkeypatch.setattr(database, "ensure_shop_database", no_database)

    field(app, "Shop name").set_value("Kitaab Corner")
    app.button(key="FormSubmitter:create_shop-Create shop").click().run()

    assert not app.exception
    assert any("couldn't set up" in shown(box.value) for box in app.error)
    assert "Start a shop" in all_text(app)                     # still on Get started
    with connect_accounts() as acc:
        assert [row["name"] for row in acc.execute("SELECT name FROM shops")] == ["First Shop"]
        assert accounts.memberships(acc, 2) == []

def test_wrong_password_is_refused_on_the_page(data_dir):
    person_with_shop("priya", "Kitaab Corner")
    app = run_app()
    field(app, "Username").set_value("priya")
    field(app, "Password").set_value("not my password")
    app.button(key="FormSubmitter:sign_in-Sign in").click().run()
    assert any("The username or password is incorrect." in shown(box.value) for box in app.error)
    assert session.USER not in app.session_state


def test_people_only_see_their_own_shop(data_dir):
    asha, asha_shop = person_with_shop("asha", "Asha's Books")
    ben, _ = person_with_shop("ben", "Ben's Books")
    with connect(ensure_shop_database(asha_shop)) as conn:
        add_book(conn, BookInput(title="Only at Asha's", author="A", genre="Fiction", selling_price=100))

    app = run_app(asha)
    assert app.session_state[session.SHOP_NAME] == "Asha's Books" and "Welcome to Lekha!" not in all_text(app)
    app = run_app(ben)
    assert app.session_state[session.SHOP_NAME] == "Ben's Books" and "Welcome to Lekha!" in all_text(app)
    assert "Only at Asha's" not in all_text(app)


def test_removed_staff_lose_access_on_their_next_click(data_dir):
    owner, shop = person_with_shop("owner", "Kitaab Corner")
    with connect_accounts() as acc:
        staff = accounts.create_user(acc, "assistant", "Assistant", PASSWORD)
        accounts.redeem_invitation(acc, staff, accounts.create_invitation(acc, owner, shop))
    app = run_app(staff)
    assert app.session_state[session.SHOP_NAME] == "Kitaab Corner"         # in the shop

    with connect_accounts() as acc:
        accounts.remove_member(acc, owner, shop, staff)
    app.run()                                                   # their next click
    text = all_text(app)
    assert "Start a shop" in text and "Kitaab Corner" not in text


# ---------- Security ----------

def test_changing_the_password_signs_out_other_tabs(data_dir):
    priya, _ = person_with_shop("priya", "Kitaab Corner")
    other_tab = run_app(priya)
    assert other_tab.session_state[session.SHOP_NAME] == "Kitaab Corner"

    with connect_accounts() as acc:                             # changed in another tab
        accounts.change_password(acc, priya, PASSWORD, "a brand new passphrase")
    other_tab.run()
    text = all_text(other_tab)
    assert "Your password was changed, so you were signed out." in text
    assert "Kitaab Corner" not in text and session.USER not in other_tab.session_state


def test_idle_tabs_are_signed_out(data_dir):
    priya, _ = person_with_shop("priya", "Kitaab Corner")
    app = run_app(priya)
    app.session_state[session.LAST_SEEN] = time.monotonic() - (session.IDLE_MINUTES * 60 + 1)
    app.run()
    assert f"signed out after {session.IDLE_MINUTES} minutes without any activity" in all_text(app)
    assert session.USER not in app.session_state


def test_many_failed_sign_ins_from_one_device_are_refused(data_dir, monkeypatch):
    person_with_shop("priya", "Kitaab Corner")
    monkeypatch.setattr(limits, "SIGN_IN_FAILURES", limits.AttemptLimiter(limit=2, window_seconds=900))
    app = run_app()
    for guess in ("guess number one", "guess number two", PASSWORD):    # the last one is right
        field(app, "Username").set_value("priya")
        field(app, "Password").set_value(guess)
        app.button(key="FormSubmitter:sign_in-Sign in").click().run()
    assert any("Too many attempts from this device" in box.value for box in app.error)
    assert session.USER not in app.session_state


def test_names_are_shown_as_typed_not_as_formatting(data_dir):
    with connect_accounts() as acc:
        user = accounts.create_user(acc, "sneaky", "**Owner** ![x](https://example.com/p.png)", PASSWORD)
        accounts.create_shop(acc, user, "$5 Books")
    app = run_app(user)
    assert not app.exception
    # The account menu's label (Streamlit reads it as Markdown).
    label = session.account_label("**Owner** ![x](https://example.com/p.png)", "$5 Books")
    assert "![x](" not in label and r"\*\*Owner\*\*" in label and r"\$5 Books" in label
    assert shown(label).startswith("**Owner** ![x](https")      # reads exactly as typed (cut short at 24)


def test_long_names_are_cut_short_in_the_account_menu():
    label = session.account_label("Venkatalakshmi Subramanian", "Sri Venkateswara Book Depot & Stationers")
    name, shop = shown(label).split(" · ")
    assert name == "Venkatalakshmi Subraman…" and len(name) == session.ACCOUNT_LABEL_NAME_LIMIT
    assert shop.endswith("…") and len(shop) == session.ACCOUNT_LABEL_NAME_LIMIT


def test_switch_shop_lists_every_shop_and_opens_the_chosen_one(data_dir):
    asha, first = person_with_shop("asha", "Kitaab Corner")
    with connect_accounts() as acc:
        second = accounts.create_shop(acc, asha, "$5 Books")
    app = AppTest.from_file(str(PROJECT / "views" / "switch_shop.py"), default_timeout=TIMEOUT)
    app.session_state[session.USER] = asha
    app.session_state[session.SHOP] = first
    app.run()
    assert not app.exception
    buttons = {button.label: button for button in app.button}
    assert set(buttons) == {"Kitaab Corner · owner · open now", r"\$5 Books · owner"}    # names escaped
    assert buttons["Kitaab Corner · owner · open now"].disabled                   # the shop already open
    buttons[r"\$5 Books · owner"].click().run()
    assert app.session_state[session.SHOP] == second


# ---------- Errors ----------

def test_broken_database_shows_a_friendly_message(data_dir):
    (data_dir / "accounts.db").write_text("this is not a database", encoding="utf-8")
    app = run_app()                     # the sign-in page itself doesn't read the file...
    field(app, "Username").set_value("priya")
    field(app, "Password").set_value(PASSWORD)
    app.button(key="FormSubmitter:sign_in-Sign in").click().run()   # ...signing in does
    assert not app.exception                                    # no traceback shown
    assert any("couldn't read or write its database" in shown(box.value) for box in app.error)


# ---------- Overview ----------

OVERVIEW_NOW = datetime(2026, 11, 12, 16, 45)       # a Thursday afternoon


@pytest.fixture
def fixed_now(monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: OVERVIEW_NOW)


def html_bodies(app: AppTest) -> str:
    """The page's HTML blocks as text, leaving out the stylesheet."""
    bodies = (str(element.proto.body) for element in app.get("html"))
    return " ".join(html.unescape(body) for body in bodies if not body.lstrip().startswith("<style"))


def overview_as_owner() -> tuple[int, Path]:
    """An owner with a new shop, and the path to that shop's database.
    Overview links to other pages, so it runs inside the whole app."""
    owner, shop = person_with_shop("asha", "Kitab Ghar")
    return owner, ensure_shop_database(shop)


def test_overview_of_a_new_shop_shows_the_first_steps(data_dir, fixed_now):
    owner, _ = overview_as_owner()
    app = run_app(owner)
    assert not app.exception and not app.error
    bodies = html_bodies(app)
    assert "Welcome to Lekha!" in bodies and "Three steps to get started" in bodies
    assert "Thursday 12 November" not in bodies                         # just the welcome at the top
    assert "Add your first book" in bodies and "Look it up by ISBN" not in bodies   # headings, no explanations
    assert "After 2 weeks" not in bodies and "After your first book" not in bodies
    assert "None yet" in bodies and "Nothing to reorder" in bodies
    assert "Reorder these" not in bodies and "Latest sales" not in bodies


def test_overview_of_a_trading_shop(data_dir, fixed_now):
    owner, shop_file = overview_as_owner()
    with connect(shop_file) as conn:
        malgudi = add_book(conn, BookInput(title="Malgudi Days", author="R. K. Narayan", genre="Fiction",
                                           selling_price="250", stock_quantity=20))
        gitanjali = add_book(conn, BookInput(title="Gitanjali", author="Rabindranath Tagore", genre="Poetry",
                                             selling_price="300", stock_quantity=1, reorder_level=3))
        record_sale(conn, [SaleLine(malgudi, 1, 25_000)], sale_datetime=datetime(2026, 11, 5, 10, 0),
                    now=OVERVIEW_NOW)                                           # last Thursday morning
        record_sale(conn, [SaleLine(malgudi, 2, 25_000), SaleLine(gitanjali, 1, 30_000)],
                    sale_datetime=datetime(2026, 11, 12, 11, 20), now=OVERVIEW_NOW)
    app = run_app(owner)
    assert not app.exception and not app.error
    bodies = html_bodies(app)
    assert "Thursday 12 November" in bodies
    assert "₹800 in sales so far today, and 1 book needs reordering." in bodies
    assert "This week so far" in bodies and "Last 30 days" in bodies
    for extra in ("by this time last Thursday", "sales ·", "Monday to today", "Compared with"):
        assert extra not in bodies                                     # just the figures
    assert "Reorder these" in bodies and "Out of stock" in bodies and ">Reorder at<" not in bodies
    assert "Malgudi Days ×2, Gitanjali" in bodies                       # latest sales, in words
    assert "Gitanjali sold out, so it's on the reorder list." in bodies
    for extra in ("Today and yesterday.", "emptiest first", "Copies sold since Monday."):
        assert extra not in bodies
    assert "Three steps to get started" not in bodies


def test_overview_shows_book_titles_as_typed(data_dir, fixed_now):
    owner, shop_file = overview_as_owner()
    with connect(shop_file) as conn:
        add_book(conn, BookInput(title="<b>Bold</b> & Co", author="A", genre="Fiction",
                                 selling_price="100", stock_quantity=0))    # out of stock: in Reorder these
    app = run_app(owner)
    assert "<b>Bold</b> & Co" in html_bodies(app)                  # read back as text...
    assert "<b>Bold</b>" not in " ".join(str(e.proto.body) for e in app.get("html"))   # ...never as markup


# ---------- A real, empty shop ----------

def test_empty_shop_books_page_offers_ways_to_add(empty_shop):
    app = run_page("books")
    text = all_text(app)
    assert "No books yet" in text and "Every book in your shop" not in text
    app.button(key="books_add_first").click().run()          # "Add your first book"
    assert app.session_state["books_tab"] == "Add a book"


def test_adding_a_real_book_by_isbn(empty_shop, open_library):
    app = run_page("books", role="staff")                      # staff may add books
    app.session_state["books_tab"] = "Add a book"
    app.run()
    app.segmented_control(key="add_method").set_value("isbn").run()
    app.text_input(key="isbn_lookup_input").set_value("978-0-00-655068-6")
    app.button(key="FormSubmitter:isbn_lookup-Look up").click().run()
    assert not app.exception
    text = all_text(app)
    assert "Found on Open Library." in text
    assert "This is the exact edition with this ISBN." in text

    # The form is pre-filled from Open Library; price and stock are ours.
    assert app.text_input(key="add_title_1").value == "The God of Small Things"
    assert app.text_input(key="add_author_1").value == "Arundhati Roy"
    assert app.text_input(key="add_publisher_1").value == "Flamingo"
    assert app.number_input(key="add_year_1").value == 1998
    assert app.selectbox(key="add_genre_1").value == "Fiction"      # suggested from subjects
    assert app.number_input(key="add_price_1").value is None       # no Google Books key, so no price

    assert "add_reorder_1" not in [field.key for field in app.number_input]   # set once, in Settings
    app.session_state[session.DEFAULT_REORDER] = 4                # the shop's reorder level
    app.number_input(key="add_price_1").set_value(399.0)
    app.number_input(key="add_stock_1").set_value(3)
    app.button(key="FormSubmitter:add_book_form_1-Add book").click().run()
    assert not app.exception
    assert any("Added “The God of Small Things”" in shown(box.value) for box in app.success)

    conn = get_connection(empty_shop)
    try:
        row = conn.execute("SELECT * FROM books").fetchone()
    finally:
        conn.close()
    assert (row["isbn"], row["publisher"], row["published_year"], row["cover_id"], row["openlibrary_key"]) == (
        "9780006550686", "Flamingo", 1998, 10585942, "/books/OL31903694M")
    assert (row["selling_price_paise"], row["stock_quantity"], row["reorder_level"]) == (39900, 3, 4)


GOOGLE_KEY = "AIza" + "x" * 35       # the shape of a Google API key; not a real one


def look_up_god_of_small_things(app: AppTest) -> None:
    app.session_state["books_tab"] = "Add a book"
    app.run()
    app.segmented_control(key="add_method").set_value("isbn").run()
    app.text_input(key="isbn_lookup_input").set_value("978-0-00-655068-6")
    app.button(key="FormSubmitter:isbn_lookup-Look up").click().run()
    assert not app.exception


def test_no_google_books_key_means_google_is_never_asked(empty_shop, open_library, monkeypatch):
    asked = []
    monkeypatch.setattr(googlebooks, "fetch_json", lambda url: asked.append(url) or {})
    app = run_page("books")
    look_up_god_of_small_things(app)
    assert asked == []
    assert app.number_input(key="add_price_1").value is None
    assert "Google" not in html_bodies(app)


def test_isbn_lookup_fills_in_the_google_books_price(empty_shop, open_library, monkeypatch):
    fixtures = Path(__file__).parent / "fixtures"
    monkeypatch.setattr(googlebooks, "fetch_json", lambda url: json.loads(
        (fixtures / "googlebooks_isbn_9780006550686.json").read_text(encoding="utf-8")))
    app = run_page("books")
    app.secrets["google_books"] = {"api_key": GOOGLE_KEY}
    look_up_god_of_small_things(app)
    assert app.number_input(key="add_price_1").value == 399.0
    bodies = html_bodies(app)
    assert "Recommended price" in bodies
    assert "check the price and add your stock" in bodies
    assert GOOGLE_KEY not in bodies and GOOGLE_KEY not in all_text(app)

    app.number_input(key="add_stock_1").set_value(2)
    app.button(key="FormSubmitter:add_book_form_1-Add book").click().run()
    assert not app.exception
    conn = get_connection(empty_shop)
    try:
        assert conn.execute("SELECT selling_price_paise FROM books").fetchone()[0] == 39900
    finally:
        conn.close()


@pytest.fixture
def real_google(monkeypatch):
    """Answer Google Books with the real answers saved in tests/fixtures:
    no price for the printed ISBN, ebook prices when searched by title."""
    fixtures = Path(__file__).parent / "fixtures"
    asked = []

    def fake_fetch(url):
        url = urllib.parse.unquote_plus(url)
        asked.append(url)
        name = ("googlebooks_isbn_9780006550686_print.json" if "q=isbn:9780006550686" in url
                else "googlebooks_title_god_of_small_things.json" if 'intitle:"The God of Small Things"' in url
                else None)
        return json.loads((fixtures / name).read_text(encoding="utf-8")) if name else {}

    monkeypatch.setattr(googlebooks, "fetch_json", fake_fetch)
    return asked


def test_no_isbn_price_falls_back_to_the_title(empty_shop, open_library, real_google):
    app = run_page("books")
    app.secrets["google_books"] = {"api_key": GOOGLE_KEY}
    look_up_god_of_small_things(app)
    assert [("isbn:" in url, "intitle:" in url) for url in real_google] == [(True, False), (False, True)]
    assert app.number_input(key="add_price_1").value == 382.0
    assert "Recommended price" in html_bodies(app)


def test_a_book_from_the_title_search_gets_a_price_too(empty_shop, open_library, real_google):
    app = run_page("books")
    app.secrets["google_books"] = {"api_key": GOOGLE_KEY}
    app.session_state["books_tab"] = "Add a book"
    app.run()
    app.segmented_control(key="add_method").set_value("search").run()
    app.text_input(key="ol_search_input").set_value("the god of small things").run()
    app.button(key="use_result_0").click().run()
    assert not app.exception
    assert app.number_input(key="add_price_1").value == 382.0
    assert "Recommended price" in html_bodies(app)


def test_google_books_trouble_leaves_the_price_empty(empty_shop, open_library, monkeypatch):
    def fail(url):
        raise googlebooks.GoogleBooksError("busy")

    monkeypatch.setattr(googlebooks, "fetch_json", fail)
    app = run_page("books")
    app.secrets["google_books"] = {"api_key": GOOGLE_KEY}
    look_up_god_of_small_things(app)
    assert "Found on Open Library." in all_text(app)
    assert app.number_input(key="add_price_1").value is None
    assert not app.error


def test_searching_open_library_lists_real_matches(empty_shop, open_library):
    app = run_page("books")
    app.session_state["books_tab"] = "Add a book"
    app.run()
    app.segmented_control(key="add_method").set_value("search").run()
    assert "FormSubmitter:openlibrary_search-Search" not in [button.key for button in app.button]
    app.text_input(key="ol_search_input").set_value("go").run()      # too short to search yet
    assert "matches." not in all_text(app)
    app.text_input(key="ol_search_input").set_value("the god of small things").run()   # as typed
    assert not app.exception
    text = all_text(app)
    assert "5 matches." in text and "Check the author and year" not in text
    assert "Arundhati Roy · first published 1997" in text

    app.button(key="use_result_0").click().run()   # "Use this book"
    text = all_text(app)
    assert "This is the book in general, not a particular edition" in text
    assert app.text_input(key="add_isbn_1").value == ""          # no ISBN guessed for a work
    assert app.text_input(key="add_publisher_1").value == ""     # no edition facts guessed


# ---------- A second click while the first is still saving (January 2027 review) ----------

@pytest.fixture
def second_click(monkeypatch):
    """Stop the page the way Streamlit does when a button is clicked again
    while the first click is still being handled: right after something is
    saved, the next time the page touches st.session_state. The test then
    clicks the button again, as the restarted page would see it.

    (Seen in a real browser on 1 Jan 2027: one double click on Record sale
    saved two sales.)"""
    from streamlit.runtime.scriptrunner_utils.exceptions import StopException
    from streamlit.runtime.state.session_state_proxy import SessionStateProxy

    armed = []

    def stop_if_armed(name):
        real = getattr(SessionStateProxy, name)

        def wrapped(self, *args, **kwargs):
            if armed:
                armed.clear()
                raise StopException()
            return real(self, *args, **kwargs)
        monkeypatch.setattr(SessionStateProxy, name, wrapped)

    for name in ("__getitem__", "__setitem__", "__delitem__"):
        stop_if_armed(name)

    def after(module, function: str) -> None:
        real = getattr(module, function)

        def save_then_stop(*args, **kwargs):
            result = real(*args, **kwargs)
            if not after.done:
                after.done = True
                armed.append(True)
            return result
        after.done = False
        monkeypatch.setattr(module, function, save_then_stop)
    return after


def test_clicking_record_sale_twice_records_one_sale(data_dir, second_click):
    from services import sales

    owner, shop_file, ids = till_shop()
    app = open_till(owner)
    find(app, "train")
    second_click(sales, "record_sale")
    button = app.button(key="till_record")
    button.click().run()
    assert second_click.done
    button.click().run()                            # the restarted page still has the click
    assert not app.exception
    with connect(shop_file) as conn:
        assert conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == 1
    assert stock(shop_file, ids["train"]) == 7
    assert "Sale #1 recorded." in html_bodies(app) and "The basket is empty." in html_bodies(app)


def test_clicking_add_book_twice_adds_one_book(empty_shop, second_click):
    from services import books

    app = run_page("books")
    app.session_state["books_tab"], app.session_state["add_method"] = "Add a book", "manual"
    app.run()
    app.text_input(key="add_title_0").set_value("Only One")
    app.text_input(key="add_author_0").set_value("Someone")
    app.selectbox(key="add_genre_0").select("Fiction")
    app.number_input(key="add_price_0").set_value(100.0)
    second_click(books, "add_book")
    button = app.button(key="FormSubmitter:add_book_form_0-Add book")
    button.click().run()
    assert second_click.done
    button.click().run()
    assert not app.exception and not app.error
    with connect(empty_shop) as conn:
        assert [row[0] for row in conn.execute("SELECT title FROM books")] == ["Only One"]
    assert "Added “Only One” to the catalogue." in all_text(app).replace("\\", "")


def test_clicking_create_account_then_create_shop_twice(data_dir, second_click):
    app = run_app()
    for label, value in (("Your name", "Priya"), ("Choose a username", "priya"),
                         ("Choose a password", PASSWORD), ("Confirm password", PASSWORD)):
        field(app, label).set_value(value)
    second_click(accounts, "create_user")
    button = app.button(key="FormSubmitter:sign_up-Create account")
    button.click().run()
    assert second_click.done
    button.click().run()
    assert not app.exception and not app.error        # not "That username is taken"
    assert "Start a shop" in all_text(app)

    field(app, "Shop name").set_value("Kitaab Corner")
    second_click(accounts, "create_shop")
    button = app.button(key="FormSubmitter:create_shop-Create shop")
    button.click().run()
    assert second_click.done
    button.click().run()
    assert not app.exception and not app.error        # not "You already have a shop called…"
    with connect_accounts() as acc:
        assert [m.shop_name for m in accounts.memberships(acc, 1)] == ["Kitaab Corner"]


def test_clicking_cancel_sale_twice_cancels_only_that_sale(data_dir, second_click):
    from services import sales

    owner, shop_file, ids = till_shop()
    with connect(shop_file) as conn:
        for _ in range(3):
            record_sale(conn, [SaleLine(ids["malgudi"], 1, 30_000)], recorded_by=owner)
    app = open_till(owner)
    app.session_state["sales_view"] = "Recent sales"
    app.run()
    app.selectbox(key="cancel_sale_id_0").select(3)
    app.text_input(key="cancel_reason_0").set_value("Returned")
    second_click(sales, "cancel_sale")
    button = app.button(key="FormSubmitter:cancel_sale-Cancel sale")
    button.click().run()
    assert second_click.done
    button.click().run()
    assert not app.exception and not app.error
    with connect(shop_file) as conn:
        assert [row[0] for row in conn.execute("SELECT status FROM sales ORDER BY sale_id")] == [
            "completed", "completed", "cancelled"]
    assert "Sale #3 cancelled." in all_text(app).replace("\\", "")


def test_older_sales_can_be_reached_and_cancelled(data_dir):
    """Only the latest 20 could be seen or cancelled."""
    owner, shop_file, ids = till_shop()
    with connect(shop_file) as conn:
        conn.execute("UPDATE books SET stock_quantity = 100")
        conn.commit()
        for _ in range(25):
            record_sale(conn, [SaleLine(ids["malgudi"], 1, 30_000)], recorded_by=owner)
    app = open_till(owner)
    app.session_state["sales_view"] = "Recent sales"
    app.run()
    assert "#6<" in html_bodies(app) and "#5<" not in html_bodies(app)
    app.button(key="recent_more").click().run()
    assert "#1<" in html_bodies(app)
    assert not any(button.key == "recent_more" for button in app.button)      # nothing older left
    app.selectbox(key="cancel_sale_id_0").select(1)
    app.text_input(key="cancel_reason_0").set_value("Returned")
    app.button(key="FormSubmitter:cancel_sale-Cancel sale").click().run()
    with connect(shop_file) as conn:
        assert conn.execute("SELECT status FROM sales WHERE sale_id = 1").fetchone()[0] == "cancelled"
