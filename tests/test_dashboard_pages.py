"""Tests for the pages added on 19/12: Demandes, Mouvements, Nouveau médicament, the isometric
hospital and the agent messages (dashboard/data.py, dashboard/actions.py, dashboard/hospital.py,
dashboard/zones.py).

Safety: every database is TEMPORARY (seeded in tmp_path); the autouse guard imported from
test_dashboard_zones refuses the real db/hospital.db and any real run_cycle().
"""
import ast
import contextlib
import functools
import io
import sqlite3
from datetime import date
from pathlib import Path

import pytest

# imported first: it installs the streamlit fallback used when streamlit is not installed
from test_dashboard_zones import FakeStreamlit, real_db_guard  # noqa: F401  (autouse guard)
from agents.stock_agent import approve_recommendation, record_exit, seed_database
from config import ROOT
from dashboard import actions, data, hospital, zones

REAL_RECORD = actions.record_movement
EVIL = '<img src=x onerror=alert(1)>"&'
V = {"rendered_version": 0, "current_version": 0}


class PageFake(FakeStreamlit):
    """FakeStreamlit + the input widgets of the new pages (values come from the session)."""
    def _widget(self, kind, key, default):
        self.calls.append((kind, key))
        return self.session_state.get(key, default)

    def text_input(self, label, key=None, **kwargs):
        return self._widget("text_input", key, "")

    def number_input(self, label, key=None, value=None, **kwargs):
        return self._widget("number_input", key, value)

    def date_input(self, label, key=None, value=None, **kwargs):
        return self._widget("date_input", key, value)

    def pills(self, label, options, key=None, default=None, **kwargs):
        self.calls.append(("pills", key, list(options)))
        return self.session_state.get(key, default)


def _seed(path):
    with contextlib.redirect_stdout(io.StringIO()):
        seed_database(reset=True, db_path=path)
    return path


@pytest.fixture()
def db(tmp_path):
    return _seed(tmp_path / "hospital_test.db")


@pytest.fixture()
def st(monkeypatch):
    fake = PageFake()
    monkeypatch.setattr(zones, "st", fake)
    return fake


def _rows(db, sql, params=()):
    with sqlite3.connect(db) as conn:
        return conn.execute(sql, params).fetchall()


def _stock(db, id_med, loc):
    return _rows(db, "SELECT COALESCE(SUM(quantity), 0) FROM stock_batch WHERE id_med = ? AND id_department = ? "
                     "AND expiry_date >= (SELECT value FROM config WHERE parameter = 'SIMULATION_DATE')",
                 (id_med, loc))[0][0]


def _snapshot(db):
    return (_rows(db, "SELECT * FROM stock_batch ORDER BY id_batch"), _rows(db, "SELECT * FROM stock_movement"),
            _rows(db, "SELECT * FROM medication ORDER BY id_med"), _rows(db, "SELECT * FROM planned_need"))


# ================================================================ data.py (read only)
def test_requests_page_lists_open_requests_by_urgency_then_rejected_ones(db):
    result = data.requests_page_data(db_path=db)
    rows = result["rows"]
    assert result["ok"] and len(rows) == 16 + 2                    # 16 requests + 2 refused at entry
    open_rows = [r for r in rows if r["status"] != "rejected"]
    order = [data.URGENCY_ORDER[r["urgency"]] for r in open_rows]
    assert order == sorted(order) and open_rows[0]["id_request"] == "R001"
    assert [r["id_request"] for r in rows[-2:]] == ["R005", "R006"]
    assert all(r["status_label"] == "Rejetée à l’entrée" for r in rows[-2:])
    assert rows[-1]["medication"] == "Oméprazole" and rows[-1]["quantity"] == -2


def test_reading_the_new_pages_never_changes_the_database(db):
    before = Path(db).read_bytes()
    data.requests_page_data(db_path=db)
    data.movements_ledger(db_path=db)
    data.agent_messages(db_path=db)
    data.next_medication_id(db)
    data.expired_batches("M007", "D03", db)
    stock = data.stock_page_data(db_path=db)
    data.hospital_view(stock["rows"], "M001", db)
    data.batch_count("M001", "D01", db)
    assert Path(db).read_bytes() == before


