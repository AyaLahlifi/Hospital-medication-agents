"""What the dashboard draws on screen (Streamlit only, no database writes).

Phase 2: the visual foundation of the MedFlow reference.
- menu column (st.sidebar): brand, the five pages, simulation controls (disabled for now)
- main column: page title + subtitle, then the sections of the selected page
- right column: hospital, control room of the seven agents, agent messages (empty for now)

Phase 3: the 'Vue d'ensemble' page shows the real figures of dashboard.data.overview_data().
The *_html() functions only build HTML text (no Streamlit call, easy to test); every value
that comes from the database or the agents goes through html.escape().

Phase 4: pharmacist actions. zones.py never writes itself: every click goes through ONE
function, _dispatch(), the only caller of dashboard.actions (run_day, approve_proposal,
reject_proposal). It always passes rendered_version (page version when the button was drawn)
and current_version (version at click time), and increments st.session_state["view_version"]
after every attempt, so a second click from the same page is refused (stale_page).
These controls are OFF unless app.py turns them on (actions_enabled / details), so this file
alone changes nothing on screen.

Language: the dashboard is shown in ENGLISH from the first render. data.py, actions.py, the agents
and the database keep their French values; every French value that reaches the screen is
translated HERE, at display time, through dashboard.i18n (by its key whenever one exists:
status, kind, scenario id, location id...). A translated label is never passed back to the
business code: widgets keep internal ids as values and only format them in English.
"""

import base64
import html
import re
from datetime import date, datetime, timedelta
from numbers import Integral

import pandas as pd
import streamlit as st

from dashboard import actions, cache, data, hospital, i18n
from dashboard.data import SCENARIO_LABELS
from config import DB_PATH, ROOT
from dashboard.style import AGENTS, PAGE_IDS, PAGES, nav_badges_css

# Official MediLink logo: the green pharmacy cross with the bowl and snake (the reference image),
# tight square crop, transparent outside, 192 x 192 px shown at 48 x 48 px (sharp on HiDPI
# screens). It replaces the former teal square with a '+'. The original image is kept unchanged
# next to it (assets/logo/medilink_logo_original.jpg).
LOGO_FILE = ROOT / "assets" / "logo" / "medilink_logo.png"


def logo_html():
    """The logo on the left of 'MediLink' in the menu, embedded as a data URI (no file server
    needed). If the file is missing, nothing is drawn: the old teal square is gone for good."""
    try:
        encoded = base64.b64encode(LOGO_FILE.read_bytes()).decode("ascii")
    except OSError:
        return ""
    return (f'<img class="ml-logo-img" src="data:image/png;base64,{encoded}" '
            'alt="MediLink logo" width="48" height="48">')

# Sections of each page and the phase that will fill them (titles from the reference).
PAGE_SECTIONS = {
    "home": [("Key figures", "Shortages · Early alerts · Lots to watch · Pending requests", 3),
             ("To decide now", "One card per request: sources, cost, escalation, Approve / Reject", 3),
             ("Alerts", "Current alerts, from the most serious to the least serious", 3)],
    "stock": [("Stock by medicine and location", "Search, “Alerts only” filter, table of the 5 locations", 5),
              ("Medicine details", "Stock, safety, minimum, 7-day need, surplus, state, FEFO lots", 5)],
    "new": [("1 · Medicine record", "Name, active substance, form, dosage, category, unit, storage", 7),
            ("2 · Thresholds for the 5 locations", "Safety ≤ minimum ≤ maximum, required everywhere", 7),
            ("3 · First delivery (optional)", "Location, quantity, lot number, expiry date", 7)],
    "moves": [("Event", "Issue · Supplier delivery · Disposal of expired lots · Planned need", 6),
              ("Movement ledger", "Time, type, medicine, from → to, quantity", 6)],
    "req": [("Department requests", "Request, medicine, department, quantity, urgency, status", 6)],
}


# ---------------------------------------------------------------- navigation state
def current_page():
    """The selected page, kept in st.session_state between reruns (default: Overview)."""
    if st.session_state.get("page") not in PAGE_IDS:
        st.session_state["page"] = "home"
    return st.session_state["page"]


def _go(page_id):
    st.session_state["page"] = page_id


def _page(page_id):
    return next(p for p in PAGES if p["id"] == page_id)


# ---------------------------------------------------------------- menu column
def render_sidebar(page_id, info, badges=None, actions_enabled=False):
    """info: dashboard.data.sidebar_info(), or None when the database is unavailable.
    badges: menu_badges(overview), or None (then no badge is shown, as in phase 2).
    actions_enabled: True turns 'Start the day' on (phase 4); False keeps it disabled."""
    with st.sidebar:
        st.markdown(
            f'<div class="ml-brand">{logo_html()}'
            '<div><div class="ml-brand-name">MediLink</div>'
            '<div class="ml-brand-sub">Hospital pharmacy</div></div></div>',
            unsafe_allow_html=True,
        )

        with st.container(key="nav"):
            for p in PAGES:
                st.button(_nav_label(p, badges), key=f"nav_{p['id']}", icon=p["icon"],
                          type="primary" if p["id"] == page_id else "secondary",
                          on_click=_go, args=(p["id"],), use_container_width=True,
                          disabled=info is None)
            if badges and not NAV_BADGES_IN_LABEL:    # inside the menu block: only a 4 px gap
                render_nav_badges(badges)

        with st.container(key="side_controls"):
            _render_simulation_controls(info, actions_enabled)


def _render_simulation_controls(info, actions_enabled=False):
    if info is None:
        st.markdown('<div class="ml-day">DATABASE UNAVAILABLE</div>', unsafe_allow_html=True)
        return

    day = f"DAY {info['day_number']} · " if info["day_number"] else ""
    last = effective_last_cycle(info)                    # database or this session, the most recent
    cycle_time = last[11:16] if last else "—"            # 'YYYY-MM-DDTHH:MM:SS' -> 'HH:MM'
    cycle_label = "last cycle" if last else "no cycle yet"
    st.markdown(
        f'<div class="ml-day">{html.escape(day + i18n.date_label(info.get("sim_date")))}</div>'
        f'<div class="ml-cycle"><span class="ml-cycle-time">{cycle_time}</span>'
        f'<span class="ml-cycle-label">{cycle_label}</span></div>',
        unsafe_allow_html=True,
    )

    # 'Start the day' runs ONE real cycle, only on click (decision D2), through _dispatch.
    version = view_version()
    st.button("Start the day", key="btn_cycle", type="primary", disabled=not actions_enabled,
              use_container_width=True, on_click=_dispatch, args=("cycle", version),
              help="Runs one real cycle of the agents: proposals and escalations. No stock is changed.")
    # Session key "cycle_confirm_pending" (data) is distinct from the button key "cycle_confirm"
    # (widget): Streamlit forbids setting a button key through st.session_state.
    pending = st.session_state.get(CYCLE_PENDING_KEY) if actions_enabled else None
    if pending:
        st.markdown(f'<div class="ml-confirm" role="alert">{_e(pending.get("pending"))} pending proposal(s) '
                    'will be withdrawn and recalculated. Confirm?</div>',
                    unsafe_allow_html=True)
        ok_col, cancel_col = st.columns(2, gap="small")
        ok_col.button("Confirm", key="cycle_confirm", type="primary", use_container_width=True,
                      on_click=_dispatch, args=("cycle_confirmed", version))   # fresh version (this render)
        cancel_col.button("Cancel", key="cycle_cancel", use_container_width=True,
                          on_click=_cancel_cycle_confirm)
    # Visible for the layout; they do nothing until their phase (10: next day, D8: reset).
    col1, col2 = st.columns(2, gap="small")
    col1.button("Next day", key="btn_next", disabled=True, use_container_width=True,
                help="Moves the simulation date forward by one day (phase 10)")
    col2.button("Restart", key="btn_reset", disabled=True, use_container_width=True,
                help="Reset postponed (decision D8)")

    # Scenario = display only (decision D5). Default: the scenario configured for the agents.
    # The widget shows English labels; app.selected_scenario() turns the label back into the id
    # ('low' / 'expected' / 'high') with i18n.scenario_id(): the agents never see a label.
    labels = [i18n.scenario(sid) for sid in SCENARIO_LABELS]
    if st.session_state.get("scenario_view") not in labels:      # old French label of this session
        sid = i18n.scenario_id(st.session_state.get("scenario_view"))
        if sid:
            st.session_state["scenario_view"] = i18n.scenario(sid)
    default = i18n.scenario(info["scenario"]) if info["scenario"] in SCENARIO_LABELS else "Normal"
    st.segmented_control("Demand scenario", labels, default=default, key="scenario_view",
                         label_visibility="collapsed")


# ---------------------------------------------------------------- main column
def render_page_header(page_id):
    p = _page(page_id)
    st.markdown(f'<h1 class="ml-title">{html.escape(p["title"])}</h1>'
                f'<p class="ml-sub">{html.escape(p["sub"])}</p>', unsafe_allow_html=True)

