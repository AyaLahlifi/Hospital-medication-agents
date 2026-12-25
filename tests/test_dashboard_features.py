"""Tests of the 24/12 features: agent messages by agent and simulated day, readable messages,
Next day, Reset view, restock requests, transfers on the hospital, notifications,
impact preview, expiry line of the Stock detail, global search, scenario cache, login
checks and roles.

Safety: every database is TEMPORARY (seeded in tmp_path); the autouse guard imported from
test_dashboard_zones refuses the real db/hospital.db and any real run_cycle() unless a test
explicitly runs the coordinator on its own temporary copy through the un-guarded reference.
"""
import contextlib
import io
import re
import sqlite3
from pathlib import Path

import pytest

from test_dashboard_zones import FakeStreamlit, real_db_guard  # noqa: F401  (autouse guard)
from test_dashboard_pages import PageFake
from agents import coordinator, stock_agent
from agents.stock_agent import seed_database
from dashboard import actions, cache, data, hospital, insights, live, portal, security, style, timeline, zones

REAL_RUN_CYCLE = coordinator.run_cycle          # captured before the guard replaces it
V = {"rendered_version": 0, "current_version": 0}


def _seed(path):
    with contextlib.redirect_stdout(io.StringIO()):
        seed_database(reset=True, db_path=path)
    return path


@pytest.fixture()
def db(tmp_path):
    return _seed(tmp_path / "hospital_test.db")


@pytest.fixture()
def busy_db(tmp_path):
    """A temporary database with one real cycle, one approval, one rejection, movements,
    a registered and a refused request, then one day forward and a second cycle."""
    path = _seed(tmp_path / "busy.db")
    with contextlib.redirect_stdout(io.StringIO()):
        REAL_RUN_CYCLE(db_path=path)
        props = coordinator.pending_proposals(path)
        ok = [i for i, r in zip(props.id_reco, props.transfer_rule) if r == "autorise"]
        coordinator.approve(ok[0], db_path=path)
        coordinator.reject(ok[1], "Rejetée par le pharmacien (tableau de bord).", db_path=path)
        stock_agent.record_exit("M001", "D01", 2, db_path=path)
        stock_agent.receive_delivery("M001", "PH01", "L-TEST", 10, "2028-01-01", db_path=path)
        stock_agent.add_planned_need("M002", "D02", 5, "2026-10-14", "Bloc programmé", db_path=path)
        stock_agent.register_request("M003", "D04", 7, "high", db_path=path)
        stock_agent.register_request("M003", "D04", -1, "high", db_path=path)
        stock_agent.advance_day(1, db_path=path)
        REAL_RUN_CYCLE(db_path=path)
    return path


def _dump(path):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


class RichFake(PageFake):
    """PageFake + the widgets of the new panels."""
    def selectbox(self, label, options, key=None, **kwargs):
        self.calls.append(("selectbox", key, list(options)))
        return self.session_state.get(key)

    def download_button(self, label, data, file_name=None, key=None, **kwargs):
        self.calls.append(("download", key, file_name, data))
        return False

    def fragment(self, function):
        return function

    def downloads(self):
        return {c[1]: (c[2], c[3]) for c in self.calls if c[0] == "download"}


@pytest.fixture()
def st(monkeypatch):
    fake = RichFake()
    monkeypatch.setattr(zones, "st", fake)
    return fake


# ================================================================ timeline: days, agents, readable cards
def test_every_event_type_becomes_a_readable_card(busy_db):
    tl = timeline.events(busy_db)
    assert tl["ok"] and [d for _, d in tl["days"]] == ["2026-10-11", "2026-10-12"]
    meds, locs = timeline.names(busy_db)
    cards = [timeline.card(e, meds, locs, timeline.recommendation_statuses(busy_db)) for e in tl["events"]]
    kinds = {e["event_type"] for e in tl["events"]}
    assert {"RECOMMENDATION_EXPLAINED", "ESCALATION", "CANDIDATES_REJECTED", "TRANSFER_APPROVED",
            "TRANSFER_REJECTED", "STOCK_EXIT", "DELIVERY_RECEIVED", "NEED_PLANNED", "REQUEST_REGISTERED",
            "REQUEST_REJECTED", "CLOCK_ADVANCED", "FORECAST_UPDATED", "RECOMMENDATION_CREATED"} <= kinds
    for e, c in zip(tl["events"], cards):
        assert c["title"] and c["summary"] and c["agent"]
        if e["event_type"] != "HISTORY_SIMULATED":
            assert c["summary"] != c["original"] or e["event_type"] not in timeline._PARSERS, e
    explained = next(c for e, c in zip(tl["events"], cards) if e["event_type"] == "RECOMMENDATION_EXPLAINED")
    heads = [h for h, _ in explained["sections"]]
    assert heads[:2] == ["Decision", "Checks passed"] and "Plan chosen by the Expiry Agent" in heads
    assert {"Co", "Pr", "Ex", "Rd"} <= explained["agents"]
    assert explained["original"].startswith("R0")          # the agent text is kept (translated)


