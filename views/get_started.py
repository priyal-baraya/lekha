"""Create a shop or join one: for people signed in but not part of any shop yet,
and from the account menu ("Start or join a shop") for anyone who wants another.

Laid out as on the design canvas (GetStarted artboard): the page header,
then two cards side by side, which stack on a phone.
"""

import logging
import sqlite3

import streamlit as st

import database
from database import connect_accounts
from services import ValidationError, accounts, limits
from ui import components as ui
from ui import session

log = logging.getLogger(__name__)

ui.page_header("Get started")
ui.show_flash()

create_col, join_col = st.columns(2, gap="medium")

with create_col, st.container(key="lekha_card_create_shop"):
    ui.card_heading("Start a shop")
    with st.form("create_shop", border=False):
        name = st.text_input("Shop name", placeholder="As it appears on your sign", max_chars=80)
        created = st.form_submit_button("Create shop", type="primary")
    if created:
        me, this_shop = session.user_id(), ("shop", name)

        def create() -> int:
            with connect_accounts() as acc:
                return accounts.create_shop(acc, me, name)

        try:
            # A second click carries on with the shop just made, instead of
            # "You already have a shop called…".
            shop_id = session.once(this_shop, create)
        except ValidationError as problem:
            ui.show_errors(problem.errors)
        else:
            try:
                database.ensure_shop_database(shop_id)
            except sqlite3.Error:
                # On the hosted Lekha, each shop's database is made in
                # advance (docs/hosting.md); with none ready, undo the shop.
                log.exception("Shop %s's database couldn't be set up", shop_id)
                with connect_accounts() as acc:
                    accounts.undo_new_shop(acc, me, shop_id)
                session.forget_save(this_shop)
                st.error("Lekha couldn't set up this shop's database, so the shop wasn't created.")
                st.stop()
            session.choose_shop(shop_id)
            st.session_state["lekha_go_home"] = True      # app.py opens the Overview
            ui.flash("success", "Your shop is ready.")
            session.forget_save(this_shop)
            st.rerun()

with join_col, st.container(key="lekha_card_join_shop"):
    ui.card_heading("Join with a code")
    with st.form("join_shop", border=False):
        code = st.text_input("Invite code", placeholder="For example ABCDE-FGHJK", max_chars=20)
        joined = st.form_submit_button("Join shop", type="primary")
    # Wrong codes are limited per person, so codes can't be guessed by trying many.
    who = f"user:{session.user_id()}"
    if joined and limits.INVITE_FAILURES.blocked(who):
        st.error(f"Too many wrong invite codes. Wait {limits.WINDOW_MINUTES} minutes, then try again.")
    elif joined:
        me = session.user_id()

        def join() -> int:
            with connect_accounts() as acc:
                return accounts.redeem_invitation(acc, me, code)

        try:
            shop_id = session.once(("join", code), join)
        except ValidationError as problem:
            limits.INVITE_FAILURES.record(who)
            ui.show_errors(problem.errors)
        else:
            session.choose_shop(shop_id)
            st.session_state["lekha_go_home"] = True
            ui.flash("success", "You've joined the shop.")
            st.rerun()