# ================================================================ PAGE STOCK (maquette Main.dc.html)
# Consultation only: every value comes from data.stock_page_data() / data.medication_stock_details()
# (read-only, real database). The only clicks are navigation ones (select a medicine, filter, go to
# 'Nouveau médicament'): nothing here calls dashboard.actions.
STOCK_LOCATIONS = (("D01", "ED"), ("D02", "SURG"), ("D03", "ICU"), ("D04", "MED"), ("PH01", "PHARM"))
# Stock state of one location, as in the reference: CRITICAL (< safety), SHORTAGE (< min), EARLY
# (planning agent). Lot alerts (expired / near expiry) are shown on the lots, not as a stock state.
STOCK_STATES = {"CRITICAL": ("Critical", "bad"), "SHORTAGE": ("Shortage", "bad"), "EARLY": ("Early alert", "warn")}
STOCK_OK = ("OK", "ok")
STOCK_RULE_TAGS = {"chaine_du_froid_obligatoire": "2–8 °C", "double_validation_pharmacien": "double validation"}


def _med_name(value):
    """A medicine name of the database (French) as shown on screen (English when known)."""
    return i18n.medication(value)


def _loc_name(value):
    """A location id or French location name as shown on screen."""
    return i18n.location(value)
# The six medicines shown as chips under the hospital (ids, not names: names change in the dataset).
ASIDE_MEDICATIONS = ("M001", "M002", "M003", "M006", "M007", "M011")


def _missing(value):
    return value is None or bool(pd.isna(value))


def _fmt_qty(value):
    """A quantity for display: '—' when missing, no useless '.0'."""
    if _missing(value):
        return "—"
    number = float(value)
    return str(int(number)) if number.is_integer() else f"{number:g}"


def _fr_date(iso):
    """'2027-04-09' -> '09/04/2027' (day/month/year); '—' when missing, the raw text when invalid."""
    if _missing(iso) or not str(iso).strip():
        return "—"
    try:
        return datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return str(iso)


def _widget_key(value):
    """A medicine id made safe for a Streamlit key / CSS class (st-key-...)."""
    return re.sub(r"[^0-9A-Za-z_-]", "_", str(value))


def _toggle_stock_alerts():
    st.session_state["stock_alerts_only"] = not st.session_state.get("stock_alerts_only", False)


def _select_medication(id_med):
    st.session_state["stock_selected_medication"] = id_med


def selected_medication(medications):
    """The medicine shown in the Stock detail and highlighted in the chips. It is kept while the
    search or the filter hides it (as in the reference); default: the first chip medicine found,
    else the first medicine. None when the catalogue is empty."""
    chosen = st.session_state.get("stock_selected_medication")
    if chosen in medications:
        return chosen
    default = next((m for m in ASIDE_MEDICATIONS if m in medications), next(iter(medications), None))
    if default is not None:
        st.session_state["stock_selected_medication"] = default
    return default


def stock_state(alert_types):
    """(label, tone) of one location from its alert kinds: Critical / Shortage / Early alert / OK."""
    kinds = alert_types if isinstance(alert_types, (list, tuple, set)) else []
    for kind in ("CRITICAL", "SHORTAGE", "EARLY"):
        if kind in kinds:
            return STOCK_STATES[kind]
    return STOCK_OK


def stock_list_entries(rows, alerts_only=False):
    """One entry per medicine, in alphabetical order of the English name: name, id, unit,
    tag, one cell per location (D01, D02, D03, D04, PH01; None if the location has no threshold),
    total usable stock. alerts_only keeps the medicines with at least one non-OK location."""
    entries = []
    if rows is None or rows.empty:
        return entries
    for id_med, group in rows.groupby("id_med", sort=False):
        by_location = {r.id_department: r for r in group.itertuples()}
        cells = []
        for location, short in STOCK_LOCATIONS:
            r = by_location.get(location)
            if r is None:
                cells.append(None)
                continue
            label, tone = stock_state(r.alert_types)
            cells.append({"stock": r.non_expired_stock, "min": r.min_stock, "label": label, "tone": tone,
                          "location": _loc_name(r.id_department), "short": short})
        tones = [stock_state(r.alert_types)[1] for r in group.itertuples()]
        rules = [x for x in group["transfer_rule"].tolist() if x]
        first = group.iloc[0]
        entries.append({"id": id_med, "name": _med_name(first["medication"]), "unit": i18n.unit(first["unit"]),
                        "tag": STOCK_RULE_TAGS.get(rules[0]) if rules else None,
                        "cells": cells, "total": group["non_expired_stock"].sum(),
                        "in_alert": any(t != "ok" for t in tones)})
    # Alphabetical order of the names SHOWN (English): data.py sorts by the French names.
    entries.sort(key=lambda e: (str(e["name"]).casefold(), str(e["id"])))
    return [e for e in entries if e["in_alert"]] if alerts_only else entries


def stock_head_html(location_names):
    """Header row of the medicine list (MEDICINE, the five locations, TOTAL), as in the reference."""
    cells = ['<div class="ml-sth left" role="columnheader">MEDICINE</div>']
    cells += [f'<div class="ml-sth" role="columnheader" title="{_e(_loc_name(loc))}">{_e(short)}</div>'
              for loc, short in STOCK_LOCATIONS]
    cells.append('<div class="ml-sth" role="columnheader">TOTAL</div>')
    return f'<div class="ml-srow head" role="row">{"".join(cells)}</div>'


def stock_sub_html(entry):
    sub = f'{entry["id"]} · {entry["unit"]}' + (f' · {entry["tag"]}' if entry.get("tag") else "")
    return f'<span class="ml-ssub">{_e(sub)}</span>'


def stock_cell_html(cell):
    """One location cell: coloured dot + usable stock, 'min N' under it."""
    if cell is None:
        return '<div class="ml-stc num" role="cell"><span class="ml-sqty">—</span></div>'
    return (f'<div class="ml-stc num" role="cell" title="{_e(cell["location"])} · {_e(cell["label"])}">'
            f'<span class="ml-sqty"><span class="ml-dot {cell["tone"]}"></span>{_e(_fmt_qty(cell["stock"]))}</span>'
            f'<span class="ml-smin">min {_e(_fmt_qty(cell["min"]))}</span></div>')


def stock_row_html(entry, selected=False):
    """One medicine row of the list (pure HTML, escaped): name + 'id · unit', 5 locations, total.
    The click is handled by an invisible button drawn over the row (see _render_stock_list)."""
    cells = "".join(stock_cell_html(c) for c in entry["cells"])
    return (f'<div class="ml-srow{" sel" if selected else ""}" role="row">'
            f'<div class="ml-stc name" role="cell"><span class="ml-sname">{_e(entry["name"])}</span>'
            f'{stock_sub_html(entry)}</div>{cells}'
            f'<div class="ml-stc num total" role="cell">{_e(_fmt_qty(entry["total"]))}</div></div>')


def _location_order(frame):
    """Rows in the order of the reference (D01, D02, D03, D04, PH01), other locations after."""
    order = {loc: i for i, (loc, _) in enumerate(STOCK_LOCATIONS)}
    return frame.assign(_order=frame["id_department"].map(lambda d: order.get(d, len(order))))\
                .sort_values(["_order", "id_department"], kind="stable").drop(columns="_order")


def _lot_view(lot):
    """(text, tone) of a lot's expiry, as in the reference: expired red, near expiry amber."""
    days, status = lot.get("days_remaining"), lot.get("lot_status")
    if _missing(days):
        return "Expiry date unknown", "warn"
    days = int(days)
    if days < 0:
        return f"Expired on {_fr_date(lot.get('expiry_date'))}", "bad"
    return (f"Expires on {_fr_date(lot.get('expiry_date'))} ({days} d)",
            "warn" if status == "Expire bientôt" else "")       # data.py status value (internal)


