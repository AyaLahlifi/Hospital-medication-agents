"""Tests for the dashboard's non-visual modules (Phases 1 to 3).

They use a temporary database: the real db/hospital.db is never opened.
No agent that writes is called and no cycle is run: when a test needs the output of a
cycle (proposals, escalations), it inserts rows in the Coordinator's exact format
directly into the TEMPORARY database.
"""
import hashlib
import sqlite3

import pytest

from agents.priority_agent import run_priority
from agents.stock_agent import RULE_CODES, run_scenario, seed_database
from config import RESULTS_DIR
from dashboard import data
from dashboard.style import COLORS, css


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_missing_database_is_reported_and_not_created(tmp_path):
    missing = tmp_path / "nothing" / "hospital.db"
    status = data.database_status(missing)
    assert status["ok"] is False and "seed.py" in status["message"]
    assert not missing.exists()


def test_empty_file_is_reported(tmp_path):
    empty = tmp_path / "hospital.db"
    empty.touch()
    assert data.database_status(empty)["ok"] is False


def test_seeded_database_is_ok(db):
    status = data.database_status(db)
    assert status["ok"] is True and status["missing_tables"] == []


def test_missing_table_is_reported(tmp_path):
    partial = tmp_path / "partial.db"
    with sqlite3.connect(partial) as conn:
        conn.execute("CREATE TABLE config (parameter TEXT, value TEXT)")
    status = data.database_status(partial)
    assert status["ok"] is False and "request" in status["missing_tables"]


def test_simulation_date_is_read(db):
    assert data.simulation_date(db) == "2026-10-11"


def test_connection_is_read_only(db):
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM config").fetchone()[0] > 0

    conn = data.read_only_connection(db)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute(
            "UPDATE config SET value = 'x' "
            "WHERE parameter = 'SIMULATION_DATE'"
        )
    conn.close()


def test_reading_does_not_change_the_file(db):
    before = _sha(db)
    data.database_status(db)
    data.simulation_date(db)
    assert _sha(db) == before


def test_style_uses_the_medilink_palette():
    # Palette of the MedFlow design reference: teal, never blue.
    assert COLORS["accent"] == "#0d8a7c"
    assert COLORS["page"] == "#e6ecee"
    assert COLORS["panel"] == "#ffffff"

    page_css = css()
    assert "#1565c0" not in page_css
    assert page_css.strip().startswith("<style>")
    assert "ml-panel" in page_css


# ================================================================
# Phase 3: overview_data


def _results_snapshot():
    """Files of results/ with size and modification time (None if absent)."""
    if not RESULTS_DIR.exists():
        return None

    return {
        str(p.relative_to(RESULTS_DIR)): (
            p.stat().st_size,
            p.stat().st_mtime_ns,
        )
        for p in RESULTS_DIR.rglob("*")
        if p.is_file()
    }


def _insert(path, sql, params):
    """Direct INSERT into the temporary test database only."""
    with sqlite3.connect(path) as conn:
        conn.execute(sql, params)


def _event(
    path,
    id_event,
    timestamp,
    event_type,
    details,
    decision=None,
    reference=None,
):
    _insert(
        path,
        "INSERT INTO history "
        "(id_event, timestamp, event_type, details, decision, "
        "stock_change_reference) VALUES (?, ?, ?, ?, ?, ?)",
        (id_event, timestamp, event_type, details, decision, reference),
    )


def _proposal(
    path,
    id_reco,
    id_request,
    source,
    destination,
    id_med,
    id_batch,
    quantity,
    rules,
):
    _insert(
        path,
        "INSERT INTO recommendation "
        "(id_reco, id_request, source, destination, id_med, "
        "id_batch, quantity, rules_applied, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'proposed')",
        (
            id_reco,
            id_request,
            source,
            destination,
            id_med,
            id_batch,
            quantity,
            rules,
        ),
    )


def test_overview_on_missing_database_returns_error_and_creates_nothing(tmp_path):
    missing = tmp_path / "nothing" / "hospital.db"

    result = data.overview_data("expected", missing)

    assert result["ok"] is False
    assert "seed.py" in result["error"]
    assert not missing.exists()
    assert not missing.parent.exists()


def test_overview_on_empty_file_returns_error(tmp_path):
    empty = tmp_path / "hospital.db"
    empty.touch()

    result = data.overview_data("expected", empty)

    assert result["ok"] is False
    assert empty.stat().st_size == 0


def test_overview_kpis_match_the_agents(db):
    result = data.overview_data("expected", db)

    assert result["ok"] is True

    alerts = run_scenario(
        "expected",
        export=False,
        db_path=db,
    )["alerts"]

    kpis = result["kpis"]

    assert kpis["shortages"] == (
        alerts.alert_type == "SHORTAGE"
    ).sum()

    assert kpis["lots"] == (
        alerts.alert_type.isin(["EXPIRED", "NEAR_EXPIRY"])
    ).sum()

    assert kpis["open_requests"] == len(run_priority(db))
    assert kpis["transferred_units"] == 0


