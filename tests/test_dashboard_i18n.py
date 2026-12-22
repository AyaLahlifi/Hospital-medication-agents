"""Tests of the English display layer (dashboard/i18n.py) and of its connection to data.py and
zones.py.

What is checked:
- the translation functions (catalogue, locations, statuses, scenarios, agent and action messages);
- the boundary: data.py, actions.py and the database keep their French values and internal keys;
  zones.py shows them in English; a translated label is never sent back to the business code;
- the pages drawn by zones.py contain no French word of the interface;
- drawing the pages never writes to the database.

Safety: every database is TEMPORARY (seeded in tmp_path); the autouse guard imported from
test_dashboard_zones refuses the real db/hospital.db and any real run_cycle().
"""
import contextlib
import io
import re
import sqlite3
from pathlib import Path

import pytest

# imported first: it installs the streamlit fallback used when streamlit is not installed
from test_dashboard_zones import FakeStreamlit, real_db_guard  # noqa: F401  (autouse guard)
from test_dashboard_pages import PageFake
from agents.stock_agent import RULE_CODES, seed_database
from dashboard import actions, data, i18n, zones

V = {"rendered_version": 0, "current_version": 0}
FRENCH = re.compile(r"[éèàùçêâîôûëïÉÈÀÇ’«»]|\b(aucun|aucune|demande|médicament|lieu|journée|seuil|"
                    r"Lancer|Approuver|Rejeter|Pénurie|Mouvements|Demandes|Vue d)\b")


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
    monkeypatch.setattr(zones, "kpi_settings",                 # no config read on the real database
                        lambda: {"horizon_days": 7, "near_expiry_days": 30, "required_level": "min_stock"})
    return fake


def _dump(db):
    with sqlite3.connect(db) as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
                for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


# ================================================================ i18n.py alone
def test_catalogue_and_locations_are_translated_and_unknown_values_kept():
    assert i18n.medication("Paracétamol") == "Paracetamol"
    assert i18n.medication("Vitamine C") == "Vitamine C"                   # unknown: kept, not invented
    assert i18n.location("D03") == i18n.location("Réanimation") == "Intensive Care Unit"
    assert i18n.location("D99") == "D99"
    assert i18n.unit("boîte") == "box" and i18n.form("Comprimé") == "Tablet"
    assert i18n.substance("ENOXAPARINE") == "ENOXAPARIN"
    assert i18n.storage("2-8 °C").startswith("2–8 °C") and i18n.dosage("0,9 % - 500 ml") == "0.9 % - 500 ml"
    assert i18n.medication(None) is None and i18n.text(None) is None


def test_every_catalogue_value_of_the_dataset_has_an_english_name(db):
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT nom_reference, forme, unite_stock, categorie FROM medication").fetchall()
        names = [r[0] for r in conn.execute("SELECT name FROM department")]
    for name, form, unit, category in rows:
        assert i18n.medication(name) != name or not FRENCH.search(name)
        assert not FRENCH.search(i18n.form(form)) and not FRENCH.search(i18n.unit(unit))
        assert not category or not FRENCH.search(i18n.category(category))
    assert all(i18n.location(n) != n for n in names)


def test_status_labels_come_from_internal_keys():
    assert i18n.request_status("partially_fulfilled") == "Partially fulfilled"
    assert i18n.request_status("rejected") == "Rejected at entry"
    assert i18n.movement("TRANSFER_IN") == i18n.movement("TRANSFER_OUT") == "TRANSFER"
    assert i18n.alert_label("NEAR_EXPIRY", 12) == "Expires in 12 d" and i18n.alert_label("CRITICAL") == "Critical"
    assert set(i18n.ALERT_KINDS) == set(data.ALERT_LEVELS)                 # every kind has a label
    assert set(i18n.REQUEST_STATUS_LABELS) == set(data.REQUEST_STATUS_LABELS)
    assert set(i18n.MOVEMENT_LABELS) == set(data.MOVEMENT_LABELS)
    assert {tag for _, _, tag, _ in data.HISTORY_MESSAGES.values()} <= set(i18n.MESSAGE_TAGS)
    assert set(i18n.STORAGE_CHOICES) == set(actions.STORAGE_CHOICES)
    assert all(i18n.unit(u) != u or u == "ampoule" for u in actions.UNITS)


def test_scenario_labels_go_back_to_the_ids_the_agents_use():
    assert [i18n.scenario(s) for s in data.SCENARIO_LABELS] == ["Quiet", "Normal", "Busy"]
    for sid in data.SCENARIO_LABELS:
        assert i18n.scenario_id(i18n.scenario(sid)) == sid                 # English label -> id
        assert i18n.scenario_id(data.SCENARIO_LABELS[sid]) == sid          # old French label -> id
    assert i18n.scenario_id("Panic") is None
    assert data.SCENARIO_LABELS == {"low": "Calme", "expected": "Normal", "high": "Chargé"}   # data.py unchanged