def stock_detail_html(details, scenario_label):
    """The detail card of one medicine (pure HTML, every value escaped): name · id, description,
    stock per location (D01..PH01) and the lots in FEFO order (only lots with a quantity > 0)."""
    med = details["medication"]
    stock = details["stock_by_location"]
    lots = details["lots"]
    horizon = details.get("planning_horizon_days")
    storage = i18n.storage(med.get("storage"))
    if not storage and not stock.empty and (stock["transfer_rule"] == "chaine_du_froid_obligatoire").any():
        storage = "cold chain 2–8 °C"
    desc = " · ".join(str(p) for p in (i18n.substance(med.get("INN_substance_active")), i18n.form(med.get("forme")),
                                       i18n.dosage(med.get("dosage")), i18n.category(med.get("category")),
                                       storage) if p)
    scen = (f"{_e(horizon)}-day needs, {_e(scenario_label)} scenario" if horizon is not None
            else f"planning horizon not set · {_e(scenario_label)} scenario")

    body = []
    for r in _location_order(stock).to_dict("records") if not stock.empty else []:
        label, tone = stock_state(r.get("alert_types"))
        body.append(
            f'<tr><td class="loc">{_e(_loc_name(r.get("id_department") or r.get("location")))}</td>'
            f'<td class="strong">{_e(_fmt_qty(r.get("non_expired_stock")))}</td>'
            f'<td>{_e(_fmt_qty(r.get("safety_stock")))}</td><td>{_e(_fmt_qty(r.get("min_stock")))}</td>'
            f'<td>{_e(_fmt_qty(r.get("reserved_need")))}</td>'
            f'<td class="surplus">{_e(_fmt_qty(r.get("potential_surplus")))}</td>'
            f'<td class="state"><span class="ml-state-tag {tone}"><span class="ml-dot {tone}"></span>'
            f'{_e(label)}</span></td></tr>')
    table = ('<div class="ml-table-wrap"><table class="ml-stock-table"><thead><tr>'
             '<th class="left">Location</th><th>Stock</th><th>Safety</th><th>Min</th><th>7-day need</th>'
             '<th>Surplus</th><th class="left">State</th></tr></thead><tbody>'
             + ("".join(body) or '<tr><td class="loc" colspan="7">No threshold defined for this medicine.</td></tr>')
             + '</tbody></table></div>')

    in_stock = lots[pd.to_numeric(lots["quantity"], errors="coerce").fillna(0) > 0] if not lots.empty else lots
    cards = []
    for lot in in_stock.to_dict("records"):
        text, tone = _lot_view(lot)
        batch = lot.get("batch_number")
        if _missing(batch) or not str(batch).strip():
            batch = lot.get("id_batch")
        cards.append(f'<div class="ml-lot {tone}"><span class="ml-lot-top"><b>{_e(_loc_name(lot.get("id_department") or lot.get("location")))}</b>'
                     f'<span class="ml-lot-qty">{_e(_fmt_qty(lot.get("quantity")))}</span></span>'
                     f'<span class="ml-lot-batch">{_e(batch)}</span><span class="ml-lot-exp">{_e(text)}</span></div>')
    lots_html = (f'<div class="ml-lots">{"".join(cards)}</div>' if cards else
                 '<span class="ml-note">No lot in stock yet. '
                 'Record a delivery in “Movements”.</span>')

    return ('<section class="ml-stock-detail"><div class="ml-stock-head"><div>'
            f'<div class="ml-stock-name" role="heading" aria-level="2">{_e(_med_name(med.get("nom_reference")))} · {_e(med.get("id_med"))}</div>'
            f'<span class="ml-stock-desc">{_e(desc)}</span></div><span class="ml-note">{scen}</span></div>'
            f'{table}<div class="ml-stock-h3" role="heading" aria-level="3">Lots (FEFO: the lot closest to expiry goes out first)</div>'
            f'{lots_html}</section>')


def _render_stock_list(entries, selected, location_names):
    """The table of the reference: one HTML row per medicine; an invisible full-row button on top
    of each row selects the medicine (navigation only, nothing is written)."""
    with st.container(key="stock-list-rows"):
        st.markdown(stock_head_html(location_names), unsafe_allow_html=True)
        for entry in entries:
            key = _widget_key(entry["id"])
            is_selected = entry["id"] == selected
            with st.container(key=f"stock_rowsel_{key}" if is_selected else f"stock_row_{key}"):
                st.markdown(stock_row_html(entry, is_selected), unsafe_allow_html=True)
                st.button(entry["name"], key=f"stock_pick_{key}", on_click=_select_medication,
                          args=(entry["id"],))


def render_stock(scenario="expected", db_path=DB_PATH):
    """Page Stock: consultation only (search, 'Alerts only', list, detail, FEFO lots)."""
    with st.container(key="stock-list-card"):
        alerts_only = bool(st.session_state.get("stock_alerts_only", False))
        with st.container(key="stock-toolbar"):
            search = st.text_input("Search for a medicine", placeholder="Search for a medicine…",
                                   key="stock_search", label_visibility="collapsed")
            st.button("Alerts only", key="stock_alerts_btn",
                      type="primary" if alerts_only else "secondary", on_click=_toggle_stock_alerts)
            st.button("+ New medicine", key="stock_new_btn", type="primary", on_click=_go, args=("new",))

        # The search runs here, on the English AND the French names (and the id): data.py only
        # knows the French names, so 'paracetamol' would find nothing there. Same rule as
        # data.stock_page_data(): a medicine that matches keeps all its locations.
        result = cache.stock_page_data(search="", alerts_only=False, scenario=scenario, db_path=db_path)
        if not result.get("ok"):
            st.markdown(flash_html({"ok": False, "message": "Unable to load the stock: "
                                    + str(result.get("error") or "unknown error")}), unsafe_allow_html=True)
            return
        selected = selected_medication(result["medications"])
        entries = stock_list_entries(search_rows(result["rows"], search), alerts_only)
        if entries:
            _render_stock_list(entries, selected, result.get("locations") or {})
        else:
            st.markdown('<div class="ml-empty">No medicine matches the criteria.</div>',
                        unsafe_allow_html=True)
        st.markdown('<div class="ml-stock-note">Usable stock = non-expired lots. Green dot OK · amber '
                    'early alert · red shortage. Click a row for the details and to show it '
                    'in the hospital.</div>', unsafe_allow_html=True)

    if selected is None:
        return
    details = cache.medication_stock_details(selected, db_path=db_path, scenario=scenario)
    if not details.get("ok"):
        st.markdown(flash_html({"ok": False, "message": "Unable to load the details: "
                                + str(details.get("error") or "unknown error")}), unsafe_allow_html=True)
        return
    with st.container(key="stock-detail-card"):
        st.markdown(stock_detail_html(details, i18n.scenario(scenario)), unsafe_allow_html=True)


def search_rows(rows, search):
    """Rows of the medicines whose id, French name or English name contains the search text
    (case and accents of the typed text kept as typed; casefold comparison)."""
    term = str(search or "").strip().casefold()
    if not term or rows is None or rows.empty:
        return rows
    names = rows["medication"].astype(str)
    mask = (names.str.casefold().str.contains(term, regex=False, na=False)
            | names.map(_med_name).astype(str).str.casefold().str.contains(term, regex=False, na=False)
            | rows["id_med"].astype(str).str.casefold().str.contains(term, regex=False, na=False))
    return rows[mask]


def render_page_body(page_id, overview=None, info=None, details=None, scenario="expected"):
    """Sections of the selected page, in the same order as the reference.
    Stock: the real Stock page (scenario = the one chosen in the menu, display only, decision D5).
    Home: real data when overview (data.overview_data()) is given; details:
    actions.pending_details() (home only), without it no action button is drawn.
    Other pages keep their empty phase sections."""
    if page_id == "stock":
        render_stock(scenario)
        return
    if page_id == "req":
        render_requests_page()
        return
    if page_id == "moves":
        render_movements_page()
        return
    if page_id == "new":
        render_new_medication_page()
        return
    if page_id == "home" and overview is not None:
        render_home(overview, info, details)
        return
    for title, content, phase in PAGE_SECTIONS[page_id]:
        st.markdown(
            f'<section class="ml-panel"><div class="ml-panel-head">'
            f'<h2 class="ml-h2">{html.escape(title)}</h2>'
            f'<span class="ml-note">phase {phase}</span></div>'
            f'<div class="ml-empty">{html.escape(content)}</div></section>',
            unsafe_allow_html=True,
        )


# ================================================================ Phase 3: menu badges
# Q4: the numbers are drawn by CSS after the native Streamlit buttons (style.nav_badges_css).
# Safe fallback if the CSS selector does not work on a Streamlit version: set this to True
# and the number is written in the button label instead ("Stock · 21").
NAV_BADGES_IN_LABEL = False


def _badge_value(badges, page_id):
    """A positive integer badge for this page, or None (zero, missing or not a number)."""
    value = (badges or {}).get(page_id)
    if isinstance(value, bool) or not isinstance(value, Integral) or value <= 0:
        return None
    return int(value)


def _nav_label(page, badges):
    value = _badge_value(badges, page["id"]) if NAV_BADGES_IN_LABEL else None
    return page["label"] if value is None else f"{page['label']} · {value}"


def menu_badges(overview):
    """Menu badges from overview_data(). Decision Q1: 'Overview' counts the decision
    cards (len(cards)), not the open requests. None when the overview is not available."""
    if not overview or not overview.get("ok"):
        return None
    badges = {k: int(v) for k, v in overview["badges"].items()}
    badges["home"] = len(overview["cards"])
    return badges


def render_nav_badges(badges):
    """Inject the badge CSS. nav_badges_css() only accepts known page ids and positive
    integers, so no text from the database can reach this <style> block."""
    st.markdown(nav_badges_css(badges), unsafe_allow_html=True)


# ================================================================ Phase 3: Vue d'ensemble (HTML builders)
URGENCY_LABELS = i18n.URGENCY_LABELS                 # critical / high / normal / low -> CRITICAL ...
ALERT_COLOURS = ("bad", "warn")                     # the only CSS variants used for alerts
TRANSFER_TAGS = {"chaine_du_froid_obligatoire": "cold chain to confirm",
                 "double_validation_pharmacien": "double validation"}
ARROW_SVG = ('<svg class="ml-card-arrow" width="14" height="14" viewBox="0 0 24 24" fill="none" '
             'stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" '
             'aria-hidden="true"><path d="M4 12h14M13 6l6 6-6 6"></path></svg>')


def _e(value):
    """Escape any value for HTML (None -> '—')."""
    return "—" if value is None else html.escape(str(value))


