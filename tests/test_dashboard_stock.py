"""Tests for the Stock page of the dashboard (zones.render_stock and its HTML builders).

Safety: every test uses a TEMPORARY seeded SQLite database; the autouse guard imported from
test_dashboard_zones refuses the real db/hospital.db and any real run_cycle(). The Stock page
only reads: the tests also check that it never calls dashboard.actions.
"""
import contextlib
import io

import pandas as pd
import pytest

# imported first: it installs the streamlit fallback used when streamlit is not installed
from test_dashboard_zones import FakeStreamlit, real_db_guard  # noqa: F401  (autouse guard)
from agents.stock_agent import seed_database
from dashboard import actions, data, zones


class StockFake(FakeStreamlit):
    """FakeStreamlit + text_input (the search box of the Stock page)."""
    def text_input(self, label, key=None, **kwargs):
        self.calls.append(("text_input", key))
        return self.session_state.get(key, "")


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    path = tmp_path_factory.mktemp("stock") / "hospital_test.db"
    with contextlib.redirect_stdout(io.StringIO()):
        seed_database(reset=True, db_path=path)
    return path


@pytest.fixture()
def st(monkeypatch):
    fake = StockFake()
    monkeypatch.setattr(zones, "st", fake)
    for name in ("run_day", "approve_proposal", "reject_proposal"):
        monkeypatch.setattr(actions, name, lambda *a, **k: pytest.fail("the Stock page must not write"))
    return fake


def _rows(db, **kwargs):
    result = data.stock_page_data(db_path=db, **kwargs)
    assert result["ok"], result
    return result


# ---------------------------------------------------------------- pure builders
def test_stock_state_follows_the_reference_order():
    assert zones.stock_state(["CRITICAL", "SHORTAGE"]) == ("Critique", "bad")
    assert zones.stock_state(["SHORTAGE"]) == ("Pénurie", "bad")
    assert zones.stock_state(["EARLY"]) == ("Alerte précoce", "warn")
    assert zones.stock_state(["NEAR_EXPIRY"]) == ("OK", "ok")      # lot alert: shown on the lots
    assert zones.stock_state([]) == ("OK", "ok")
    assert zones.stock_state(None) == ("OK", "ok")


def test_list_has_one_entry_per_medicine_with_the_five_locations(db):
    result = _rows(db)
    entries = zones.stock_list_entries(result["rows"])
    assert len(entries) == result["rows"]["id_med"].nunique() == 30
    for entry in entries:
        assert len(entry["cells"]) == 5
        group = result["rows"][result["rows"]["id_med"] == entry["id"]]
        assert entry["total"] == group["non_expired_stock"].sum()
        for cell, (loc, _short) in zip(entry["cells"], zones.STOCK_LOCATIONS):
            row = group[group["id_department"] == loc].iloc[0]
            assert cell["stock"] == row["non_expired_stock"] and cell["min"] == row["min_stock"]


def test_alert_filter_keeps_only_medicines_with_a_stock_alert(db):
    entries = zones.stock_list_entries(_rows(db)["rows"])
    in_alert = zones.stock_list_entries(_rows(db)["rows"], alerts_only=True)
    assert {e["id"] for e in in_alert} == {e["id"] for e in entries if e["in_alert"]}
    assert all(any(c and c["tone"] != "ok" for c in e["cells"]) for e in in_alert)


def test_search_matches_name_or_id_case_insensitive(db):
    by_name = zones.stock_list_entries(_rows(db, search="amoxi")["rows"])
    by_id = zones.stock_list_entries(_rows(db, search="m002")["rows"])
    assert [e["id"] for e in by_name] == [e["id"] for e in by_id] == ["M002"]
    assert zones.stock_list_entries(_rows(db, search="zzz-introuvable")["rows"]) == []


def test_cold_chain_tag_comes_from_the_transfer_rule(db):
    entries = {e["id"]: e for e in zones.stock_list_entries(_rows(db)["rows"])}
    assert entries["M011"]["tag"] == "2–8 °C"
    assert "2–8 °C" in zones.stock_sub_html(entries["M011"])
    assert entries["M002"]["tag"] is None


def test_detail_lots_are_fefo_and_only_with_quantity(db):
    details = data.medication_stock_details("M002", db_path=db)
    html = zones.stock_detail_html(details, "normal")
    lots = details["lots"]
    shown = lots[lots["quantity"] > 0].sort_values(["expiry_date", "id_batch"], kind="stable")
    positions = [html.index(f">{b}<") for b in shown["batch_number"]]
    assert positions == sorted(positions)                           # FEFO order kept
    for batch in lots.loc[lots["quantity"] <= 0, "batch_number"]:
        assert f">{batch}<" not in html
    assert "Lots (FEFO : le plus proche de la péremption sort en premier)" in html
    assert "Amoxicilline · M002" in html and "au scénario normal" in html
    for label in ("Lieu", "Stock", "Sécurité", "Min", "Besoin 7 j", "Surplus", "État"):
        assert f">{label}<" in html


def test_detail_rows_follow_the_reference_location_order(db):
    details = data.medication_stock_details("M002", db_path=db)
    html = zones.stock_detail_html(details, "normal")
    names = [details["stock_by_location"].set_index("id_department").loc[loc, "location"]
             for loc, _ in zones.STOCK_LOCATIONS]
    positions = [html.index(f'class="loc">{n}<') for n in names]
    assert positions == sorted(positions)


