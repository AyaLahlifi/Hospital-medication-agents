"""MediLink dashboard - entry point.

Run from the project folder:   streamlit run app.py

Phase 2: visual foundation (menu, five pages, three-column layout).
Phase 3: the 'Overview' page shows the real figures of dashboard.data.overview_data().
Phase 4: the pharmacist's buttons ('Start the day', 'Approve', 'Reject') are switched on.

Language: English from the very first render, with no language switch. The database, data.py,
actions.py and the agents keep their French values; dashboard.zones and dashboard.i18n translate
what is shown. The scenario chosen in the menu is turned back into its id before any agent call.

This file itself only READS the database. It checks it first (read-only connection), never runs
a cycle, a forecast or a simulation, never creates or resets the database, and never approves
or rejects. On the home page only, it reads overview_data() and the waiting proposals
(actions.pending_details(), SELECT only), once per Streamlit rerun. overview_data() goes through
dashboard.cache: computed again only when the database has changed (st.cache_data keyed by the
database version, cleared after every action); pending_details() is always read live. Every write happens only
when the pharmacist clicks a button: the button callback calls dashboard.zones._dispatch(),
the only caller of the write functions of dashboard.actions. A rerun never writes.
"""

import streamlit as st
from PIL import Image

from config import ROOT
from dashboard import actions, cache, data, i18n, zones
from dashboard.style import css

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

# 1. Safety check BEFORE any database access (unchanged since Phase 1).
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


# 2. Real data for the home page only (option 2): one call of each per rerun, only on a valid
#    database. details = waiting proposals (SELECT only); None -> no action button is drawn.
overview = None
details = None
details_problem = None
if db_status["ok"] and page == "home":
    try:
        overview = cache.overview_data(selected_scenario(info))
    except Exception as err:        # unexpected error: clean message for render_home(), no traceback
        overview = {"ok": False,
                    "error": f"unexpected error while reading the data ({type(err).__name__})."}
    if overview.get("ok"):
        try:
            details = actions.pending_details()
        except Exception as err:    # proposals unreadable: no button at all, explicit red message
            details_problem = ("The pending proposals could not be read "
                               f"({type(err).__name__}): no action button is shown.")

# 'Start the day' is enabled only on a valid database; a click goes through zones._dispatch.
zones.render_sidebar(page, info, zones.menu_badges(overview),     # None -> no badge (other pages)
                     actions_enabled=db_status["ok"])

if not db_status["ok"]:
    zones.render_database_error(db_status)
    zones.render_flash()     # the result of a click is never lost
    st.stop()                # nothing below runs without a valid database

# 3. Main column (selected page) + right column (hospital, agents, messages), as in the reference.
main, aside = st.columns([3, 2], gap="medium")
with main:
    zones.render_page_header(page)
    zones.render_flash()     # on EVERY page: a cycle can be started from the menu of any page
    if details_problem:
        st.markdown(zones.flash_html({"ok": False, "message": details_problem}), unsafe_allow_html=True)
    zones.render_page_body(page, overview if page == "home" else None, info,
                           details if page == "home" else None, scenario=selected_scenario(info))
with aside:
    zones.render_aside()