def _positive_int(text):
    try:
        value = int(text)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def kpi_settings():
    """Real parameters used in the KPI sub-lines, read through data.config_value (read-only).
    A missing or invalid value gives None, and the sub-line then omits the number."""
    return {
        "horizon_days": _positive_int(data.config_value("PLANNING_HORIZON_DAYS")),
        "near_expiry_days": _positive_int(data.config_value("NEAR_EXPIRY_DAYS")),
        "required_level": data.config_value("EARLY_SHORTAGE_LEVEL") or "min_stock",
    }


def kpi_html(kpis, settings):
    """The 4 key figures of the reference (decision Q2). Values come only from kpis;
    a missing value is shown as '—', never as an invented number."""
    settings = settings or {}
    level = ("the safety stock" if settings.get("required_level") == "safety_stock"
             else "the minimum")
    horizon = settings.get("horizon_days")
    near = settings.get("near_expiry_days")
    moved = kpis.get("transferred_units")
    cards = [
        ("bad", kpis.get("shortages"), "Shortages", "stock below the minimum"),
        ("warn", kpis.get("early"), "Early alerts",
         f"below {level} within {horizon} days" if horizon is not None else f"below {level} soon"),
        ("warn", kpis.get("lots"), "Lots to watch",
         f"expired or ≤ {near} days" if near is not None else "expired or expiring soon"),
        ("accent", kpis.get("open_requests"), "Pending requests",
         f"{_e(moved)} units already transferred" if moved is not None else "units transferred: —"),
    ]
    return '<div class="ml-kpis">' + "".join(
        f'<div class="ml-kpi {variant}"><span class="ml-kpi-value">{_e(value)}</span>'
        f'<span class="ml-kpi-label">{label}</span><span class="ml-kpi-sub">{sub}</span></div>'
        for variant, value, label, sub in cards) + "</div>"


def alerts_html(rows):
    """One line per alert, most serious first (rank from data.ALERT_LEVELS, stable order)."""
    if not rows:
        return '<div class="ml-empty">No alert at the moment.</div>'
    lines = []
    for r in sorted(rows, key=lambda r: -r.get("rank", 0)):
        colour = r.get("colour") if r.get("colour") in ALERT_COLOURS else ""
        lines.append(
            f'<div class="ml-alert"><span class="ml-alert-dot {colour}"></span>'
            f'<span class="ml-alert-what"><b>{_e(_med_name(r.get("med")))}</b> · '
            f'{_e(_loc_name(r.get("id_department") or r.get("loc")))}</span>'
            f'<span class="ml-alert-tag {colour}">{_e(alert_label(r))}</span>'
            f'<span class="ml-alert-value">{_e(r.get("value"))}</span></div>')
    return '<div class="ml-alerts">' + "".join(lines) + "</div>"


def alert_label(row):
    """English label of an alert row, from its kind (data.ALERT_LEVELS key). The days of a
    NEAR_EXPIRY alert are read back from data's own label ('Périme dans 12 j')."""
    kind = row.get("kind")
    if kind not in i18n.ALERT_KINDS:
        return i18n.text(row.get("label"))
    days = None
    if kind == "NEAR_EXPIRY":
        found = re.search(r"(-?\d+)", str(row.get("label") or ""))
        days = found.group(1) if found else None
    return i18n.alert_label(kind, days)


def _line_note(line):
    notes = []
    if line.get("risky"):
        notes.append("risky in a busy week")
    if line.get("fallback"):                    # redistribution_agent: central pharmacy only as fallback
        notes.append("fallback: the departments are not enough")
    return " · ".join(notes)


def card_html(card):
    """One decision card, built only from a card of overview_data()["cards"]. Pure HTML:
    the Approuver / Rejeter buttons are native widgets drawn under it by render_card_actions()."""
    urgency = card.get("urgency")
    urg_class = urgency if urgency in URGENCY_LABELS else ""
    tags = []
    if card.get("needs_confirmation"):
        tags.append(TRANSFER_TAGS.get(card.get("transfer_rule"), "confirmation required"))
    meta = f'{_e(card.get("id_request"))} · {_e(card.get("time"))}'
    if card.get("total_cost") is not None:
        meta += f' · total cost {_e(card["total_cost"])}'

    parts = [
        '<article class="ml-card"><div class="ml-card-top">',
        f'<span class="ml-urg {urg_class}">{_e(URGENCY_LABELS.get(urgency, urgency))}</span>',
        f'<span class="ml-card-id">{meta}</span>',
        f'<span class="ml-card-tags">{_e(" · ".join(tags))}</span>' if tags else "",
        "</div>",
        f'<div class="ml-card-title">{_e(card.get("quantity"))} × {_e(_med_name(card.get("med")))} → '
        f'{_e(_loc_name(card.get("destination") or card.get("destination_name")))}</div>',
    ]
    for line in card.get("lines", []):
        note = _line_note(line)
        parts.append(
            f'<div class="ml-card-line">{ARROW_SVG}<b>{_e(_loc_name(line.get("source") or line.get("name")))}</b>'
            f'<span class="ml-card-qty">{_e(line.get("quantity"))} units</span>'
            f'<span class="ml-card-cost">cost {_e(line.get("cost"))}</span>'
            + (f'<span class="ml-card-note">{_e(note)}</span>' if note else "") + "</div>")
    escalation = card.get("escalation")
    if escalation:
        reason = data.RULE_CODES.get(escalation.get("code"), "") if escalation.get("code") else ""
        text = f'{_e(escalation.get("unmet"))}/{_e(escalation.get("need"))} units not covered'
        if reason:
            text += f" · {_e(i18n.text(reason))}"
        parts.append(f'<div class="ml-card-escalation">{text}</div>')
    for explanation in card.get("explanations", []):
        parts.append(f'<div class="ml-card-why">{_e(i18n.text(explanation))}</div>')
    if card.get("rejected"):
        parts.append(f'<div class="ml-card-why">Excluded: '
                     f'{_e(" · ".join(i18n.text(x) for x in card["rejected"]))}</div>')
    parts.append("</article>")
    return "".join(parts)


def empty_cards_html(last_cycle):
    """Empty state of 'To decide now' (decision F1): no invented proposal."""
    if not last_cycle:
        text = "No cycle has been started yet: no proposal."
    else:
        text = f"Last cycle at {_e(str(last_cycle)[11:16])}: no pending proposal."
    return f'<div class="ml-empty">{text}</div>'


def _panel(title, note, body):
    head = f'<h2 class="ml-h2">{title}</h2>' + (f'<span class="ml-note">{note}</span>' if note else "")
    return f'<section class="ml-panel"><div class="ml-panel-head">{head}</div>{body}</section>'


def home_html(overview, info, settings):
    """The whole 'Overview' page as HTML (KPI, decisions, alerts)."""
    if not overview or not overview.get("ok"):
        message = (overview or {}).get("error") or "Data unavailable."
        return _panel("Overview unavailable", "",
                      f'<div class="ml-empty">The agents could not calculate the overview: '
                      f'{_e(i18n.text(message))}</div>')
    cards = overview.get("cards") or []
    last_cycle = (info or {}).get("last_cycle")
    decisions = ('<div class="ml-cards">' + "".join(card_html(c) for c in cards) + "</div>"
                 if cards else empty_cards_html(last_cycle))
    rows, top = overview.get("alerts") or [], overview.get("alerts_top") or []
    alerts_note = f"{len(top)} of {len(rows)}" if len(rows) > len(top) else ""
    return (kpi_html(overview.get("kpis") or {}, settings)
            + _panel("To decide now", "Priority Agent order · plan chosen by the Expiry Agent",
                     decisions)
            + _panel("Alerts", alerts_note, alerts_html(top)))


def render_home(overview, info, details=None):
    """Draw the 'Overview' page. Every dynamic value is escaped in the *_html() builders.
    Without details (phase 3 app.py) the page is exactly home_html(): no action button."""
    if not overview or not overview.get("ok") or details is None:
        settings = kpi_settings() if overview and overview.get("ok") else {}
        st.markdown(home_html(overview, info, settings), unsafe_allow_html=True)
        return
    incomplete = st.session_state.get("cycle_incomplete")
    if incomplete:
        st.markdown(cycle_alert_html(incomplete), unsafe_allow_html=True)
    st.markdown(kpi_html(overview.get("kpis") or {}, kpi_settings()), unsafe_allow_html=True)

    with st.container(key="decide-card"):                # the white card of the reference
        st.markdown('<div class="ml-panel-head"><h2 class="ml-h2">To decide now</h2>'
                    '<span class="ml-note">Priority Agent order · plan chosen by the Expiry Agent</span></div>',
                    unsafe_allow_html=True)
        cards = overview.get("cards") or []
        if not cards:
            st.markdown(empty_cards_html(effective_last_cycle(info)), unsafe_allow_html=True)
        version = view_version()
        for card in cards:
            st.markdown(card_html(card), unsafe_allow_html=True)
            render_card_actions(card, details, version, approvals_blocked=bool(incomplete))

    rows, top = overview.get("alerts") or [], overview.get("alerts_top") or []
    alerts_note = f"{len(top)} of {len(rows)}" if len(rows) > len(top) else ""
    st.markdown(_panel("Alerts", alerts_note, alerts_html(top)), unsafe_allow_html=True)


