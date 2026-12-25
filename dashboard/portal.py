
"""Login screen and the sidebar tools: user strip, backups, accounts.

Sign-in is a local prototype (see dashboard/security.py for its limits). Writes to the pharmacy
database never happen here.
"""
import base64
import re
import sqlite3

import streamlit as st

from config import ROOT
from dashboard import security

LOGO = ROOT / "assets" / "logo" / "medilink_logo.png"
MIN_PASSWORD = 8


def _logo():
    try:
        return "data:image/png;base64," + base64.b64encode(LOGO.read_bytes()).decode("ascii")
    except OSError:
        return ""


def check_new_account(name, password, confirm):
    """Errors of the first-account form (empty list = valid). Pure function, tested."""
    errors = []
    if not str(name or "").strip():
        errors.append("Enter a user name.")
    elif not re.fullmatch(r"[A-Za-z0-9._@-]{3,40}", str(name).strip()):
        errors.append("User name: 3 to 40 letters, digits or . _ @ -")

    if len(password or "") < MIN_PASSWORD:
        errors.append(f"The password needs at least {MIN_PASSWORD} characters.")
    elif password != confirm:
        errors.append("The two passwords are different.")

    return errors


def _sign_in(name, password, first, confirm=""):
    """Returns (user or None, [error messages])."""
    name = str(name or "").strip()

    if first:
        errors = check_new_account(name, password, confirm)
        if errors:
            return None, errors
        security.add_user(name, password, "admin")
    elif not name or not password:
        return None, ["Enter your user name and your password."]

    wait = security.lock_remaining(name)
    if wait:
        return None, [
            f"Too many wrong passwords: this account is locked for {wait // 60 + 1} more minute(s)."
        ]

    found = security.login(name, password)

    if not found:
        wait = security.lock_remaining(name)
        if wait:
            return None, [
                "Too many wrong passwords: this account is now locked for 5 minutes."
            ]
        return None, ["Wrong user name or password."]

    return found, []


def require_login():
    """The user of this browser session, or the sign-in screen (and st.stop())."""
    if st.session_state.get("user"):
        return st.session_state["user"]

    st.markdown(
        "<style>section[data-testid='stSidebar'], "
        "[data-testid='stSidebarCollapsedControl'], "
        "[data-testid='collapsedControl']{display:none !important}</style>",
        unsafe_allow_html=True
    )

    try:
        first = not security.has_users()
    except sqlite3.Error as err:
        st.error(
            f"The accounts file (db/security.db) cannot be read: {err}. "
            "Check that the 'db' folder exists and is writable."
        )
        st.stop()

    with st.container(key="login-card"):
        logo = _logo()

        st.markdown(
            '<div class="ml-login-brand">'
            + (f'<img src="{logo}" alt="MediLink logo">' if logo else "")
            + '<div class="ml-login-title">MediLink</div>'
            + '<div class="ml-login-sub">'
            + (
                "Set up the administrator account"
                if first
                else "Hospital pharmacy · sign in"
            )
            + "</div></div>",
            unsafe_allow_html=True
        )

        if first:
            st.markdown(
                '<div class="ml-login-steps">'
                "First start on this computer: choose the administrator's "
                "user name and password. The administrator can then add pharmacist "
                "and read-only accounts from the menu (Tools)."
                "</div>",
                unsafe_allow_html=True
            )

        # Login form: Enter hint disabled
        with st.form("login_form", border=False, enter_to_submit=False):
            name = st.text_input(
                "User name",
                key="login_name",
                placeholder="e.g. pharmacist01",
                autocomplete="username"
            )

            password = st.text_input(
                "Password",
                type="password",
                key="login_password",
                autocomplete="new-password" if first else "current-password"
            )

            confirm = ""
            if first:
                confirm = st.text_input(
                    "Confirm the password",
                    type="password",
                    key="login_confirm",
                    autocomplete="new-password"
                )

                st.markdown(
                    f'<div class="ml-pw-rules">At least {MIN_PASSWORD} characters. '
                    "User name: letters, digits or . _ @ -</div>",
                    unsafe_allow_html=True
                )

            submitted = st.form_submit_button(
                "Create the account and sign in" if first else "Sign in",
                type="primary"
            )

        if submitted:
            try:
                found, errors = _sign_in(name, password, first, confirm)
            except sqlite3.IntegrityError:
                found, errors = None, ["This user name already exists."]
            except (ValueError, sqlite3.Error) as err:
                found, errors = None, [str(err)]

            if found:
                st.session_state["user"] = found
                st.session_state["page"] = "home"
                security.log("login")
                st.rerun()

            for error in errors:
                st.error(error, icon=":material/error:")

        st.markdown(
            '<div class="ml-login-note">'
            "Local prototype sign-in: passwords are stored as salted hashes "
            "in <b>db/security.db</b> on this computer. It is not hospital-grade "
            "authentication (no single sign-on, no two-factor authentication)."
            "</div>",
            unsafe_allow_html=True
        )

    st.stop()


def lot_of(code):
    """Lot number from a scanned GS1 code, '(10)LOT' or raw; otherwise the text itself."""
    code = code.strip()
    found = (
        re.search(r"\(10\)([^(\x1d]+)", code)
        or re.match(r"(?:\]d2)?01\d{14}17\d{6}10([^\x1d]+)", code)
    )
    return found.group(1) if found else code


def _sign_out():
    st.session_state.clear()


def tools(who):
    """User strip (name, role, sign out) and the Tools menu."""
    from dashboard import zones

    with st.sidebar:
        with st.container(key="user-strip"):
            st.markdown(
                f'<div class="ml-user">'
                f'{zones._e(who["name"])}'
                f'<span>{zones._e(who["role"])}</span>'
                f'</div>',
                unsafe_allow_html=True
            )
            st.button("Sign out", key="sign_out", on_click=_sign_out)

    with st.sidebar.expander("Tools"):
        if who["role"] == "viewer":
            st.caption("Read-only account.")
            return

        if st.button("Back up now", key="backup_now"):
            st.success(
                f"Backup {security.backup()} saved in db/backups"
            )

        if who["role"] == "admin":
            st.caption(
                "Audit log intact"
                if security.chain_ok()
                else "WARNING: audit log was altered"
            )

            new = st.text_input(
                "New user name",
                key="new_user_name"
            )

            pw = st.text_input(
                "New user password",
                type="password",
                key="new_user_pw"
            )

            role = st.selectbox(
                "Role",
                ["pharmacist", "viewer", "admin"],
                key="new_user_role"
            )

            if st.button("Add user", key="add_user"):
                try:
                    security.add_user(new, pw, role)
                    st.success("User added")
                except (ValueError, sqlite3.IntegrityError) as err:
                    st.error(
                        str(err)
                        if isinstance(err, ValueError)
                        else "This user name already exists."
                    )