def test_events_get_the_simulated_day_from_the_clock_events(busy_db):
    tl = timeline.events(busy_db)
    clock = next(i for i, e in enumerate(tl["events"]) if e["event_type"] == "CLOCK_ADVANCED")
    assert {e["day"] for e in tl["events"][:clock]} == {1}
    assert {e["day"] for e in tl["events"][clock:]} == {2}
    assert tl["current_date"] == "2026-10-12"


def test_filter_by_agent_and_day(busy_db):
    tl, cards = zones.message_cards(busy_db)
    day1 = timeline.filter_events(cards, "all", "2026-10-11")
    day2 = timeline.filter_events(cards, "all", "2026-10-12")
    assert day1 and day2 and len(day1) + len(day2) == len(cards)
    for ini in timeline.AGENT_ORDER:
        mine = timeline.filter_events(day1, ini)
        assert all(ini in c["agents"] for c in mine)
    assert timeline.filter_events(day1, "Fc") and all(c["ini"] == "Fc" for c in timeline.filter_events(day1, "Fc"))
    assert timeline.filter_events(day1, "Ex")                # the Expiry Agent's plans, reported by the Coordinator
    withdrawn = [c for c in day2 if c["tag"] == "Withdrawn"]
    assert withdrawn and all(c["ini"] == "Co" for c in withdrawn)   # not attributed to the pharmacist


def test_own_request_exclusion_is_explained_with_the_request(busy_db):
    tl, cards = zones.message_cards(busy_db)
    own = [c for c in cards if c["event_type"] == "CANDIDATES_REJECTED" and c["refs"].get("id_request") == "R001"][0]
    text = " ".join(" ".join(lines) for _, lines in own["sections"])
    assert "General Medicine is not used as a sender: it has its own open request (R007) for Paracetamol" in text


def test_decision_card_explains_checks_risk_plan_and_own_request():
    expl = ("R001 (critical, ordre 1) : 15 u. de M001, lot B0002 (péremption 2027-06-30, J-262), D02 -> D01. "
            "Contraintes vérifiées : lot non périmé, quantité du lot, surplus de la source (20 u.), quantité "
            "restante de la demande. RISQUE : Sûr en scénario expected (surplus 20) mais pas en demande forte "
            "(surplus 0) ; politique : flag. Plan retenu par recherche gloutonne (15u B0002 D02→D01 (J-262)). "
            "Critères (ordre §5.2) : 1) 15/15 u. fournies, 0 non couvertes ; 2) 0 u. proches de la péremption "
            "utilisées ; 3) 1 transfert(s) ; 4) coût 4 MAD. Identique à la stratégie de référence.")
    card = {"id_request": "R001", "urgency": "critical", "time": "09:00", "id_med": "M001", "med": "Paracétamol",
            "destination": "D01", "quantity": 15, "lines": [], "explanations": [expl],
            "rejected": ["Médecine générale (a sa propre demande)", "Chirurgie (pas de surplus)"], "escalation": None}
    out = zones.card_html(card, {("M001", "D04"): ["R007"]})
    for words in ("Checks passed", "Risks and warnings", "Busy week: not safe", "Plan chosen by the Expiry Agent",
                  "Agent record", "General Medicine is not used as a sender: it has its own open request (R007) for "
                  "Paracetamol", "Not used as senders: Surgery (no surplus)"):
        assert words in out, words
    assert "§" not in out.split("Agent record")[0]                 # spec codes only in the original record