def test_rule_codes_and_agent_texts_are_translated():
    for code, french in RULE_CODES.items():
        assert not FRENCH.search(i18n.text(french)), code
    assert i18n.text("R007 (normal) : 5/25 u. de M001 non couvertes pour D04. "
                     + RULE_CODES["ESCALATE_REPLENISHMENT"] + ".") == \
        "R007 (normal): 5/25 units of M001 not covered for D04. No eligible stock: replenishment need recorded."
    assert i18n.text("R006 refusée à l’entrée : Quantité invalide (Oméprazole, Réanimation, quantité -2).") == \
        "R006 refused at entry: Invalid quantity (Omeprazole, Intensive Care Unit, quantity -2)."


@pytest.mark.parametrize("french", [
    actions._busy_result("x")["message"],
    actions._sqlite_result("x", sqlite3.OperationalError("locked"))["message"],
    actions._unexpected_result("x", KeyError("k"))["message"],
    actions._version_problem("x", None, None)["message"],
    actions._version_problem("x", 0, 1)["message"],
    actions._diagnostic_text({"started_at": "2026-10-11T10:00:00", "forecast_updated": 1, "withdrawn": 2,
                              "created": 3, "explained": 3, "escalations": 1, "pending_now": 3}),
    "4 proposition(s) en attente seront retirées puis recalculées. Confirmez pour lancer la journée.",
    "Journée lancée : 5 proposition(s), 2 escalade(s), 3 ancienne(s) proposition(s) retirée(s). "
    "Aucun stock n’a été modifié : le pharmacien décide.",
    "REC001 approuvée : stock transféré. Demande R001 : partiellement servie.",
    "REC002 rejetée : stock inchangé, la demande reste ouverte.",
    "Sortie de 5 × Paracétamol · Pharmacie centrale.",
    "Livraison de 50 × Métoclopramide (lot L1) reçue en Urgences.",
    "Destruction de 4 × Amoxicilline périmés · Réanimation (L2).",
    "Besoin planifié +10 × Paracétamol · Chirurgie le 2026-10-12.",
    "Paracétamol (M031) ajouté, 100 boîte livrés en Pharmacie centrale.",
    "Seuils invalides pour Urgences : il faut sécurité ≤ minimum ≤ maximum.",
    "config.csv : valeur invalide pour COST_PER_TRIP",
    "COST_PER_TRIP et MIN_USABLE_DAYS doivent être >= 0.",
])
def test_messages_of_the_actions_are_shown_in_english(french):
    english = i18n.text(french)
    assert not FRENCH.search(english), english
    assert i18n.text(english) == english                                 # applying twice changes nothing


def test_unknown_text_is_kept_as_it_is():
    assert i18n.text("Message libre écrit par un utilisateur") == "Message libre écrit par un utilisateur"


# ================================================================ boundary data.py -> zones.py
def test_data_keeps_its_french_values_and_zones_shows_english(db):
    stock = data.stock_page_data(db_path=db)
    assert "Paracétamol" in set(stock["rows"]["medication"])              # data.py: values of the database
    entries = zones.stock_list_entries(stock["rows"])
    names = [e["name"] for e in entries]
    assert "Paracetamol" in names and "Paracétamol" not in names            # screen: English
    assert names == sorted(names, key=str.casefold)                        # order of the names shown
    first = next(e for e in entries if e["id"] == "M001")
    assert first["unit"] == "box" and first["cells"][0]["location"] == "Emergency Department"


def test_search_finds_english_and_french_names(db):
    rows = data.stock_page_data(db_path=db)["rows"]
    for term in ("paracetamol", "Paracétamol", "m001", "PARACE"):
        assert set(zones.search_rows(rows, term)["id_med"]) == {"M001"}, term
    assert zones.search_rows(rows, "")["id_med"].nunique() == 30


def test_widgets_keep_internal_values(st, db, monkeypatch):
    monkeypatch.setattr(data, "DB_PATH", db)
    zones.render_movements_page(db_path=db)
    pills = {c[1]: c[2] for c in st.calls if c[0] == "pills"}
    assert pills["mv_loc"] == ["D01", "D02", "D03", "D04", "PH01"]          # ids, not names
    assert "M001" in pills["mv_med"]
    st.clear()
    zones.render_new_medication_page(db_path=db)
    pills = {c[1]: c[2] for c in st.calls if c[0] == "pills"}
    assert pills["nm_unit"] == list(actions.UNITS) and "boîte" in pills["nm_unit"]   # stored value stays French
    assert pills["nm_store"] == list(actions.STORAGE_CHOICES)