def test_ledger_shows_real_movements_and_one_line_per_transfer(db):
    assert data.movements_ledger(db_path=db)["rows"] == []
    record_exit("M001", "D02", 3, db_path=db)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO recommendation (id_reco, id_request, source, destination, id_med, id_batch, "
                     "quantity, rules_applied, status) VALUES ('REC001', 'R001', 'D02', 'D01', 'M001', 'B0002', "
                     "5, 'PRIORITY_RANK', 'proposed')")
    approve_recommendation("REC001", db_path=db)
    rows = data.movements_ledger(db_path=db)["rows"]
    assert [(r["type"], r["route"], r["quantity"]) for r in rows] == [
        ("TRANSFERT", "Chirurgie → Urgences", 5), ("SORTIE", "Chirurgie", 3)]
    assert rows[0]["time"].startswith("J1 ")


def test_messages_come_from_history_and_are_readable(db):
    rows = data.agent_messages(db_path=db)["rows"]
    assert [r["id_event"] for r in rows] == ["IMPORT_REJECT_R006", "IMPORT_REJECT_R005"]
    assert rows[0]["text"] == "R006 refusée à l’entrée : Quantité invalide (Oméprazole, Réanimation, quantité -2)."
    assert rows[0]["who"] == "Stock Agent" and rows[0]["tone"] == "bad"


def test_next_id_expired_lots_and_hospital_view(db):
    assert data.next_medication_id(db) == "M031"
    assert [b["batch_number"] for b in data.expired_batches("M007", "D03", db)] == ["LOT-M007-D03-1"]
    assert data.expired_batches("M001", "D01", db) == []
    stock = data.stock_page_data(db_path=db)
    view = data.hospital_view(stock["rows"], "M001", db)
    assert set(view) == {"D01", "D02", "D03", "D04", "PH01"}
    assert view["D01"]["stock"] == 12 and view["D01"]["min"] == 30 and view["D01"]["request"] == "R001"
    assert zones.stock_state(view["D01"]["alert_types"]) == ("Shortage", "bad")
    assert zones.stock_state(view["PH01"]["alert_types"]) == ("Early alert", "warn")


# ================================================================ hospital.py (pure SVG)
def test_hospital_svg_uses_the_real_states_and_escapes(db):
    stock = data.stock_page_data(db_path=db)
    view = data.hospital_view(stock["rows"], "M001", db)
    svg = hospital.hospital_svg(view, zones.stock_state, "Paracétamol")
    assert svg.startswith("<svg") and svg.endswith("</svg>")
    assert "Urgences" in svg and "D01 · 12 boîte · min 30" in svg and "Shortage · R001 pending" in svg
    assert "Early alert" in svg and svg.count('class="ml-halo"') == 1             # one bad location
    view["D01"]["location"] = EVIL
    assert "<img" not in hospital.hospital_svg(view, zones.stock_state, EVIL)
    empty = hospital.hospital_svg({}, zones.stock_state)
    assert "no threshold" in empty and "ml-halo" not in empty


def test_three_people_walk_in_the_corridor_under_the_cards():
    svg = hospital.hospital_svg({}, zones.stock_state)
    for cls in ("ml-walk-a", "ml-walk-b", "ml-walk-c"):
        assert svg.count(f'class="{cls}"') == 1
    assert svg.count('class="ml-step"') == 3
    assert svg.index('class="ml-people"') < svg.index('filter="url(#mlCard)"')    # cards stay on top
    css = __import__("dashboard.style", fromlist=["css"]).css()
    assert "@keyframes mlWalkA" in css and "prefers-reduced-motion" in css


def test_cabinet_slots_follow_stock_over_max():
    view = {"D01": {"location": "Urgences", "unit": "boîte", "stock": 50, "min": 30, "max": 100,
                    "alert_types": [], "request": None}}
    svg = hospital.hospital_svg(view, zones.stock_state)
    assert svg.count('fill="#4fbfa9"') == round(50 / 100 * hospital.SLOTS)        # green: stock >= min
    view["D01"]["stock"] = 10
    assert hospital.hospital_svg(view, zones.stock_state).count('fill="#f08a8d"') == round(10 / 100 * hospital.SLOTS)


