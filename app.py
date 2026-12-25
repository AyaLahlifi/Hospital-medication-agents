"""MediLink dashboard - entry point.

Run from the project folder:   streamlit run app.py

Language: English from the very first render, with no language switch. The database, data.py,
actions.py and the agents keep their French values; dashboard.zones, dashboard.timeline and
dashboard.i18n translate what is shown. The scenario chosen in the menu is turned back into its
id before any agent call.

This file itself only READS the database. It checks it first (read-only connection), never runs
a cycle, a forecast or a simulation, never creates or resets the database, and never approves
or rejects. Every write happens only when the pharmacist clicks a button: the button callback
calls dashboard.zones._dispatch(), the only caller of the write functions of dashboard.actions
(Run agents, Next day, Approve, Reject, movements, new medicine, restock request). A rerun
never writes. Sign-in (dashboard.portal / security) is a local prototype:
see dashboard/security.py for its limits.
"""

import streamlit as st
from PIL import Image

from config import DB_PATH, ROOT
from dashboard import actions, cache, data, i18n, portal, zones
from dashboard.style import css, extra_css

FAVICON = ROOT / "assets" / "logo" / "favicon.png"      # MediLink logo, 64 x 64 px


def page_icon():
    """Browser-tab icon: the MediLink logo (no emoji). If the file is missing, None lets
    Streamlit use its default icon."""
    try:
        return Image.open(FAVICON)
    except OSError:
        return None


st.set_page_config(page_title="MediLink · Dashboard", page_icon=page_icon(), layout="wide",
                   initial_sidebar_state="expanded")
st.markdown(css(), unsafe_allow_html=True)
st.markdown(extra_css(), unsafe_allow_html=True)

# 1. Sign-in first (nothing of the pharmacy is shown before), then the safety check of the database.
who = portal.require_login()
can_act = who["role"] != "viewer"
db_status = data.database_status()
info = data.sidebar_info() if db_status["ok"] else None
page = zones.current_page()


def selected_scenario(info):
    """Scenario chosen in the menu, read from st.session_state without changing it.
    The widget stores an English label ('Quiet', 'Normal', 'Busy'); the agents use an id
    ('low', 'expected', 'high'). An old French label ('Calme', 'Chargé') is still understood.
    Missing, deselected or unknown -> configured scenario."""
    chosen = i18n.scenario_id(st.session_state.get("scenario_view"))
    if chosen in data.SCENARIO_LABELS:
        return chosen
    configured = (info or {}).get("scenario")
    return configured if configured in data.SCENARIO_LABELS else "expected"


# 2. Real data for the home page only: one call of each per rerun, only on a valid database.
#    details = waiting proposals (SELECT only); None -> no action button is drawn.
overview = None
details = None
details_problem = None
extras = None
if db_status["ok"] and page == "home":
    try:
        overview = cache.overview_data(selected_scenario(info))
    except Exception as err:        # unexpected error: clean message for render_home(), no traceback
        overview = {"ok": False,
                    "error": f"unexpected error while reading the data ({type(err).__name__})."}
    if overview.get("ok"):
        try:
            details = actions.pending_details() if can_act else None
        except Exception as err:    # proposals unreadable: no button at all, explicit red message
            details_problem = ("The pending proposals could not be read "
                               f"({type(err).__name__}): no action button is shown.")
        stock = cache.stock_page_data()
        extras = {"db_path": DB_PATH, "stock_rows": stock["rows"] if stock.get("ok") else None}

# Menu: pages, simulation controls (enabled only on a valid database and for a non-viewer),
# global search, user and tools.
zones.render_sidebar(page, info, zones.menu_badges(overview),     # None -> no badge (other pages)
                     actions_enabled=db_status["ok"] and can_act)
if db_status["ok"]:
    zones.render_global_search()
portal.tools(who)

if not db_status["ok"]:
    zones.render_database_error(db_status)
    zones.render_flash()     # the result of a click is never lost
    st.stop()                # nothing below runs without a valid database

# 3. Main column (selected page) + right column (hospital, agents, messages).
main, aside = st.columns([3, 2], gap="medium")
with main:
    zones.render_page_header(page)
    zones.render_flash()     # on EVERY page: a cycle can be started from the menu of any page
    if not can_act:
        st.markdown('<div class="ml-confirm" role="status">Read-only account: you can consult every page; '
                    'actions (agents, approvals, movements, requests) are disabled.</div>', unsafe_allow_html=True)
    if details_problem:
        st.markdown(zones.flash_html({"ok": False, "message": details_problem}), unsafe_allow_html=True)
    zones.render_page_body(page, overview if page == "home" else None, info,
                           details if page == "home" else None, scenario=selected_scenario(info),
                           extras=extras)
with aside:
    zones.render_aside()
zones.render_quick_view(selected_scenario(info))
zones.render_hospital_dialog()