# ================================================================ Phase 4: pharmacist actions
SPECIAL_CONFIRM = {"chaine_du_froid_obligatoire": "the cold chain",
                   "double_validation_pharmacien": "the double validation"}


CYCLE_PENDING_KEY = "cycle_confirm_pending"   # session data; the button keeps its own key "cycle_confirm"
STALE_MESSAGE = ("Action ignored: the page changed since it was displayed. Nothing was changed. "
                 "Check the refreshed view and try again.")


def view_version():
    """Current page version (0 at the start of a session)."""
    return st.session_state.setdefault("view_version", 0)


def effective_last_cycle(info):
    """Time of the last cycle to show: the most recent of the database value (info["last_cycle"])
    and the cycle run in THIS session (st.session_state["last_cycle_session"], decision P6).
    Both are 'YYYY-MM-DDTHH:MM:SS' texts, so the most recent is the larger one; an older
    database value never hides the session value. None when neither is known."""
    known = [t for t in ((info or {}).get("last_cycle"), st.session_state.get("last_cycle_session"))
             if isinstance(t, str) and t]
    return max(known) if known else None


def card_proposals(card, details):
    """The proposals of a card that may get buttons, in display order: [(line, detail)].
    Returns None, so that NO button is drawn for the card, when the data cannot be trusted:
    - an id_reco appears more than once in the card (overview_data) or in pending_details;
    - the two reads disagree (a proposal in one read only)."""
    shown = [(line, id_reco) for line in card.get("lines", []) for id_reco in line.get("id_recos", [])]
    pending_list = (details or {}).get(card.get("id_request"), [])
    shown_ids = [i for _, i in shown]
    pending_ids = [d.get("id_reco") for d in pending_list]
    if len(shown_ids) != len(set(shown_ids)) or len(pending_ids) != len(set(pending_ids)):
        return None                                      # duplicated id_reco: refuse the whole card
    if set(shown_ids) != set(pending_ids):
        return None                                      # the two reads disagree
    pending = {d["id_reco"]: d for d in pending_list}
    return [(line, pending[i]) for line, i in shown]


def proposal_row_html(line, detail):
    """One proposal: id, source, quantity, batch, expiry, special handling tag (escaped)."""
    tag = ""
    if detail.get("needs_confirmation"):
        tag = (f'<span class="ml-tag-special">'
               f'{_e(TRANSFER_TAGS.get(detail.get("transfer_rule"), "confirmation required"))}</span>')
    return (f'<div class="ml-prop"><span class="ml-prop-id">{_e(detail.get("id_reco"))}</span>'
            f'<span class="ml-prop-what"><b>{_e(_loc_name(line.get("source") or line.get("name")))}</b> · '
            f'{_e(detail.get("quantity"))} units · '
            f'lot {_e(detail.get("id_batch"))} · expires on {_e(detail.get("expiry_date"))}</span>{tag}</div>')


def confirm_label(detail):
    what = SPECIAL_CONFIRM.get(detail.get("transfer_rule"),
                               f"the condition “{detail.get('transfer_rule')}”")
    return f"I confirm {what} for {detail.get('id_reco')} ({detail.get('quantity')} units, lot {detail.get('id_batch')})"


def render_card_actions(card, details, version, approvals_blocked=False):
    """Approve / Reject for each proposal of the card (decision P1), under the card.
    - no button for a card that only has an escalation (decision P4);
    - no button at all when overview and pending_details disagree (stale proposals);
    - special handling: one checkbox per proposal (confirm_<id_reco>); Approuver stays disabled
      until THAT checkbox is ticked;
    - after an interrupted cycle every Approuver is disabled; Rejeter stays possible."""
    if not any(line.get("id_recos") for line in card.get("lines", [])):
        return
    items = card_proposals(card, details)
    with st.container(key=f"card_{card.get('id_request')}"):
        if items is None:
            st.markdown('<div class="ml-stale" role="status">Proposals changed in the meantime: '
                        'refresh the page before deciding.</div>', unsafe_allow_html=True)
            return
        for line, detail in items:
            id_reco = detail["id_reco"]
            st.markdown(proposal_row_html(line, detail), unsafe_allow_html=True)
            confirmed = True
            if detail.get("needs_confirmation"):
                confirmed = st.checkbox(confirm_label(detail), key=f"confirm_{id_reco}") is True
            if approvals_blocked:
                why = "Approvals blocked: the last cycle was interrupted."
            elif not confirmed:
                why = "First tick the confirmation of this proposal."
            else:
                why = "The Stock Agent checks everything again, then moves the stock."
            left, right = st.columns(2, gap="small")
            cost = line.get("cost") if len(line.get("id_recos") or []) == 1 else None
            left.button("Approve" if cost is None else f"Approve · cost {cost}", key=f"approve_{id_reco}",
                        use_container_width=True,
                        disabled=approvals_blocked or not confirmed, help=why,
                        on_click=_dispatch, args=("approve", version, id_reco))
            right.button("Reject", key=f"reject_{id_reco}", use_container_width=True,
                         help="Stock unchanged, the request stays open.",
                         on_click=_dispatch, args=("reject", version, id_reco))


def _cancel_cycle_confirm():
    """'Cancel' under the cycle confirmation: forget the request, nothing is written."""
    st.session_state.pop(CYCLE_PENDING_KEY, None)



def _dispatch(kind, rendered_version, id_reco=None):
    """The ONLY caller of dashboard.actions.
    Refuses stale clicks before any database action.
    Keeps the first result on a true double-click.
    """
    state = st.session_state
    current = state.get("view_version", 0)

    # Refuse an old-page click BEFORE calling dashboard.actions.
    if rendered_version != current:
        last = state.get("flash_last")

        same_action = (
            last is not None
            and last.get("kind") == kind
            and last.get("id_reco") == id_reco
            and last.get("rendered_version") == rendered_version
        )

        if same_action:
            # True double-click: preserve the first result.
            state["flash"] = last
        else:
            # Different action or different proposal: explicit refusal.
            state["flash"] = {
                "ok": False,
                "kind": kind,
                "id_reco": id_reco,
                "rendered_version": rendered_version,
                "warn": False,
                "message": STALE_MESSAGE,
                "hint": None,
            }

        state["view_version"] = current + 1
        return

    try:
        if kind in ("cycle", "cycle_confirmed"):
            result = actions.run_day(
                kind == "cycle_confirmed",
                rendered_version=rendered_version,
                current_version=current,
            )

        elif kind == "approve":
            if state.get("cycle_incomplete"):
                result = {
                    "ok": False,
                    "action": "approve",
                    "id_reco": id_reco,
                    "error": "cycle_incomplete",
                    "message": (
                        "Approval refused: the last cycle was interrupted. "
                        "Rejecting is still possible; starting the day again is your decision."
                    ),
                }
            else:
                confirmed = state.get(f"confirm_{id_reco}") is True
                result = actions.approve_proposal(
                    id_reco,
                    handling_confirmed=confirmed,
                    rendered_version=rendered_version,
                    current_version=current,
                )

        elif kind == "reject":
            result = actions.reject_proposal(
                id_reco,
                rendered_version=rendered_version,
                current_version=current,
            )

        elif kind == "movement":
            form = movement_form(state)
            result = actions.record_movement(
                form["kind"], form["id_med"], form["id_department"], form["quantity"],
                form["batch_number"], form["expiry_date"], form["need_date"], form["reason"],
                rendered_version=rendered_version,
                current_version=current,
            )

        elif kind == "new_med":
            result = actions.add_new_medication(
                new_medication_form(state),
                rendered_version=rendered_version,
                current_version=current,
            )

        else:
            result = {
                "ok": False,
                "action": kind,
                "error": "unknown_action",
                "message": "Unknown action.",
            }

    except Exception as err:
        result = {
            "ok": False,
            "action": kind,
            "id_reco": id_reco,
            "error": type(err).__name__,
            "message": (
                f"Unexpected error ({type(err).__name__}): "
                "the action did not complete."
            ),
        }

    finally:
        state["view_version"] = current + 1
        # The action may have written (completely, partly, or before an interruption or an error):
        # the cached reads are forgotten in every case, the next rerun reads the database again.
        cache.clear_all()

    flash = {
        "ok": bool(result.get("ok")),
        "kind": kind,
        "id_reco": id_reco,
        "rendered_version": rendered_version,
        "warn": bool(result.get("needs_confirmation") or result.get("partial")),
        "message": result.get("message"),
        "hint": result.get("hint"),
    }

    if kind == "new_med":
        state["nm_errors"] = result.get("errors") or []
        if result.get("id_med"):
            state.setdefault("nm_added", []).insert(0, {
                "id_med": result["id_med"], "name": str(state.get("nm_name", "")).strip(),
                "info": "delivery refused" if result.get("partial") else
                        (f"{result.get('delivered')} delivered" if result.get("delivered") else "no delivery")})
            state["stock_selected_medication"] = result["id_med"]
            if result.get("ok") or result.get("partial"):
                _clear_new_medication_form(state)

    # Extra protection if the action layer reports a stale page.
    if result.get("error") == "stale_page":
        last = state.get("flash_last")

        if (
            last is not None
            and last.get("kind") == kind
            and last.get("id_reco") == id_reco
            and last.get("rendered_version") == rendered_version
        ):
            state["flash"] = last
        else:
            state["flash"] = {
                "ok": False,
                "kind": kind,
                "id_reco": id_reco,
                "rendered_version": rendered_version,
                "warn": False,
                "message": STALE_MESSAGE,
                "hint": None,
            }
        return

    if kind in ("cycle", "cycle_confirmed"):
        if result.get("needs_confirmation"):
            state[CYCLE_PENDING_KEY] = {
                "pending": result.get("pending")
            }
        else:
            state.pop(CYCLE_PENDING_KEY, None)

        if result.get("ok"):
            state.pop("cycle_incomplete", None)
            state["last_cycle_session"] = result.get("finished_at")

        elif result.get("interrupted"):
            state["cycle_incomplete"] = {
                "message": result.get("message"),
                "diagnostic": result.get("diagnostic"),
            }

    else:
        # Other actions may change the pending proposals.
        state.pop(CYCLE_PENDING_KEY, None)

        if kind == "approve" and f"confirm_{id_reco}" in state:
            state[f"confirm_{id_reco}"] = False

    state["flash"] = state["flash_last"] = flash