# ================================================================ actions.py (writes, temporary database)
def test_exit_moves_stock_fefo_and_is_refused_above_the_usable_stock(db):
    before = _stock(db, "M001", "D02")
    res = actions.record_movement("exit", "M001", "D02", 5, db_path=db, **V)
    assert res["ok"] and _stock(db, "M001", "D02") == before - 5
    snap = _snapshot(db)
    res = actions.record_movement("exit", "M001", "D02", 10_000, db_path=db, **V)
    assert res["ok"] is False and res["error"] == "refused" and "disponibles" in res["message"]
    assert _snapshot(db) == snap


def test_delivery_creates_a_lot_and_a_past_expiry_is_refused(db):
    res = actions.record_movement("delivery", "M001", "D01", 20, "LOT-TEST-1", "2027-12-31", db_path=db, **V)
    assert res["ok"] and _stock(db, "M001", "D01") == 12 + 20
    snap = _snapshot(db)
    res = actions.record_movement("delivery", "M001", "D01", 5, "LOT-TEST-2", "2026-10-11", db_path=db, **V)
    assert res["ok"] is False and _snapshot(db) == snap
    res = actions.record_movement("delivery", "M001", "D01", 5, "", "2027-12-31", db_path=db, **V)
    assert res["ok"] is False and "lot" in res["message"] and _snapshot(db) == snap


def test_discard_destroys_every_expired_lot_and_refuses_when_there_is_none(db):
    res = actions.record_movement("discard", "M007", "D03", db_path=db, **V)
    assert res["ok"] and "50 × Métoclopramide" in res["message"]
    assert data.expired_batches("M007", "D03", db) == []
    assert _rows(db, "SELECT movement_type, quantity FROM stock_movement") == [("DISPOSAL", 50)]
    res = actions.record_movement("discard", "M001", "D01", db_path=db, **V)
    assert res["ok"] is False and "aucun lot périmé" in res["message"]


def test_planned_need_requires_a_reason_and_a_date_not_in_the_past(db):
    snap = _snapshot(db)
    assert actions.record_movement("plan", "M001", "D02", 10, need_date="2026-10-12", reason="",
                                   db_path=db, **V)["ok"] is False
    assert actions.record_movement("plan", "M001", "D02", 10, need_date="2026-10-01", reason="opérations",
                                   db_path=db, **V)["ok"] is False
    assert _snapshot(db) == snap
    res = actions.record_movement("plan", "M001", "D02", 10, need_date="2026-10-12", reason="12 opérations",
                                  db_path=db, **V)
    assert res["ok"] and len(_rows(db, "SELECT * FROM planned_need")) == 1


@pytest.mark.parametrize("versions, error", [({"rendered_version": 0, "current_version": 1}, "stale_page"),
                                             ({}, "missing_version")])
def test_movement_from_an_old_page_is_refused_before_the_database(tmp_path, versions, error, real_db_guard):
    missing = tmp_path / "absent.db"
    res = actions.record_movement("exit", "M001", "D02", 1, db_path=missing, **versions)
    assert res["ok"] is False and res["error"] == error and not missing.exists()


def _form(**changes):
    form = {"nom_reference": "Ondansétron test", "INN_substance_active": "ondansetron", "forme": "Solution injectable",
            "dosage": "4 mg/2 ml", "categorie": "Antiémétique", "unite_stock": "ampoule", "storage": "froid",
            "thresholds": {l: {"safety": 10, "min": 20, "max": 100} for l in ("D01", "D02", "D03", "D04", "PH01")},
            "delivery_location": "PH01", "delivery_quantity": 100, "delivery_batch": "LOT-M031-PH01-1",
            "delivery_expiry": "2027-10-11"}
    form.update(changes)
    return form