def test_plain_uses_the_same_formatter(busy_db):
    rows = data.agent_messages(limit=200, db_path=busy_db)["rows"]
    titles = {r["plain"][0] for r in rows}
    assert "Transfer approved" in titles and "Not covered inside the hospital" in titles


def test_messages_panel_buttons_filter_and_follow_the_day(st, busy_db):
    zones.render_agent_messages(busy_db)
    keys = st.buttons()
    assert {"agent_all", *(f"agent_{i}" for i in timeline.AGENT_ORDER)} <= set(keys)
    assert keys["agent_all"]["type"] == "primary"
    assert "Day 2" in st.html() and "today" in st.html()
    st.click("agent_Rd")
    assert st.session_state["msg_agent"] == "Rd"
    st.clear()
    zones.render_agent_messages(busy_db)
    assert st.buttons()["agent_Rd"]["type"] == "primary" and st.buttons()["agent_all"]["type"] == "secondary"
    assert "Redistribution Agent" in st.html()
    st.click("msg_prev")                                     # back to day 1
    st.clear()
    zones.render_agent_messages(busy_db)
    assert "Day 1" in st.html() and "Senders excluded" in st.html()
    st.click("agent_all")
    assert st.session_state["msg_agent"] == "all"


def test_message_cards_escape_everything():
    evil = '<img src=x onerror=alert(1)>'
    out = zones.message_card_html({"ini": evil, "agent": evil, "tag": evil, "tone": "evil", "time": evil,
                                   "title": evil, "summary": evil, "facts": [(evil, evil)],
                                   "sections": [(evil, [evil])], "original": evil + "x"})
    assert "<img" not in out and "&lt;img" in out


# ================================================================ Next day and Reset view
def test_next_day_moves_the_date_once_and_needs_matching_versions(db):
    before = data.simulation_date(db)
    stale = actions.next_day(db_path=db, rendered_version=1, current_version=2)
    assert stale["ok"] is False and data.simulation_date(db) == before
    done = actions.next_day(db_path=db, **V)
    assert done["ok"] and done["new_date"] == "2026-10-12" and data.simulation_date(db) == "2026-10-12"
    assert data.last_cycle_time(db) is None                  # no agent run unless asked


def test_next_day_never_runs_the_agents_by_itself(st, db, monkeypatch):
    called = []
    monkeypatch.setattr(actions, "run_day", lambda *a, **k: called.append(1) or {"ok": True})
    monkeypatch.setattr(actions, "next_day", lambda run_agents=False, **k: {"ok": True, "message": "x",
                                                                            "run": run_agents})
    zones.view_version()
    zones._ask_next_day()
    zones._dispatch("next_day", 0)
    assert called == [] and zones.NEXT_DAY_KEY not in st.session_state


def test_reset_view_clears_interface_state_only(st, db, monkeypatch):
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: pytest.fail("Reset view must not open a database"))
    st.session_state.update({"user": {"name": "a", "role": "admin"}, "view_version": 7, "msg_agent": "Rd",
                             "stock_search": "para", "quick_view": "M001", "page": "stock", "restock_open": True,
                             "confirm_REC001": True, "mv_med": "M003", "scenario_view": "Busy"})
    zones._reset_view()
    assert st.session_state["user"] == {"name": "a", "role": "admin"} and st.session_state["view_version"] == 7
    for key in ("msg_agent", "stock_search", "quick_view", "restock_open", "confirm_REC001", "mv_med", "scenario_view"):
        assert key not in st.session_state
    assert st.session_state["page"] == "home" and "database was not changed" in st.session_state["flash"]["message"]


def test_sidebar_has_next_day_with_confirmation_and_reset_view(st, db):
    info = data.sidebar_info(db)
    zones.render_sidebar("home", info, None, actions_enabled=True)
    buttons = st.buttons()
    assert buttons["btn_next"]["disabled"] is False and buttons["btn_reset"]["on_click"] is zones._reset_view
    assert "Restart" not in str(buttons) and "phase" not in st.html().lower()
    st.click("btn_next")
    st.clear()
    zones.render_sidebar("home", info, None, actions_enabled=True)
    assert "next_day_ok" in st.buttons() and st.buttons()["btn_next"]["disabled"] is True
    assert "Move to Day 2" in st.html()


