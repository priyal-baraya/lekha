"""Who is signed in, which shop they're working in, and what they may do.

Streamlit keeps st.session_state per browser tab, on the server. Lekha
stores only the signed-in person's user_id and chosen shop there. Their
role is read fresh from the accounts database on every page run (in
app.py), so if an owner removes someone or changes their role, it takes
effect on that person's next click.

A signed-in tab is also signed out when:
  * nobody has clicked anything for IDLE_MINUTES (a till left open);
  * the account's password was changed somewhere else.
"""

import logging
import os
import time

import streamlit as st

from database import connect_accounts, where_data_lives
from services import accounts, googlebooks
from services.once import Saves
from services.permissions import ACTIONS, can
from ui.components import plain

log = logging.getLogger("lekha.security")

USER = "lekha_user_id"
METHOD = "lekha_sign_in_method"     # "password" or "google"
STAMP = "lekha_credential_stamp"    # see accounts.credential_stamp
LAST_SEEN = "lekha_last_seen"       # time of the last click, for the idle limit
SHOP = "lekha_shop_id"
ROLE = "lekha_role"
SHOP_NAME = "lekha_shop_name"
DEFAULT_REORDER = "lekha_default_reorder"
SIGNED_OUT_REASON = "lekha_signed_out_reason"
SAVES = "lekha_saves"               # what this tab has saved, so a double click saves once

IDLE_MINUTES = 60
MIN_COOKIE_SECRET_LENGTH = 32


def user_id() -> int | None:
    return st.session_state.get(USER)


# Longest name shown in the account menu's label before it's cut short.
ACCOUNT_LABEL_NAME_LIMIT = 24


def account_label(display_name: str, shop_name: str | None = None) -> str:
    """The account menu's label in the navigation bar: "Asha · Kitab Ghar".

    Streamlit reads navigation labels as Markdown, and both names are
    typed by people, so each goes through plain() (a name like
    "**Owner**" shows exactly as typed). Long names are cut short with
    "…" so the menu can't push the pages off the bar.
    """
    def short(text: str) -> str:
        text = " ".join(str(text).split())
        return text if len(text) <= ACCOUNT_LABEL_NAME_LIMIT else text[:ACCOUNT_LABEL_NAME_LIMIT - 1].rstrip() + "…"

    label = plain(short(display_name))
    return f"{label} · {plain(short(shop_name))}" if shop_name else label


def role() -> str | None:
    return st.session_state.get(ROLE)


def shop_name() -> str | None:
    return st.session_state.get(SHOP_NAME)


def default_reorder_level() -> int:
    return st.session_state.get(DEFAULT_REORDER, 2)


def can_do(action: str) -> bool:
    return can(role(), action)


def require(action: str) -> None:
    """Stop the page unless the current role allows the action."""
    if not can_do(action):
        st.error(f"Only the shop's owners can {ACTIONS[action][0].lower() + ACTIONS[action][1:]}.")
        st.stop()


def sign_in(new_user_id: int, method: str) -> None:
    with connect_accounts() as acc:
        stamp = accounts.credential_stamp(acc, new_user_id)
    # Start from a clean slate, so nothing from before signing in carries over.
    # A second click can stop this part-way and run the page again, so SAVES
    # (which knows an account was just made) goes last, and USER is set only
    # once everything that goes with it is.
    for key in list(st.session_state.keys()):
        if key != SAVES:
            del st.session_state[key]
    st.session_state[METHOD] = method
    st.session_state[LAST_SEEN] = time.monotonic()
    st.session_state[STAMP] = stamp
    st.session_state[USER] = new_user_id
    st.session_state.pop(SAVES, None)


def once(key, save):
    """Run save() once for this key, however many times its button is
    clicked, and return its result each time (services/once.py)."""
    return st.session_state.setdefault(SAVES, Saves()).once(key, save)


def forget_save(key) -> None:
    st.session_state.setdefault(SAVES, Saves()).forget(key)


def remember_new_password() -> None:
    """After this tab changed the password, keep this tab signed in
    (other tabs that knew the old password are signed out)."""
    with connect_accounts() as acc:
        st.session_state[STAMP] = accounts.credential_stamp(acc, user_id())