def test_new_medication_with_its_first_delivery(db):
    res = actions.add_new_medication(_form(), db_path=db, **V)
    assert res["ok"] and res["id_med"] == "M031" and res["delivered"] == 100
    med = _rows(db, "SELECT nom_reference, INN_substance_active, unite_stock, stockage, transfert_inter_services "
                    "FROM medication WHERE id_med = 'M031'")
    assert med == [("Ondansétron test", "ONDANSETRON", "ampoule", "2-8 °C", "chaine_du_froid_obligatoire")]
    assert len(_rows(db, "SELECT * FROM threshold WHERE id_med = 'M031'")) == 5
    assert _stock(db, "M031", "PH01") == 100
    assert data.stock_page_data(db_path=db)["ok"] is True                 # the agents still compute
    assert data.overview_data("expected", db)["ok"] is True


@pytest.mark.parametrize("changes, words", [
    ({"nom_reference": ""}, "Nom de référence"),
    ({"nom_reference": "paracétamol"}, "existe déjà"),
    ({"thresholds": {l: {"safety": 30, "min": 20, "max": 100} for l in ("D01", "D02", "D03", "D04", "PH01")}},
     "sécurité ≤ minimum ≤ maximum"),
    ({"thresholds": {"D01": {"safety": 1, "min": 2, "max": 3}}}, "5 lieux"),
    ({"storage": "inconnu"}, "Conservation"),
])
def test_invalid_new_medication_writes_nothing(db, changes, words):
    snap = _snapshot(db)
    res = actions.add_new_medication(_form(**changes), db_path=db, **V)
    assert res["ok"] is False and words in res["message"] and _snapshot(db) == snap


def test_refused_delivery_keeps_the_medicine_and_says_partial(db):
    res = actions.add_new_medication(_form(delivery_expiry="2026-10-11"), db_path=db, **V)
    assert res["ok"] is False and res["partial"] is True and "PARTIEL" in res["message"]
    assert _rows(db, "SELECT id_med FROM medication WHERE id_med = 'M031'") == [("M031",)]
    assert _stock(db, "M031", "PH01") == 0


def test_new_medication_without_delivery(db):
    res = actions.add_new_medication(_form(delivery_quantity=0), db_path=db, **V)
    assert res["ok"] and res["delivered"] == 0 and _rows(db, "SELECT * FROM stock_batch WHERE id_med = 'M031'") == []


# ================================================================ zones.py (screens, FakeStreamlit)
def test_request_and_ledger_tables_escape_every_value():
    row = {"id_request": EVIL, "time": "09:00", "medication": EVIL, "department": EVIL, "quantity": 3,
           "urgency": "critical", "status": "pending", "status_label": "En attente", "escalated": True}
    out = zones.requests_table_html([row])
    assert "<img" not in out and "CRITICAL" in out and "escalated" in out
    out = zones.ledger_html([{"time": EVIL, "type": "SORTIE", "medication": EVIL, "route": EVIL, "quantity": 1}])
    assert "<img" not in out
    out = zones.messages_html([{"ini": "St", "who": EVIL, "tag": EVIL, "tone": "evil", "time": "09:00", "text": EVIL}])
    assert "<img" not in out and 'class="ml-msg-body info"' in out


def test_movements_page_draws_the_form_and_records_through_dispatch(st, db, monkeypatch):
    monkeypatch.setattr(data, "DB_PATH", db)
    zones.render_movements_page(db_path=db)
    pills = {c[1]: c[2] for c in st.calls if c[0] == "pills"}
    assert pills["mv_type"] == ["exit", "delivery", "discard", "plan"]          # no direct transfer
    assert len(pills["mv_med"]) == 30 and pills["mv_loc"] == ["D01", "D02", "D03", "D04", "PH01"]
    assert "Issue (consumption) · Paracetamol · Emergency Department (stock 12, safety 10)" in st.html()
    calls = []
    monkeypatch.setattr(actions, "record_movement", lambda *a, **k: calls.append((a, k)) or
                        {"ok": True, "message": "ok"})
    st.session_state.update({"mv_type": "exit", "mv_med": "M001", "mv_loc": "D02", "mv_qty": 4})
    st.click("mv_submit")
    (args, kwargs), = calls
    assert args[:4] == ("exit", "M001", "D02", 4) and kwargs == {"rendered_version": 0, "current_version": 0}
    assert st.session_state["view_version"] == 1 and st.session_state["flash"]["ok"] is True