def flash_html(flash):
    """Result of the last action (escaped). ok -> green, confirmation needed -> amber, else red."""
    if not flash:
        return ""
    variant = "ok" if flash.get("ok") else ("warn" if flash.get("warn") else "bad")
    title = {"ok": "Done.", "warn": "Confirmation required.", "bad": "Not done."}[variant]
    role = "status" if variant == "ok" else "alert"
    # The message comes from dashboard.actions / the agents (French): translated for display only;
    # the flash stored in st.session_state keeps the original text.
    hint = f' <span class="ml-note">{_e(i18n.text(flash["hint"]))}</span>' if flash.get("hint") else ""
    return (f'<div class="ml-flash {variant}" role="{role}"><span class="ml-flash-title">{title}</span>'
            f'{_e(i18n.text(flash.get("message")))}{hint}</div>')


def render_flash():
    """Show the last action result once (called by app.py), then forget it."""
    flash = st.session_state.pop("flash", None)
    if flash:
        st.markdown(flash_html(flash), unsafe_allow_html=True)


def cycle_alert_html(incomplete):
    """Persistent alert after an interrupted cycle (escaped facts, never hidden)."""
    d = (incomplete or {}).get("diagnostic") or {}
    facts = ""
    if d:
        facts = (f'<span class="ml-cycle-alert-facts">since {_e(str(d.get("started_at", ""))[11:19])}: '
                 f'{_e(d.get("withdrawn"))} withdrawn · {_e(d.get("created"))} created · '
                 f'{_e(d.get("explained"))} explained · {_e(d.get("escalations"))} escalation(s) · '
                 f'{_e(d.get("pending_now"))} pending</span>')
    return ('<div class="ml-cycle-alert" role="alert"><span class="ml-cycle-alert-title">'
            'Cycle interrupted: approvals blocked</span>'
            f'<span>{_e(i18n.text((incomplete or {}).get("message")))}</span>{facts}'
            '<span>Rejecting is still possible. Starting the day again is your decision.</span></div>')


# ================================================================ PAGE DEMANDES (maquette : 'Toutes les demandes')
REQUEST_STATUS_TONES = {"pending": "warn", "partially_fulfilled": "warn", "fulfilled": "ok", "rejected": "bad"}


def requests_table_html(rows):
    """'All requests' (pure HTML, escaped): request + time, medicine, department, quantity,
    urgency tag, status. Rows come from data.requests_page_data(), already in display order."""
    if not rows:
        return '<div class="ml-empty">No request recorded.</div>'
    body = []
    for r in rows:
        urg = r.get("urgency")
        status = i18n.request_status(r.get("status")) or "—"       # by the status key, not data's label
        tone = REQUEST_STATUS_TONES.get(r.get("status"), "")
        if r.get("escalated"):
            status += " · escalated"
            tone = "bad"
        title = f' title="{_e(i18n.text(r["reason"]))}"' if r.get("reason") else ""
        body.append(
            f'<tr><td class="mono">{_e(r.get("id_request"))} <span class="ml-faint">{_e(r.get("time"))}</span></td>'
            f'<td class="strong">{_e(_med_name(r.get("medication")))}</td>'
            f'<td>{_e(_loc_name(r.get("id_department") or r.get("department")))}</td>'
            f'<td class="num mono">{_e(_fmt_qty(r.get("quantity")))}</td>'
            f'<td><span class="ml-urg {urg if urg in URGENCY_LABELS else ""}">{_e(URGENCY_LABELS.get(urg, urg))}</span></td>'
            f'<td><span class="ml-req-status {tone}"{title}>{_e(status)}</span></td></tr>')
    return ('<div class="ml-table-wrap"><table class="ml-table ml-req-table"><thead><tr>'
            '<th>Request</th><th>Medicine</th><th>Department</th><th class="num">Qty</th><th>Urgency</th>'
            '<th>Status</th></tr></thead><tbody>' + "".join(body) + "</tbody></table></div>")


def render_requests_page(db_path=DB_PATH):
    result = data.requests_page_data(db_path=db_path)
    if not result.get("ok"):
        st.markdown(flash_html({"ok": False, "message": "Unable to read the requests: "
                                + str(result.get("error"))}), unsafe_allow_html=True)
        return
    with st.container(key="req-card"):
        st.markdown(requests_table_html(result["rows"]), unsafe_allow_html=True)


# ================================================================ PAGE MOUVEMENTS (maquette : 'Mouvements de stock')
MOVEMENT_TYPES = {"exit": "Issue (consumption)", "delivery": "Supplier delivery",
                  "discard": "Disposal of expired lots", "plan": "Planned need"}
# Tone of a ledger row, by the movement_type of the database (EXIT, DELIVERY, ...).
MOVEMENT_TONES = {"EXIT": "", "TRANSFER_OUT": "accent", "TRANSFER_IN": "accent", "DELIVERY": "muted",
                  "DISPOSAL": "bad"}
LOCATION_IDS = tuple(loc for loc, _ in STOCK_LOCATIONS)


def _sim_date(db_path=DB_PATH):
    try:
        return date.fromisoformat(data.simulation_date(db_path))
    except (TypeError, ValueError):
        return date.today()


def movement_form(state):
    """The values of the 'Mouvements' form as they are AT CLICK TIME (read from the session)."""
    exp = state.get("mv_exp")
    need = state.get("mv_need_date")
    return {"kind": state.get("mv_type") or "exit", "id_med": state.get("mv_med"),
            "id_department": state.get("mv_loc") or "D01", "quantity": state.get("mv_qty"),
            "batch_number": str(state.get("mv_lot") or "").strip() or state.get("mv_lot_default", ""),
            "expiry_date": exp.isoformat() if isinstance(exp, date) else exp,
            "need_date": need.isoformat() if isinstance(need, date) else need,
            "reason": state.get("mv_reason", "")}


def movement_sentence(kind, med_name, loc_name, stock_row, quantity, expired_units):
    """The grey sentence next to 'Save' (maquette formSentence), from real values."""
    med_name, loc_name = _med_name(med_name), _loc_name(loc_name)
    if kind == "discard":
        return (f"{_fmt_qty(expired_units)} expired units of {med_name} at {loc_name} will be destroyed."
                if expired_units else f"No expired lot of {med_name} at {loc_name}: nothing to destroy.")
    if kind == "delivery":
        return f"{_fmt_qty(quantity)} × {med_name} arrive from the supplier dock to {loc_name}."
    stock = _fmt_qty(stock_row.get("stock")) if stock_row else "—"
    safety = _fmt_qty(stock_row.get("safety")) if stock_row else "—"
    return f"{MOVEMENT_TYPES[kind]} · {med_name} · {loc_name} (stock {stock}, safety {safety})"


def ledger_html(rows):
    if not rows:
        return '<div class="ml-ledger-empty">No movement yet.</div>'
    body = "".join(
        f'<tr><td class="mono muted">{_e(_ledger_time(r["time"]))}</td>'
        f'<td><span class="ml-move-tag {MOVEMENT_TONES.get(r.get("kind"), "")}">'
        f'{_e(i18n.movement(r.get("kind")) if r.get("kind") else r["type"])}</span></td>'
        f'<td class="strong">{_e(_med_name(r["medication"]))}</td><td class="muted">{_e(i18n.route(r["route"]))}</td>'
        f'<td class="num mono strong">{_e(r["quantity"])}</td></tr>' for r in rows)
    return ('<div class="ml-table-wrap ml-ledger"><table class="ml-table ml-ledger-table"><thead><tr><th>Time</th>'
            '<th>Type</th><th>Medicine</th><th>From → to</th><th class="num">Qty</th></tr></thead><tbody>'
            + body + "</tbody></table></div>")


def _ledger_time(value):
    """data.movements_ledger() writes 'J3 10:05' (J = jour): shown as 'D3 10:05' (day 3)."""
    return re.sub(r"^J(\d+) ", r"D\1 ", str(value or ""))


