"""Doing a save once, however many times its button is clicked.

When a button is clicked again while the first click is still being
handled, Streamlit doesn't wait: it starts the page again at once, with
the button pressed again, while the first run may still be saving. On the
hosted Lekha a save takes a second or two, so a double click on "Record
sale" recorded two sales, and one on "Cancel sale" cancelled the next
sale as well (both seen in a real browser on 1 Jan 2027).

So each browser tab keeps one Saves. Every save has a key that names the
form it came from. The second click waits for the first to finish, then
gets its result instead of saving again.
"""

import threading
from collections.abc import Callable, Hashable
from typing import Any


class Saves:
    def __init__(self):
        self._lock = threading.Lock()
        self._done: dict[Hashable, Any] = {}

    def once(self, key: Hashable, save: Callable[[], Any]) -> Any:
        """Run save() and remember what it returned; for a key already
        saved, return that instead. If save() raises (a rule was broken),
        nothing is remembered, so the form can be corrected and sent again.

        save() must not use Streamlit: that's where a run being replaced
        stops, which would leave the save done but not remembered."""
        with self._lock:
            if key not in self._done:
                self._done[key] = save()
            return self._done[key]

    def forget(self, key: Hashable) -> None:
        with self._lock:
            self._done.pop(key, None)