def test_movement_written_for_real_from_the_screen(st, db, monkeypatch):
    monkeypatch.setattr(actions, "record_movement", functools.partial(REAL_RECORD, db_path=db))
    zones.render_movements_page(db_path=db)
    st.session_state.update({"mv_type": "exit", "mv_med": "M001", "mv_loc": "D02", "mv_qty": 4})
    before = _stock(db, "M001", "D02")
    st.click("mv_submit")
    assert st.session_state["flash"]["ok"] is True and _stock(db, "M001", "D02") == before - 4


def test_new_medication_page_defaults_and_dispatch(st, db, monkeypatch):
    zones.render_new_medication_page(db_path=db)
    html = st.html()
    assert "assigned id: M031" in html and "2 · Thresholds for the 5 locations" in html
    keys = {c[1] for c in st.calls if c[0] == "number_input"}
    assert {f"nm_th_{l}_{f}" for l in ("D01", "D02", "D03", "D04", "PH01") for f in ("safety", "min", "max")} <= keys
    form = zones.new_medication_form({"nm_name": "X"})
    assert form["thresholds"]["PH01"] == {"safety": 25, "min": 50, "max": 200}      # maquette defaults
    assert form["thresholds"]["D01"] == {"safety": 10, "min": 20, "max": 100}
    real = actions.add_new_medication
    monkeypatch.setattr(actions, "add_new_medication", lambda form, **k: real(form, db_path=db, **k))
    st.session_state.update({"nm_name": "Ondansétron test", "nm_inn": "ondansetron", "nm_forme": "Solution",
                             "nm_dosage": "4 mg", "nm_unit": "ampoule", "nm_store": "ambiante", "nm_dloc": "PH01",
                             "nm_dqty": 30, "nm_dlot": "", "nm_lot_default": "LOT-M031-PH01-1",
                             "nm_dexp": date(2027, 10, 11)})
    st.click("nm_submit")
    assert st.session_state["flash"]["ok"] is True
    assert st.session_state["nm_added"][0]["id_med"] == "M031" and st.session_state["nm_name"] == ""
    assert st.session_state["nm_th_PH01_max"] == 200 and st.session_state["nm_dqty"] == 100
    assert st.session_state["stock_selected_medication"] == "M031" and _stock(db, "M031", "PH01") == 30


def test_requests_page_and_aside_draw_without_writing(st, db, monkeypatch):
    for name in ("run_day", "approve_proposal", "reject_proposal", "record_movement", "add_new_medication"):
        monkeypatch.setattr(actions, name, lambda *a, **k: pytest.fail("reading must not write"))
    before = Path(db).read_bytes()
    zones.render_requests_page(db_path=db)
    zones.render_aside(db_path=db)
    html = st.html()
    assert "R001" in html and "Rejected at entry" in html
    assert "ml-hosp-svg" in html and "Agent messages" in html and "R006 refused at entry" in html
    assert [k for k in st.buttons() if k.startswith("aside_med_")] == [f"aside_med_{m}" for m in zones.ASIDE_MEDICATIONS]
    assert Path(db).read_bytes() == before


def test_selected_medicine_outside_the_six_gets_its_own_pill(st, db):
    st.session_state["stock_selected_medication"] = "M030"
    zones.render_medication_chips(db_path=db)
    keys = [k for k in st.buttons() if k.startswith("aside_med_")]
    assert keys[-1] == "aside_med_M030" and st.buttons()["aside_med_M030"]["type"] == "primary"


def test_new_write_functions_are_called_only_in_dispatch():
    tree = ast.parse((ROOT / "dashboard" / "zones.py").read_text(encoding="utf-8"))
    for top in tree.body:
        name = getattr(top, "name", "<module>")
        for call in ast.walk(top):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == "actions"
                    and call.func.attr in ("record_movement", "add_new_medication")):
                assert name == "_dispatch", name