# ================================================================ restock requests
def test_submit_request_registers_a_pending_request_without_touching_stock(db):
    stock_before = _dump(db)["stock_batch"]
    result = actions.submit_request("M008", "D03", 12, "critical", db_path=db, **V)
    assert result["ok"] and result["id_request"] == "R019"
    with contextlib.closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT quantity, urgency, status FROM request WHERE id_request='R019'").fetchone() \
            == (12, "critical", "pending")
    assert _dump(db)["stock_batch"] == stock_before


@pytest.mark.parametrize("qty, urgency", [(0, "high"), (-3, "high"), ("x", "high"), (5, "urgent")])
def test_invalid_restock_requests_are_refused_before_the_agent(db, qty, urgency):
    before = _dump(db)
    result = actions.submit_request("M008", "D03", qty, urgency, db_path=db, **V)
    assert result["ok"] is False and _dump(db) == before


def test_unknown_medicine_is_refused_by_the_stock_agent(db):
    result = actions.submit_request("M999", "D03", 5, "high", db_path=db, **V)
    assert result["ok"] is False and "M999" in result["message"]


def test_restock_form_dispatches_internal_ids(st, db, monkeypatch):
    seen = []
    monkeypatch.setattr(actions, "submit_request", lambda *a, **k: seen.append(a) or {"ok": True, "id_request": "R019",
                                                                                      "message": "ok"})
    zones.view_version()
    zones.open_restock("M008", "D03", 6, "critical")
    assert st.session_state["page"] == "req" and st.session_state["restock_open"] is True
    zones._dispatch("request", 0)
    assert seen == [("M008", "D03", 6, "critical")] and st.session_state["restock_last"] == "R019"


def test_restock_needs_use_real_figures(busy_db):
    stock = data.stock_page_data(db_path=busy_db)
    reqs = data.requests_page_data(db_path=busy_db)["rows"]
    needs = insights.restock_needs(stock["rows"], reqs, insights.last_escalations(busy_db))
    assert needs["uncovered"] and all(u["unmet"] > 0 for u in needs["uncovered"])
    for s in needs["shortages"]:
        assert s["gap"] == s["min"] - s["stock"] > 0


def test_requests_page_restock_panel_draws_without_writing(st, busy_db, monkeypatch):
    for name in ("submit_request", "run_day", "next_day", "approve_proposal"):
        monkeypatch.setattr(actions, name, lambda *a, **k: pytest.fail("drawing must not write"))
    monkeypatch.setattr(data, "DB_PATH", busy_db)
    before = _dump(busy_db)
    st.session_state["restock_open"] = True
    zones.render_requests_page(db_path=busy_db)
    html = st.html()
    assert "Not covered by the last agent run" in html and "Below the minimum stock" in html
    assert st.buttons()["rq_submit"]["disabled"] is True                 # nothing chosen yet
    assert _dump(busy_db) == before


# ================================================================ transfers, notifications, impact
def test_transfers_are_real_pending_and_approved_only(busy_db):
    xfers = insights.transfers(busy_db)
    with contextlib.closing(sqlite3.connect(busy_db)) as conn:
        proposed = conn.execute("SELECT COUNT(*) FROM recommendation WHERE status='proposed'").fetchone()[0]
        approved = conn.execute("SELECT COUNT(*) FROM recommendation WHERE status='approved'").fetchone()[0]
    assert len(xfers["pending"]) == proposed and len(xfers["completed"]) == approved
    text, tone, pending, done = zones.transfer_status(xfers, "2026-10-12")
    assert "awaiting approval" in text and done == []             # the approval was on day 1


def test_empty_hospital_says_so(db):
    xfers = insights.transfers(db)
    text, tone, pending, done = zones.transfer_status(xfers, data.simulation_date(db))
    assert text == "No transfer pending or completed today" and pending == [] and done == []


# ================================================================ live hospital: no route lines, robot walks
MOVE = ("D02", "D01", 15, "Paracetamol")


def test_live_hospital_draws_no_route_lines(st, busy_db):
    for name in ("routes_svg", "route_plan", "with_routes", "route_legend_html", "MAX_ROUTES"):
        assert not hasattr(zones, name), name
    assert insights.transfers(busy_db)["pending"]                 # there ARE transfers to show
    zones._hospital_and_chips(busy_db)
    zones._hospital_dialog_body(busy_db)
    html = st.html()
    assert html.count("ml-hosp-svg") == 2 and "<polyline" not in html and "ml-route" not in html
    assert "routes drawn" not in html and "amber dashed" not in html
    assert "Awaiting approval" in html                            # the transfers stay listed