def test_lot_labels_expired_and_near_expiry():
    lots = pd.DataFrame([
        {"id_batch": "B1", "batch_number": "L-OLD", "location": "Urgences", "quantity": 5,
         "expiry_date": "2026-01-02", "days_remaining": -3, "lot_status": "Périmé"},
        {"id_batch": "B2", "batch_number": "L-SOON", "location": "Urgences", "quantity": 4,
         "expiry_date": "2026-01-20", "days_remaining": 15, "lot_status": "Expire bientôt"},
        {"id_batch": "B3", "batch_number": "", "location": "Urgences", "quantity": 2,
         "expiry_date": "2026-06-01", "days_remaining": 147, "lot_status": "Valide"},
    ])
    details = {"medication": {"id_med": "M9", "nom_reference": "Test"}, "lots": lots,
               "stock_by_location": pd.DataFrame(), "planning_horizon_days": 7}
    html = zones.stock_detail_html(details, "normal")
    assert '<div class="ml-lot bad">' in html and "Périmé le 02/01/2026" in html
    assert '<div class="ml-lot warn">' in html and "Expire le 20/01/2026 (15 j)" in html
    assert "Expire le 01/06/2026 (147 j)" in html and ">B3<" in html   # empty batch -> id
    assert "Aucun seuil défini pour ce médicament." in html


def test_empty_lots_message():
    details = {"medication": {"id_med": "M9", "nom_reference": "Test"},
               "lots": pd.DataFrame(columns=["quantity"]), "stock_by_location": pd.DataFrame(),
               "planning_horizon_days": 7}
    assert "Aucun lot en stock pour l’instant." in zones.stock_detail_html(details, "normal")


def test_every_value_is_escaped():
    lots = pd.DataFrame([{"id_batch": "B1", "batch_number": "<script>x</script>", "location": "<b>U</b>",
                          "quantity": 1, "expiry_date": "2027-01-01", "days_remaining": 10,
                          "lot_status": "Valide"}])
    details = {"medication": {"id_med": "M<1>", "nom_reference": "<img src=x>", "forme": "<i>"},
               "lots": lots, "stock_by_location": pd.DataFrame(), "planning_horizon_days": 7}
    html = zones.stock_detail_html(details, "<u>")
    for raw in ("<script>", "<img", "<b>U</b>", "<i>", "<u>", "M<1>"):
        assert raw not in html
    entry = {"id": "<x>", "unit": "<y>", "tag": None}
    assert "<x>" not in zones.stock_sub_html(entry)


# ---------------------------------------------------------------- page rendering
def test_page_draws_list_selection_and_detail(st, db):
    zones.render_stock("expected", db_path=db)
    buttons = st.buttons()
    picks = [k for k in buttons if k.startswith("stock_pick_")]
    assert len(picks) == 30
    selected = st.session_state["stock_selected_medication"]
    assert selected == "M001"                                       # first chip medicine
    keys = [c[1] for c in st.calls if c[0] == "container"]
    assert "stock-list-card" in keys and "stock-detail-card" in keys
    assert f"stock_rowsel_{selected}" in keys
    html = st.html()
    assert "Paracétamol · M001" in html and "MÉDICAMENT" in html and "TOTAL" in html
    assert "Cliquez une ligne pour le détail" in html

    st.click("stock_pick_M002")                                      # click a row
    assert st.session_state["stock_selected_medication"] == "M002"
    st.clear()
    zones.render_stock("high", db_path=db)
    html = st.html()
    assert "Amoxicilline · M002" in html and "au scénario chargé" in html
    assert "stock_rowsel_M002" in [c[1] for c in st.calls if c[0] == "container"]


def test_scenario_changes_need_in_the_detail(st, db):
    low = data.medication_stock_details("M001", db_path=db, scenario="low")["stock_by_location"]
    high = data.medication_stock_details("M001", db_path=db, scenario="high")["stock_by_location"]
    assert low["reserved_need"].sum() <= high["reserved_need"].sum()


def test_alert_button_toggles_the_filter(st, db):
    zones.render_stock(db_path=db)
    total = sum(1 for k in st.buttons() if k.startswith("stock_pick_"))
    st.click("stock_alerts_btn")
    assert st.session_state["stock_alerts_only"] is True
    st.clear()
    zones.render_stock(db_path=db)
    shown = sum(1 for k in st.buttons() if k.startswith("stock_pick_"))
    expected = len(zones.stock_list_entries(_rows(db)["rows"], alerts_only=True))
    assert shown == expected <= total
    assert st.buttons()["stock_alerts_btn"]["type"] == "primary"


def test_search_hides_rows_but_keeps_the_selected_detail(st, db):
    st.session_state["stock_selected_medication"] = "M002"
    st.session_state["stock_search"] = "paracé"
    zones.render_stock(db_path=db)
    assert [k for k in st.buttons() if k.startswith("stock_pick_")] == ["stock_pick_M001"]
    assert "Amoxicilline · M002" in st.html()                       # detail kept, as in the reference


def test_new_medication_button_navigates(st, db):
    zones.render_stock(db_path=db)
    button = st.buttons()["stock_new_btn"]
    assert button["on_click"] is zones._go and button["args"] == ("new",)


def test_chips_use_ids_and_real_names(st, db):
    zones.render_medication_chips(db_path=db)
    buttons = st.buttons()
    chips = [k for k in buttons if k.startswith("aside_med_")]
    assert chips == [f"aside_med_{m}" for m in zones.ASIDE_MEDICATIONS]      # Insuline included
    st.click("aside_med_M011")
    assert st.session_state["stock_selected_medication"] == "M011"
    st.clear()
    zones.render_medication_chips(db_path=db)
    assert st.buttons()["aside_med_M011"]["type"] == "primary"
    assert st.session_state["stock_selected_medication"] == "M011"   # drawing never changes it


def test_database_error_is_shown_not_raised(st, tmp_path):
    zones.render_stock(db_path=tmp_path / "absente.db")
    assert "Impossible de charger le stock" in st.html()
    assert not (tmp_path / "absente.db").exists()