def _label(text):
    st.markdown(f'<div class="ml-form-label">{_e(text)}</div>', unsafe_allow_html=True)


def render_movements_page(db_path=DB_PATH):
    stock = cache.stock_page_data(db_path=db_path)
    if not stock.get("ok"):
        st.markdown(flash_html({"ok": False, "message": "Unable to read the stock: " + str(stock.get("error"))}),
                    unsafe_allow_html=True)
        return
    meds, locations = stock["medications"], stock.get("locations") or {}
    state = st.session_state
    if state.get("mv_med") not in meds:
        state["mv_med"] = next((m for m in ASIDE_MEDICATIONS if m in meds), next(iter(meds), None))
    sim = _sim_date(db_path)
    with st.container(key="mv-card"):
        _label("EVENT")
        kind = st.pills("Event", list(MOVEMENT_TYPES), format_func=MOVEMENT_TYPES.get, default="exit",
                        key="mv_type", label_visibility="collapsed") or "exit"
        st.markdown('<div class="ml-note">Transfer between departments: only through a proposal of the agents, '
                    'approved in “Overview” (every transfer is validated by the pharmacist).</div>',
                    unsafe_allow_html=True)
        _label("MEDICINE")
        id_med = st.pills("Medicine", list(meds), format_func=lambda m: _med_name(meds[m][0]), key="mv_med",
                          label_visibility="collapsed") or state.get("mv_med")
        _label("LOCATION")
        loc = st.pills("Location", list(LOCATION_IDS), format_func=_loc_name, default="D01",
                       key="mv_loc", label_visibility="collapsed") or "D01"
        view = data.hospital_view(stock["rows"], id_med, db_path).get(loc)
        expired = sum(int(b["quantity"]) for b in data.expired_batches(id_med, loc, db_path)) if kind == "discard" else 0
        state["mv_lot_default"] = (f"LOT-{id_med}-{loc}-{data.batch_count(id_med, loc, db_path) + 1}"
                                   if kind == "delivery" else "")
        with st.container(key="mv-row"):
            quantity = None
            if kind != "discard":
                with st.container(key="mv-qty-box"):
                    _label("QUANTITY")
                    quantity = st.number_input("Quantity", min_value=1, step=1, value=5, key="mv_qty",
                                               label_visibility="collapsed")
            if kind == "delivery":
                with st.container(key="mv-lot-box"):
                    _label("LOT")
                    st.text_input("Lot", key="mv_lot", placeholder=state["mv_lot_default"], label_visibility="collapsed")
                with st.container(key="mv-exp-box"):
                    _label("EXPIRY")
                    st.date_input("Expiry", value=sim + timedelta(days=365), key="mv_exp", format="DD/MM/YYYY",
                                  label_visibility="collapsed")
            if kind == "plan":
                with st.container(key="mv-date-box"):
                    _label("NEED DATE")
                    st.date_input("Need date", value=sim, min_value=sim, key="mv_need_date", format="DD/MM/YYYY",
                                  label_visibility="collapsed")
                with st.container(key="mv-reason-box"):
                    _label("REASON")
                    st.text_input("Reason", key="mv_reason", placeholder="e.g. 12 scheduled operations",
                                  label_visibility="collapsed")
            st.markdown(f'<div class="ml-form-sentence">{_e(movement_sentence(kind, meds[id_med][0], loc, view, quantity, expired))}</div>',
                        unsafe_allow_html=True)
            st.button("Save", key="mv_submit", type="primary", on_click=_dispatch,
                      args=("movement", view_version()))
    ledger = data.movements_ledger(db_path=db_path)
    with st.container(key="ledger-card"):
        st.markdown('<div class="ml-section-title">Movement ledger</div>', unsafe_allow_html=True)
        st.markdown(ledger_html(ledger["rows"] if ledger.get("ok") else []), unsafe_allow_html=True)


# ================================================================ PAGE NOUVEAU MÉDICAMENT (maquette : 'Ajouter un médicament au stock')
NM_FIELDS = (("nm_name", "Reference name *", "e.g. Ondansetron"),
             ("nm_inn", "Active substance (INN) *", "e.g. ONDANSETRON"),
             ("nm_forme", "Form *", "e.g. Solution for injection"),
             ("nm_dosage", "Dosage *", "e.g. 4 mg/2 ml"),
             ("nm_cat", "Category", "e.g. Antiemetic"))
NM_DEFAULT_THRESHOLDS = {"PH01": (25, 50, 200)}          # maquette defaultNm(): PH01 25/50/200, others 10/20/100
NM_THRESHOLD_FIELDS = ("safety", "min", "max")


def _nm_default(loc, field):
    return dict(zip(NM_THRESHOLD_FIELDS, NM_DEFAULT_THRESHOLDS.get(loc, (10, 20, 100))))[field]


def new_medication_form(state):
    """The 'Nouveau médicament' form AT CLICK TIME, in the shape actions.add_new_medication expects."""
    exp = state.get("nm_dexp")
    qty = state.get("nm_dqty", 100)
    loc = state.get("nm_dloc") or "PH01"
    return {"nom_reference": state.get("nm_name", ""), "INN_substance_active": state.get("nm_inn", ""),
            "forme": state.get("nm_forme", ""), "dosage": state.get("nm_dosage", ""),
            "categorie": state.get("nm_cat", ""), "unite_stock": state.get("nm_unit") or "boîte",
            "storage": state.get("nm_store") or "ambiante",
            "thresholds": {l: {f: state.get(f"nm_th_{l}_{f}", _nm_default(l, f)) for f in NM_THRESHOLD_FIELDS}
                           for l in LOCATION_IDS},
            "delivery_location": loc, "delivery_quantity": qty,
            "delivery_batch": str(state.get("nm_dlot") or "").strip() or state.get("nm_lot_default", ""),
            "delivery_expiry": exp.isoformat() if isinstance(exp, date) else exp}


def _clear_new_medication_form(state):
    """'Clear' (and after an addition): back to the reference defaults. Called from a callback, so
    widget values may be set here (deleting the keys does not always reset a text field)."""
    state.update({key: "" for key, _label, _ph in NM_FIELDS})
    state["nm_unit"], state["nm_store"], state["nm_dloc"] = "boîte", "ambiante", "PH01"
    state["nm_dqty"], state["nm_dlot"] = 100, ""
    sim = state.get("nm_sim_date")                 # stored by the page: no database read in a callback
    if isinstance(sim, date):
        state["nm_dexp"] = sim + timedelta(days=365)
    else:
        state.pop("nm_dexp", None)
    for loc in LOCATION_IDS:
        for field in NM_THRESHOLD_FIELDS:
            state[f"nm_th_{loc}_{field}"] = _nm_default(loc, field)


def _reset_new_medication():
    _clear_new_medication_form(st.session_state)
    st.session_state["nm_errors"] = []


def render_new_medication_page(db_path=DB_PATH):
    state = st.session_state
    try:
        next_id = data.next_medication_id(db_path)
        locations = data._names(db_path)[1]
    except Exception as err:                    # unreadable database: message, no form
        st.markdown(flash_html({"ok": False, "message": f"Database unreadable ({type(err).__name__})."}),
                    unsafe_allow_html=True)
        return
    sim = _sim_date(db_path)
    state["nm_sim_date"] = sim
    with st.container(key="nm-card"):
        st.markdown(f'<div class="ml-section-head"><div class="ml-section-title">1 · Medicine record</div>'
                    f'<span class="ml-mono-note">assigned id: {_e(next_id)}</span></div>',
                    unsafe_allow_html=True)
        with st.container(key="nm-fields"):
            for key, label, placeholder in NM_FIELDS:
                st.text_input(label, key=key, placeholder=placeholder)
        with st.container(key="nm-choices"):
            with st.container(key="nm-unit-box"):
                # Values stay the French units of the database ('boîte'); only the label is English.
                st.pills("Stock unit", list(actions.UNITS), default="boîte", key="nm_unit", format_func=i18n.unit)
            with st.container(key="nm-store-box"):
                st.pills("Storage and transfer", list(actions.STORAGE_CHOICES), default="ambiante",
                         format_func=lambda k: i18n.storage_choice(k, actions.STORAGE_CHOICES[k]["label"]),
                         key="nm_store")

        st.markdown('<div class="ml-section-title">2 · Thresholds for the 5 locations</div>'
                    '<div class="ml-section-sub">Required everywhere, with safety ≤ min ≤ max (same rule as '
                    '<span class="ml-mono">add_medication()</span>).</div>', unsafe_allow_html=True)
        with st.container(key="nm-th"):
            head = st.columns([1.6, 1, 1, 1], gap="small")
            for col, text in zip(head, ("Location", "Safety", "Minimum", "Maximum")):
                col.markdown(f'<div class="ml-th">{text}</div>', unsafe_allow_html=True)
            for loc in LOCATION_IDS:
                with st.container(key=f"nm-th-row-{loc}"):
                    cols = st.columns([1.6, 1, 1, 1], gap="small", vertical_alignment="center")
                    cols[0].markdown(f'<div class="ml-th-loc">{_e(_loc_name(loc))}</div>', unsafe_allow_html=True)
                    for col, field, label in zip(cols[1:], NM_THRESHOLD_FIELDS, ("Safety", "Minimum", "Maximum")):
                        col.number_input(f"{label} {_loc_name(loc)}", min_value=0, step=1,
                                         value=_nm_default(loc, field), key=f"nm_th_{loc}_{field}",
                                         label_visibility="collapsed")

        st.markdown('<div class="ml-section-title">3 · First delivery (optional)</div>'
                    '<div class="ml-section-sub">The lot is recorded at the chosen location '
                    '(<span class="ml-mono">receive_delivery()</span>).</div>', unsafe_allow_html=True)
        loc = st.pills("Delivery location", list(LOCATION_IDS), default="PH01", key="nm_dloc",
                       format_func=_loc_name, label_visibility="collapsed") or "PH01"
        state["nm_lot_default"] = f"LOT-{next_id}-{loc}-1"
        with st.container(key="nm-delivery"):
            st.number_input("Quantity (0 = no delivery)", min_value=0, step=1, value=100, key="nm_dqty")
            st.text_input("Lot number", key="nm_dlot", placeholder=state["nm_lot_default"])
            st.date_input("Expiry date", value=sim + timedelta(days=365), key="nm_dexp", format="DD/MM/YYYY")
        errors = state.get("nm_errors") or []
        if errors:
            st.markdown('<ul class="ml-errors">' + "".join(f"<li>{_e(i18n.text(x))}</li>" for x in errors) + "</ul>",
                        unsafe_allow_html=True)
        with st.container(key="nm-actions"):
            st.button("Clear", key="nm_reset", on_click=_reset_new_medication)
            st.button("Add to stock", key="nm_submit", type="primary", on_click=_dispatch,
                      args=("new_med", view_version()))
    added = state.get("nm_added") or []
    if added:
        with st.container(key="nm-added"):
            st.markdown('<div class="ml-section-title small">Added during this session</div>' + "".join(
                f'<div class="ml-added"><b>{_e(a["id_med"])} · {_e(_med_name(a["name"]))}</b><span>{_e(a["info"])}</span></div>'
                for a in added), unsafe_allow_html=True)