def test_scenario_changes_only_the_early_alerts(db):
    low, expected, high = (
        data.overview_data(scenario, db)["kpis"]
        for scenario in ("low", "expected", "high")
    )

    assert low["early"] < expected["early"] < high["early"]

    for key in (
        "shortages",
        "lots",
        "open_requests",
        "transferred_units",
    ):
        assert low[key] == expected[key] == high[key]


def test_unknown_scenario_falls_back_to_expected(db):
    unknown = data.overview_data("unknown", db)
    expected = data.overview_data("expected", db)

    assert unknown["kpis"] == expected["kpis"]


def test_alerts_are_sorted_by_severity_without_overstock(db):
    result = data.overview_data("expected", db)
    rows = result["alerts"]

    assert rows
    assert {row["kind"] for row in rows} <= set(data.ALERT_LEVELS)

    ranks = [row["rank"] for row in rows]
    assert ranks == sorted(ranks, reverse=True)

    assert result["alerts_top"] == rows[:data.ALERTS_SHOWN]
    assert len(result["alerts_top"]) == min(
        len(rows),
        data.ALERTS_SHOWN,
    )

    assert all(
        row["med"] and row["loc"] and row["value"]
        for row in rows
    )


def test_critical_alerts_are_shortages_below_safety_stock(db):
    result = data.overview_data("expected", db)

    summary = run_scenario(
        "expected",
        export=False,
        db_path=db,
    )["summary"]

    safety = {
        (row.id_med, row.id_department): row.safety_stock
        for row in summary.itertuples()
    }

    stock = {
        (row.id_med, row.id_department): row.non_expired_stock
        for row in summary.itertuples()
    }

    shortages = [
        row
        for row in result["alerts"]
        if row["kind"] in ("CRITICAL", "SHORTAGE")
    ]

    assert len(shortages) == result["kpis"]["shortages"]
    assert any(row["kind"] == "CRITICAL" for row in shortages)

    for row in shortages:
        key = (row["id_med"], row["id_department"])
        assert (row["kind"] == "CRITICAL") == (
            stock[key] < safety[key]
        )


def test_no_cycle_means_no_decision_cards(db):
    assert data.last_cycle_time(db) is None
    assert data.overview_data("expected", db)["cards"] == []


def test_badges_match_the_database(db):
    result = data.overview_data("expected", db)

    with sqlite3.connect(db) as conn:
        moves = conn.execute(
            "SELECT COUNT(*) FROM stock_movement"
        ).fetchone()[0]

        requests = conn.execute(
            "SELECT COUNT(*) FROM request"
        ).fetchone()[0]

    assert result["badges"] == {
        "home": result["kpis"]["open_requests"],
        "stock": result["kpis"]["shortages"],
        "new": 0,
        "moves": moves,
        "req": requests,
    }


def test_overview_changes_neither_database_nor_results(db):
    before = _sha(db)
    results_before = _results_snapshot()

    for scenario in ("low", "expected", "high"):
        data.overview_data(scenario, db)

    assert _sha(db) == before
    assert _results_snapshot() == results_before


def test_overview_never_imports_cycle_or_write_functions():
    forbidden = (
        "run_cycle",
        "run_forecast",
        "advance_day",
        "approve",
        "reject",
        "approve_recommendation",
        "reject_recommendation",
        "seed_database",
    )

    for name in forbidden:
        assert not hasattr(data, name)


def test_agent_refusal_is_returned_as_an_error(db, monkeypatch):
    def refuse(**kwargs):
        raise ValueError(
            "Prévisions manquantes pour le scénario high"
        )

    monkeypatch.setattr(data, "run_planning", refuse)

    result = data.overview_data("expected", db)

    assert result == {
        "ok": False,
        "error": "Prévisions manquantes pour le scénario high",
    }


def test_history_parsers_read_the_coordinator_formats():
    text = (
        "R007 (normal) : 10/25 u. de M001 non couvertes pour D04. "
        f"{RULE_CODES['ESCALATE_REPLENISHMENT']}."
    )

    assert data._parse_escalation(text) == {
        "id_request": "R007",
        "unmet": 10,
        "need": 25,
        "code": "ESCALATE_REPLENISHMENT",
        "text": text,
    }

    assert data._parse_escalation("texte libre") is None

    rid, parts = data._parse_rejections(
        "R007 : D01 SOURCE_HAS_OPEN_REQUEST ; "
        "D03 NO_TRANSFERABLE_SURPLUS (lot B0003) ; "
        "D03 NO_TRANSFERABLE_SURPLUS (lot B0004)",
        {
            "D01": "Urgences",
            "D03": "Réanimation",
        },
    )

    assert rid == "R007"
    assert parts == [
        "Urgences (a sa propre demande)",
        "Réanimation (pas de surplus)",
    ]

    assert data._parse_rejections("", {}) == (None, [])


