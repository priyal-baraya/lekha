"""Tests for query.py, the SQL practice tool."""

import sqlite3

import pandas as pd
import pytest

import query
from database import connect, ensure_shop_database
from services.books import BookInput, add_book, count_books


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setenv("LEKHA_DATA_DIR", str(tmp_path))
    path = ensure_shop_database(1)
    with connect(path) as conn:
        add_book(conn, BookInput(title="Malgudi Days", author="R. K. Narayan", genre="Fiction", selling_price="250"))
    return path


def run(monkeypatch, *arguments):
    monkeypatch.setattr(query.sys, "argv", ["query.py", *arguments])
    query.main()


def test_it_reads_the_chosen_shop(shop, monkeypatch, capsys):
    run(monkeypatch, "--shop", "1", "SELECT title FROM books")
    assert "Malgudi Days" in capsys.readouterr().out


def test_it_cannot_change_the_shop(shop, monkeypatch):
    with pytest.raises((sqlite3.Error, pd.errors.DatabaseError)):
        run(monkeypatch, "--shop", "1", "DELETE FROM books")
    with connect(shop) as conn:
        assert count_books(conn) == 1


@pytest.mark.parametrize("arguments, answer", [
    (["--shop", "9", "SELECT 1"], "There's no database at"),
    (["--shop", "one", "SELECT 1"], "--shop needs the shop's number"),
])
def test_a_wrong_shop_is_explained(shop, monkeypatch, capsys, arguments, answer):
    run(monkeypatch, *arguments)
    assert answer in capsys.readouterr().out


def test_the_practice_queries_run_on_the_sample_data(monkeypatch, capsys):
    run(monkeypatch, "--sample", "sql/01_first_queries.sql")
    assert capsys.readouterr().out.count("-" * 72) == 9