def check_still_valid(current_stamp: str | None) -> None:
    """Sign this tab out if it has been idle too long or the password
    changed elsewhere (its credential_stamp is no longer the one this tab
    signed in with). Called by app.py at the start of every page run."""
    if user_id() is None:
        return
    now = time.monotonic()
    last_seen = st.session_state.get(LAST_SEEN, now)
    if now - last_seen > IDLE_MINUTES * 60:
        log.info("Account %s signed out after %s idle minutes", user_id(), IDLE_MINUTES)
        sign_out(f"You were signed out after {IDLE_MINUTES} minutes without any activity. Sign in again.")
    if st.session_state.get(METHOD) == "password" and current_stamp != st.session_state.get(STAMP):
        log.info("Account %s signed out: its password changed", user_id())
        sign_out("Your password was changed, so you were signed out. Sign in with the new password.")
    st.session_state[LAST_SEEN] = now


def sign_out(reason: str | None = None) -> None:
    method = st.session_state.get(METHOD)
    # Forget everything this tab knew: the person, the shop, and any
    # half-finished work such as a sale basket.
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    if reason:
        st.session_state[SIGNED_OUT_REASON] = reason    # shown on the sign-in page
    if method == "google" and google_configured():
        st.logout()      # also clears Google's sign-in cookie, then reloads
    st.rerun()


def network_address() -> str:
    """The visitor's network address, for limits on repeated failures."""
    try:
        address = st.context.ip_address
    except Exception:            # no browser connection
        return "unknown"
    return address if isinstance(address, str) and address else "unknown"


def choose_shop(shop_id: int) -> None:
    st.session_state[SHOP] = shop_id
    # The basket and anything else half-done at the till belong to the old shop.
    till = [key for key in st.session_state if str(key).startswith("till_")]
    for key in (ROLE, SHOP_NAME, DEFAULT_REORDER, "basket", *till):
        st.session_state.pop(key, None)


def google_configured() -> bool:
    """True when .streamlit/secrets.toml has Google sign-in credentials.

    The cookie secret signs the cookie that keeps a Google sign-in, so a
    short, guessable one would let someone forge it: Google sign-in stays
    off until it is at least 32 characters."""
    try:
        auth = st.secrets.get("auth", {})
    except Exception:          # no secrets file at all
        return False
    if not (auth.get("redirect_uri") and auth.get("cookie_secret") and auth.get("google")):
        return False
    if len(str(auth.get("cookie_secret"))) < MIN_COOKIE_SECRET_LENGTH:
        log.warning("Google sign-in is off: cookie_secret in secrets.toml must be at least %s characters",
                    MIN_COOKIE_SECRET_LENGTH)
        return False
    return True


TURSO_SETTINGS = ("LEKHA_TURSO_URL", "LEKHA_TURSO_TOKEN")


def copy_turso_settings(secrets, environ) -> None:
    """On the hosted Lekha, the Turso address and token are in the app's
    secrets (docs/hosting.md); database.py reads them from the environment.
    A value already in the environment wins."""
    for name in TURSO_SETTINGS:
        value = secrets.get(name)
        if name not in environ and isinstance(value, str) and value.strip():
            environ[name] = value.strip()


_told_where_data_lives = False


def use_turso_settings_from_secrets() -> None:
    global _told_where_data_lives
    try:
        secrets = {name: st.secrets.get(name) for name in TURSO_SETTINGS}
    except Exception:          # no secrets file at all: Lekha uses its own files
        secrets = {}
    copy_turso_settings(secrets, os.environ)
    if not _told_where_data_lives:
        # Once per run, in the terminal (or the host's log), so it's easy
        # to see whether the hosted Lekha is using Turso.
        print(where_data_lives(), flush=True)
        _told_where_data_lives = True


def google_books_key() -> str | None:
    """The Google Books API key from .streamlit/secrets.toml, or None.
    Without one, Lekha never asks Google Books for a price."""
    try:
        key = st.secrets.get("google_books", {}).get("api_key")
    except Exception:          # no secrets file at all
        return None
    if not key:
        return None
    key = str(key).strip()
    if not googlebooks.valid_key(key):
        log.warning("Google Books price suggestions are off: api_key in secrets.toml isn't a Google API key")
        return None
    return key


def names(user_ids) -> dict[int, str]:
    """Display names for "recorded by" columns."""
    with connect_accounts() as acc:
        return accounts.display_names(acc, user_ids)