def test_an_approved_walk_waits_until_the_live_hospital_is_opened():
    queue = live.queue_walk({}, "REC001", [MOVE])
    for later in (0, 60, 3600):                                   # however long the pharmacist waits
        assert live.courier_svg(queue, now=1000 + later) == ""
    assert queue["REC001"]["start"] is None and live.waiting(queue) == ["REC001"]
    svg = live.courier_svg(queue, now=5000, play=True)            # the Live hospital view is opened
    assert queue["REC001"]["start"] == 5000 and svg.count('class="ml-courier"') == 1
    assert "linear 0.00s both" in svg and "15 × Paracetamol" in svg and live.waiting(queue) == []


def test_the_walk_follows_the_real_path_and_is_never_replayed():
    queue = live.queue_walk({}, "REC001", [MOVE])
    svg = live.courier_svg(queue, now=0, play=True)
    pts = live.route("D02", "D01")
    assert 'data-route="D02-D01"' in svg
    assert f"0.0%{{transform:translate({pts[0][0]:.1f}px,{pts[0][1]:.1f}px)}}" in svg    # inside Surgery
    assert f"100.0%{{transform:translate({pts[-1][0]:.1f}px,{pts[-1][1]:.1f}px)}}" in svg  # inside Emergency
    assert "linear -4.50s both" in live.courier_svg(queue, now=4.5)    # a rerun resumes, no restart
    assert live.courier_svg(queue, now=live.SECONDS + live.FADE, play=True) == "" and queue == {}
    assert live.courier_svg(queue, now=500, play=True) == ""            # finished: never played again


def test_several_walks_play_one_by_one_in_approval_order():
    queue = {}
    live.queue_walk(queue, "REC002", [("PH01", "D04", 10, "Paracetamol")])
    live.queue_walk(queue, "REC001", [("D02", "D01", 15, "Paracetamol"), ("D03", "D01", 5, "Paracetamol")])
    live.queue_walk(queue, "REC002", [("D01", "D02", 99, "X")])         # same approval: one walk only
    svg = live.courier_svg(queue, now=0, play=True)
    assert list(queue) == ["REC002", "REC001"] and queue["REC002"]["moves"] == [("PH01", "D04", 10, "Paracetamol")]
    assert re.findall(r'data-route="([^"]+)"', svg) == ["PH01-D04", "D02-D01", "D03-D01"]
    delays = [float(d) for d in re.findall(r"mlShow \.01s linear (-?[\d.]+)s", svg)]
    assert delays == [0.0, live.STEP, 2 * live.STEP]
    assert all(b - a >= live.SECONDS for a, b in zip(delays, delays[1:]))   # never two robots at once
    live.queue_walk(queue, "REC003", [MOVE])                    # approved while the others play
    live.courier_svg(queue, now=1, play=True)
    assert queue["REC003"]["start"] == 3 * live.STEP            # after the last one, not on top of it


def test_approve_moves_the_stock_once_and_the_robot_waits_for_the_live_hospital(st, db, monkeypatch):
    with contextlib.redirect_stdout(io.StringIO()):
        REAL_RUN_CYCLE(db_path=db)
    props = coordinator.pending_proposals(db)
    reco = [i for i, r in zip(props.id_reco, props.transfer_rule) if r == "autorise"][0]
    calls, real = [], actions.approve_proposal
    monkeypatch.setattr(actions, "approve_proposal",
                        lambda *a, **k: calls.append(a) or real(*a, **{**k, "db_path": db}))   # temporary db
    monkeypatch.setattr(security, "log", lambda *a, **k: None)
    zones.view_version()
    zones._dispatch("approve", 0, reco)
    zones._dispatch("approve", 0, reco)                         # double click: refused before the agent
    assert len(calls) == 1 and st.session_state["flash"]["ok"], st.session_state["flash"]
    with contextlib.closing(sqlite3.connect(db)) as conn:
        outs = conn.execute("SELECT COUNT(*) FROM stock_movement WHERE movement_type='TRANSFER_OUT' "
                            "AND reference=?", (reco,)).fetchone()[0]
    recorded = live.transfers(reco, db)
    assert outs >= 1 and recorded
    queue = st.session_state[zones.COURIERS]
    assert list(queue) == [reco] and queue[reco]["start"] is None
    assert [m[:3] for m in queue[reco]["moves"]] == [m[:3] for m in recorded]          # the real movement
    assert [m[3] for m in queue[reco]["moves"]] == [zones._med_name(m[3]) for m in recorded]
    before = _dump(db)
    zones._hospital_and_chips(db)                               # the right column does not start it
    assert queue[reco]["start"] is None and "to watch: Expand" in st.html() and "ml-courier" not in st.html()
    st.clear()
    zones._hospital_dialog_body(db)                             # Live hospital opened: the robot walks
    assert queue[reco]["start"] is not None and st.html().count('class="ml-courier"') == len(recorded)
    assert "Robot, in approval order: 1." in st.html()
    zones._hospital_dialog_body(db)                             # a rerun of the view: same walk
    assert len(calls) == 1 and _dump(db) == before              # never a second transfer