# ---------------------------------------------------------------- right column (maquette : 'Hôpital en direct')
MESSAGE_AVATARS = {"St": "#0d8a7c", "Fc": "#5b7fa6", "Pr": "#7a6aa8", "Pl": "#a87700", "Rd": "#3f8f7f",
                   "Ex": "#9a6b4f", "Co": "#14262e", "Ph": "#11845b", "Fo": "#5f7179", "Sy": "#8a9ba3"}
MESSAGE_TONES = ("info", "ok", "warn", "bad")


def messages_html(rows):
    """'Agent messages': the latest history events (data.agent_messages), escaped and shown in
    English (sender, tag and the agents' own text, translated pattern by pattern)."""
    if not rows:
        return '<div class="ml-empty">No message yet.</div>'
    items = []
    for m in rows:
        tone = m["tone"] if m["tone"] in MESSAGE_TONES else "info"
        items.append(
            f'<li class="ml-msg"><span class="ml-msg-av" style="background:{MESSAGE_AVATARS.get(m["ini"], "#8a9ba3")}">'
            f'{_e(m["ini"])}</span><div class="ml-msg-body {tone}"><div class="ml-msg-head"><b>{_e(i18n.sender(m["who"]))}</b>'
            f'<span class="ml-msg-tag {tone}">{_e(i18n.message_tag(m["tag"]))}</span><span class="ml-msg-time">{_e(m["time"])}</span></div>'
            f'<div class="ml-msg-text">{_e(i18n.text(m["text"]))}</div></div></li>')
    return '<ol class="ml-msgs" aria-live="polite">' + "".join(items) + "</ol>"


def agents_caption(last_cycle):
    """Caption of the seven agents: the real last cycle, never an invented activity."""
    if not last_cycle:
        return "Waiting: no cycle has been started yet."
    return f"Last cycle of the agents at {str(last_cycle)[11:16]}. The pharmacist decides on every transfer."

def _hospital_and_chips(db_path=DB_PATH):
    """The hospital and the medicine chips (stock read through the cache: no agent calculation
    as long as the database has not changed). Names and locations are shown in English."""

    stock = cache.stock_page_data(db_path=db_path)

    selected = None
    if stock.get("ok"):
        selected = selected_medication(stock["medications"])

    view = (
        data.hospital_view(stock["rows"], selected, db_path)
        if stock.get("ok") and selected
        else {}
    )
    view = hospital_view_en(view)

    name = _med_name(stock["medications"][selected][0]) if selected else ""

    with st.container(key="hosp-card"):
        st.markdown(
            '<section class="ml-hosp">'
            '<div class="ml-hosp-hud">'
            '<span class="ml-pill">Live hospital</span>'
            '<span class="ml-pill muted">no transfer in progress</span>'
            '</div>'
            '<div class="ml-hosp-scroll">'
            + hospital.hospital_svg(view, stock_state, name)
            + '</div></section>',
            unsafe_allow_html=True,
        )

        render_medication_chips(stock=stock)


def hospital_view_en(view):
    """data.hospital_view() with the location name and the unit in English (display copy:
    the stock figures and the alert kinds are unchanged)."""
    return {loc: {**v, "location": _loc_name(loc), "unit": i18n.unit(v.get("unit"))}
            for loc, v in (view or {}).items()}


# Independent fragment: a click on a medicine reruns only the hospital and its chips.
# Created by st.fragment(...) and not by the decorator, so that the plain function stays
# available (Stock page and tests, where Streamlit is replaced by a stand-in without fragment).
_render_hospital_and_chips = (st.fragment(_hospital_and_chips) if hasattr(st, "fragment")
                              else _hospital_and_chips)


def render_aside(db_path=DB_PATH):
    """Right column: hospital, medicine chips, agents and messages."""

    # Hospital and medicines: independent fragment, EXCEPT on the Stock page. There the chosen
    # medicine is also the detail card and the row of the main column: a fragment would rerun
    # only the hospital and the detail would stay on the old medicine (problem reproduced).
    if hasattr(st, "fragment") and st.session_state.get("page") != "stock":
        _render_hospital_and_chips(db_path)
    else:
        _hospital_and_chips(db_path)

    # Agents
    last = data.last_cycle_time(db_path)
    state = "done" if last else ""

    badges = "".join(
        f'<div class="ml-agent" title="{html.escape(a["does"])}">'
        f'<span class="ml-agent-badge {state}">'
        f'{html.escape(a["ini"])}'
        f'</span>'
        f'<span class="ml-agent-name">'
        f'{html.escape(a["name"])}'
        f'</span>'
        f'</div>'
        for a in AGENTS
    )

    st.markdown(
        f'<section class="ml-agents-panel">'
        f'<div class="ml-agents">{badges}</div>'
        f'<div class="ml-caption">'
        f'{_e(agents_caption(last))}'
        f'</div>'
        f'</section>',
        unsafe_allow_html=True,
    )

    # Agent messages
    messages = data.agent_messages(db_path=db_path)

    st.markdown(
        '<section class="ml-messages">'
        '<div class="ml-section-title small">'
        'Agent messages'
        '</div>'
        + messages_html(
            messages["rows"] if messages.get("ok") else []
        )
        + '</section>',
        unsafe_allow_html=True,
    )


def render_medication_chips(db_path=DB_PATH, stock=None):
    """The six reference medicines as pills under the hospital (ids in ASIDE_MEDICATIONS, real
    names from the database). A click selects the medicine shown in the hospital and in Stock;
    drawing them never changes the selection."""
    result = stock if stock is not None else cache.stock_page_data(db_path=db_path)
    if not result.get("ok"):
        st.markdown('<div class="ml-note">Medicine list unavailable.</div>', unsafe_allow_html=True)
        return
    medications = result["medications"]
    shown = [m for m in ASIDE_MEDICATIONS if m in medications]
    if not shown:
        st.markdown('<div class="ml-note">No medicine available.</div>', unsafe_allow_html=True)
        return
    selected = selected_medication(medications)
    if selected not in shown:          # a medicine chosen in Stock or just added: visible too (reference)
        shown.append(selected)
    with st.container(key="aside-med-chips"):
        for id_med in shown:
            st.button(_med_name(medications[id_med][0]), key=f"aside_med_{_widget_key(id_med)}",
                      type="primary" if id_med == selected else "secondary",
                      on_click=_select_medication, args=(id_med,))


# ---------------------------------------------------------------- database error
def render_database_error(db_status):
    """Shown instead of the dashboard when the database is missing or incomplete."""
    st.error("The database is not available. The dashboard did not connect to anything.")
    st.markdown(f'<div class="ml-flash bad" role="alert"><span class="ml-flash-title">Expected path:</span>'
                f'<span class="ml-mono">{_e(db_status.get("path"))}</span><br>{_e(i18n.text(db_status.get("message")))}</div>'
                '<div class="ml-flash warn" role="status">The dashboard never creates or resets '
                'the database itself. Run the command above in the terminal, then reload the page.</div>',
                unsafe_allow_html=True)