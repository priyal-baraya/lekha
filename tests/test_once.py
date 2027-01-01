"""Tests for services/once.py: a save happens once, however often its button is clicked."""

import threading
import time

import pytest

from services.once import Saves


def test_a_second_click_gets_the_first_ones_result():
    saves, calls = Saves(), []
    assert saves.once("form 1", lambda: calls.append(1) or "saved") == "saved"
    assert saves.once("form 1", lambda: calls.append(2) or "again") == "saved"
    assert calls == [1]
    assert saves.once("form 2", lambda: "another") == "another"


def test_a_click_during_the_save_waits_for_it():
    saves, calls, results, started = Saves(), [], [], threading.Event()

    def slow():
        started.set()
        time.sleep(0.2)
        calls.append(1)
        return len(calls)

    clicks = [threading.Thread(target=lambda: results.append(saves.once("form", slow))) for _ in range(3)]
    clicks[0].start()
    started.wait(2)
    for click in clicks[1:]:
        click.start()
    for click in clicks:
        click.join(5)
    assert calls == [1] and results == [1, 1, 1]


def test_a_refused_save_can_be_corrected_and_sent_again():
    saves = Saves()
    with pytest.raises(ValueError):
        saves.once("form", lambda: int("not a number"))
    assert saves.once("form", lambda: "fixed") == "fixed"


def test_forgetting_lets_it_be_saved_again():
    saves = Saves()
    saves.once("form", lambda: 1)
    saves.forget("form")
    saves.forget("never saved")
    assert saves.once("form", lambda: 2) == 2