def test_sidebar_toggle_rules_use_the_real_streamlit_controls():
    css = style.css()
    assert "stSidebarCollapsedControl" not in css                 # does not exist in Streamlit 1.66
    assert 'section[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] { visibility: visible !important; }' in css
    assert ('.stApp:has([data-testid="stExpandSidebarButton"]) section[data-testid="stSidebar"] {\n'
            '    width: 0 !important; min-width: 0 !important; }') in css


def test_notifications_from_real_inputs():
    overview = {"cards": [{"id_request": "R009", "id_med": "M008", "med": "Ondansétron", "destination": "D03",
                           "urgency": "critical", "escalation": {"unmet": 6, "need": 6}}]}
    items = zones.notifications(overview, {"R001": [{}, {}]},
                                {"count": 2, "last_cycle": "2026-12-24T10:00:00", "kinds": {"issue": 2}})
    keys = [i[0] for i in items]
    assert keys == ["pending", "stale", "esc_R009"]
    assert items[2][4][0] == "Restock" and items[2][4][2] == ("M008", "D03", 6, "critical")
    assert zones.notifications({"cards": []}, {}, {}) == []


def test_changes_since_last_cycle(busy_db):
    assert insights.changes_since_last_cycle(busy_db)["count"] == 0
    stock_agent.record_exit("M001", "D02", 1, db_path=busy_db)
    changes = insights.changes_since_last_cycle(busy_db)
    assert changes["count"] == 1 and changes["kinds"] == {"issue": 1}


def test_impact_preview_is_a_plain_estimate(busy_db):
    rows = data.stock_page_data(db_path=busy_db)["rows"]
    src = rows[(rows.id_med == "M001") & (rows.id_department == "D02")].iloc[0]
    dst = rows[(rows.id_med == "M001") & (rows.id_department == "D01")].iloc[0]
    out = insights.impact("M001", "D01", [{"source": "D02", "quantity": 5}], rows)
    assert out[0]["before"] == int(src.non_expired_stock) and out[0]["after"] == int(src.non_expired_stock) - 5
    assert out[1]["after"] == int(dst.non_expired_stock) + 5 and out[1]["limit_label"] == "min"
    assert "If approved (estimate)" in zones.impact_html(out)


# ================================================================ expiry, report, search, scenarios
def test_expiry_line_in_the_stock_detail(st, db):
    details = data.medication_stock_details("M008", db_path=db)
    text, places = zones.expiry_summary(details)
    assert "expired lot" in text and places == ["PH01"]
    st.session_state["user"] = {"name": "v", "role": "viewer"}
    zones.render_lot_actions(details, db)
    assert st.buttons()["lot_discard_M008_PH01"]["disabled"] is True


def test_viewer_sees_write_buttons_disabled(st, db):
    st.session_state["user"] = {"name": "v", "role": "viewer"}
    zones.render_movements_page(db_path=db)
    assert st.buttons()["mv_submit"]["disabled"] is True
    st.clear()
    st.session_state["user"] = {"name": "p", "role": "pharmacist"}
    zones.render_movements_page(db_path=db)
    assert st.buttons()["mv_submit"]["disabled"] is False