# ================================================================ pages drawn in English, read-only
def test_every_page_and_the_right_column_are_english_and_read_only(st, db, monkeypatch):
    monkeypatch.setattr(data, "DB_PATH", db)
    for name in ("run_day", "approve_proposal", "reject_proposal", "record_movement", "add_new_medication"):
        monkeypatch.setattr(actions, name, lambda *a, **k: pytest.fail("drawing must not write"))
    before = _dump(db)
    overview = data.overview_data(db_path=db)
    zones.render_home(overview, data.sidebar_info(db), details={})
    zones.render_stock(db_path=db)
    zones.render_movements_page(db_path=db)
    zones.render_new_medication_page(db_path=db)
    zones.render_requests_page(db_path=db)
    zones.render_aside(db_path=db)
    html = st.html()
    visible = re.sub(r"<[^>]+>", " ", html)
    found = sorted({m.group(0) for m in FRENCH.finditer(visible)})
    assert not found, found
    assert "Shortages" in html and "Agent messages" in html and "Live hospital" in html
    assert "Rejected at entry" in html and "Movement ledger" in html and "Medicine record" in html
    assert _dump(db) == before                                              # nothing written


def test_sidebar_is_english_and_scenario_labels_are_english(st, db):
    info = data.sidebar_info(db)
    zones.render_sidebar("home", info, None, actions_enabled=True)
    html = st.html()
    assert "Hospital pharmacy" in html and "11 OCT 2026" in html and "DAY 1" in html
    assert not FRENCH.search(re.sub(r"<[^>]+>", " ", html))
    assert "scenario_view" in [c[1] for c in st.calls if c[0] == "segmented_control"]


def test_flash_translates_for_display_only(st):
    flash = {"ok": False, "message": "Base de données occupée ou indisponible : rien n’a été enregistré par "
                                     "cette action. Réessayez dans un instant."}
    out = zones.flash_html(flash)
    assert "Database busy or unavailable" in out and "Not done." in out
    assert flash["message"].startswith("Base de données")                 # the stored result is unchanged


def test_database_error_page_is_english(st, tmp_path):
    zones.render_database_error(data.database_status(tmp_path / "missing.db"))
    text = " ".join(str(c[1]) for c in st.calls)
    assert "The database is not available" in text and "The database does not exist yet" in text
    assert not (tmp_path / "missing.db").exists()


def test_approve_and_reject_still_work_through_the_english_screen(st, db, monkeypatch):
    """The buttons keep their keys and callbacks: a click goes through _dispatch to actions."""
    real_reject = actions.reject_proposal
    calls = []
    monkeypatch.setattr(actions, "reject_proposal",
                        lambda id_reco, **k: calls.append(id_reco) or real_reject(id_reco, db_path=db, **k))
    with sqlite3.connect(db) as conn:                   # same proposal row as test_dashboard_actions
        conn.execute("INSERT INTO recommendation (id_reco, id_request, source, destination, id_med, id_batch, "
                     "quantity, rules_applied, status) "
                     "VALUES ('REC900', 'R007', 'PH01', 'D04', 'M001', 'B0005', 1, 'PRIORITY_RANK', 'proposed')")
    card = {"id_request": "R007", "lines": [{"source": "PH01", "name": "Pharmacie centrale", "quantity": 1,
                                              "cost": 1, "id_recos": ["REC900"]}]}
    details = {"R007": [{"id_reco": "REC900", "quantity": 1, "id_batch": "B1", "expiry_date": "2027-01-01",
                         "needs_confirmation": False, "transfer_rule": "autorise"}]}
    zones.render_card_actions(card, details, zones.view_version())
    buttons = st.buttons()
    assert buttons["approve_REC900"]["on_click"] is zones._dispatch
    assert "Central Pharmacy" in st.html() and "expires on 2027-01-01" in st.html()
    st.click("reject_REC900")
    assert calls == ["REC900"]
    assert "REC900 rejected" in zones.flash_html(st.session_state["flash"])
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT status FROM recommendation WHERE id_reco = 'REC900'").fetchone() == ("rejected",)


def test_transfer_rule_codes_quoted_by_the_agents_are_shown_by_their_meaning():
    text = ("R012 (critical, ordre 2) : 8 u. de M011, lot B0059 (péremption 2028-01-13, J-459), D02 -> D03. "
            "ATTENTION : condition 'chaine_du_froid_obligatoire', confirmation du pharmacien requise.")
    english = i18n.text(text)
    assert "WARNING: condition 'cold chain', pharmacist confirmation required." in english
    assert "chaine_du_froid" not in english and i18n.text(english) == english
    assert i18n.text("Condition 'double_validation_pharmacien' confirmée par le pharmacien.") == \
        "Condition 'double validation' confirmed by the pharmacist."