def test_decision_cards_from_a_recorded_cycle(db):
    # Insert Coordinator-style records into the temporary database only.
    with sqlite3.connect(db) as conn:
        cold_batch = conn.execute(
            "SELECT id_batch, id_department FROM stock_batch "
            "WHERE id_med = 'M011' AND id_department <> 'D03' "
            "AND quantity > 0 LIMIT 1"
        ).fetchone()

    _event(
        db,
        "EVT_T001",
        "2026-12-13T10:00:00",
        "FORECAST_UPDATED",
        "prévisions",
        "recorded",
    )

    _proposal(
        db, "REC_T1", "R007", "D02", "D04",
        "M001", "B0002", 3,
        "PRIORITY_RANK, EXPIRY_FEFO, HC_RISKY_UNDER_HIGH_DEMAND",
    )

    _proposal(
        db, "REC_T2", "R007", "D02", "D04",
        "M001", "B0002", 2,
        "PRIORITY_RANK, EXPIRY_FEFO",
    )

    _proposal(
        db, "REC_T3", "R007", "PH01", "D04",
        "M001", "B0005", 10,
        "PRIORITY_RANK, EXPIRY_FEFO",
    )

    _proposal(
        db, "REC_T4", "R012", cold_batch[1], "D03",
        "M011", cold_batch[0], 8,
        "PRIORITY_RANK",
    )

    _event(
        db,
        "EVT_T002",
        "2026-12-13T10:00:01",
        "RECOMMENDATION_EXPLAINED",
        "Chirurgie a du surplus.",
        "proposed",
        "REC_T1",
    )

    _event(
        db,
        "EVT_T003",
        "2026-12-13T10:00:01",
        "CANDIDATES_REJECTED",
        "R007 : D01 SOURCE_HAS_OPEN_REQUEST ; "
        "D03 NO_TRANSFERABLE_SURPLUS (lot B0003) ; "
        "D03 NO_TRANSFERABLE_SURPLUS (lot B0004)",
        "rejected",
    )

    _event(
        db,
        "EVT_T004",
        "2026-12-13T10:00:02",
        "ESCALATION",
        "R007 (normal) : 10/25 u. de M001 non couvertes pour D04. "
        f"{RULE_CODES['ESCALATE_REPLENISHMENT']}.",
        "escalated",
    )

    _event(
        db,
        "EVT_T005",
        "2026-12-13T10:00:02",
        "ESCALATION",
        "R009 (critical) : 6/6 u. de M008 non couvertes pour D03. "
        f"{RULE_CODES['ESCALATE_CENTRAL_PHARMACY']}.",
        "escalated",
    )

    cards = {
        card["id_request"]: card
        for card in data.overview_data("expected", db)["cards"]
    }

    assert list(cards) == ["R009", "R012", "R007"]

    r007 = cards["R007"]

    assert [
        (line["source"], line["quantity"], line["cost"])
        for line in r007["lines"]
    ] == [
        ("D02", 5, 5),
        ("PH01", 10, 6),
    ]

    assert r007["total_cost"] == 11
    assert [line["risky"] for line in r007["lines"]] == [True, False]
    assert [line["fallback"] for line in r007["lines"]] == [False, True]

    assert r007["needs_confirmation"] is False
    assert r007["transfer_rule"] == "autorise"

    assert r007["explanations"] == ["Chirurgie a du surplus."]

    assert r007["rejected"] == [
        "Urgences (a sa propre demande)",
        "Réanimation (pas de surplus)",
    ]

    assert r007["escalation"]["unmet"] == 10
    assert r007["escalation"]["code"] == "ESCALATE_REPLENISHMENT"

    assert r007["med"]
    assert r007["destination_name"] == "Médecine générale"
    assert r007["time"] == "09:30"

    assert cards["R012"]["needs_confirmation"] is True
    assert cards["R012"]["transfer_rule"] == "chaine_du_froid_obligatoire"

    assert cards["R009"]["lines"] == []
    assert cards["R009"]["total_cost"] is None
    assert cards["R009"]["escalation"]["code"] == "ESCALATE_CENTRAL_PHARMACY"


def test_only_the_last_cycle_and_open_requests_give_cards(db):
    # Older cycle escalation.
    _event(
        db,
        "EVT_T101",
        "2026-12-12T09:00:00",
        "ESCALATION",
        "R004 (low) : 8/8 u. de M004 non couvertes pour D04. "
        f"{RULE_CODES['ESCALATE_REPLENISHMENT']}.",
        "escalated",
    )

    # Latest cycle.
    _event(
        db,
        "EVT_T102",
        "2026-12-13T10:00:00",
        "FORECAST_UPDATED",
        "prévisions",
        "recorded",
    )

    _event(
        db,
        "EVT_T103",
        "2026-12-13T10:00:02",
        "ESCALATION",
        "R014 (low) : 5/5 u. de M013 non couvertes pour D02. "
        f"{RULE_CODES['ESCALATE_REPLENISHMENT']}.",
        "escalated",
    )

    # Escalation for a request that is not open.
    _event(
        db,
        "EVT_T104",
        "2026-12-13T10:00:02",
        "ESCALATION",
        "R999 (low) : 1/1 u. de M001 non couvertes pour D02. "
        f"{RULE_CODES['ESCALATE_REPLENISHMENT']}.",
        "escalated",
    )

    assert data.last_cycle_time(db) == "2026-12-13T10:00:02"

    assert [
        card["id_request"]
        for card in data.overview_data("expected", db)["cards"]
    ] == ["R014"]