def test_viewer_is_refused_by_every_write_on_the_server_side(db, monkeypatch):
    monkeypatch.setattr(security, "user", lambda: {"name": "v", "role": "viewer"})
    before = _dump(db)
    for call in (lambda: actions.run_day(db_path=db, **V), lambda: actions.next_day(db_path=db, **V),
                 lambda: actions.submit_request("M001", "D01", 3, "high", db_path=db, **V),
                 lambda: actions.record_movement("exit", "M001", "D01", 1, db_path=db, **V),
                 lambda: actions.approve_proposal("REC001", db_path=db, **V),
                 lambda: actions.reject_proposal("REC001", db_path=db, **V)):
        assert call()["error"] == "forbidden"
    assert _dump(db) == before


def test_movements_page_has_no_csv_export(st, db):
    zones.render_movements_page(db_path=db)
    assert st.downloads() == {}


def test_removed_additions_are_gone():
    for name in ("render_daily_report", "stock_chart", "render_stock_chart", "render_expiry_calendar"):
        assert not hasattr(zones, name), name
    for name in ("daily_report", "report_csv", "expiry_calendar", "ledger_csv"):
        assert not hasattr(insights, name), name
    for name in ("import_rows", "file_fingerprint", "COLUMNS"):
        assert not hasattr(portal, name), name
    assert not hasattr(actions, "import_deliveries")


def test_no_csv_import_or_export_in_the_interface():
    root = Path(__file__).resolve().parents[1]
    for path in [root / "app.py", *sorted((root / "dashboard").glob("*.py"))]:
        text = path.read_text(encoding="utf-8")
        for widget in ("download_button", "file_uploader", "text/csv"):
            assert widget not in text, f"{path.name}: {widget}"


def test_global_search_finds_medicines_requests_and_batches(busy_db):
    meds = data.stock_page_data(db_path=busy_db)["medications"]
    reqs = data.requests_page_data(db_path=busy_db)["rows"]
    assert insights.search("paracetamol", meds, reqs, busy_db)[0]["id_med"] == "M001"
    assert insights.search("r009", meds, reqs, busy_db)[0]["kind"] == "request"
    found = insights.search("(01)03400000000000(17)281231(10)L-TEST", meds, reqs, busy_db)
    assert found and found[0]["kind"] == "batch" and found[0]["id_med"] == "M001"
    assert insights.search("", meds, reqs, busy_db) == []


def test_scenario_comparison_uses_the_cache(st, db, monkeypatch):
    cache.clear_all()
    calls = []
    real = data.run_planning
    monkeypatch.setattr(data, "run_planning", lambda *a, **k: calls.append(1) or real(*a, **k))
    st.session_state["compare_open"] = True
    zones.render_scenario_compare("M001", db)
    first = len(calls)
    st.clear()
    zones.render_scenario_compare("M001", db)
    assert first == 3 and len(calls) == 3                      # one per scenario, then cached
    assert "Quiet" in st.html() and "Busy" in st.html()
    cache.clear_all()


# ================================================================ login checks (prototype)
def test_new_account_checks():
    assert portal.check_new_account("", "x", "x")[0] == "Enter a user name."
    assert "at least 8" in portal.check_new_account("admin", "short", "short")[0]
    assert "different" in portal.check_new_account("admin", "longenough1", "longenough2")[0]
    assert portal.check_new_account("pharma.01", "longenough1", "longenough1") == []


def test_lock_after_five_wrong_passwords(tmp_path, monkeypatch):
    path = tmp_path / "hospital.db"
    monkeypatch.setattr(security, "log", lambda *a, **k: None)
    security.add_user("ph1", "correct-horse", "pharmacist", db_path=path)
    assert security.login("ph1", "correct-horse", db_path=path) == {"name": "ph1", "role": "pharmacist"}
    for _ in range(5):
        assert security.login("ph1", "wrong-password", db_path=path) is None
    assert security.lock_remaining("ph1", db_path=path) > 0
    assert security.login("ph1", "correct-horse", db_path=path) is None       # locked
    assert Path(tmp_path / "security.db").exists() and not path.exists()       # hospital.db never created


def test_no_dashboard_module_resets_the_database():
    root = Path(__file__).resolve().parent.parent
    for path in list((root / "dashboard").glob("*.py")) + [root / "app.py"]:
        text = path.read_text(encoding="utf-8")
        assert "seed_database(reset=True" not in text.replace("seed_database(reset=True) and", ""), path
        assert "stock_agent.advance_day(" not in text or path.name == "actions.py", path