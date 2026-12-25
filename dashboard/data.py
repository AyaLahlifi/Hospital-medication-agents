"""Read access to the MediLink database for the dashboard (no Streamlit import, no writes).

Safety rules for this module:
- never call sqlite3.connect() on a path that may not exist: it would silently
  create an empty database file. database_status() checks first, and overview_data()
  calls it before any agent function.
- connections opened DIRECTLY by this module (read_only_connection, _read) use the
  SQLite URI mode=ro: SQLite itself refuses any write through them.
- the agent functions reused here (run_scenario, run_planning, run_priority,
  pending_proposals) open their OWN normal sqlite3.connect() connections. Those are NOT
  read-only at the SQLite level: they do not write only because their code runs SELECT
  queries exclusively (checked in the agents' source). run_scenario and run_planning are
  always called with export=False, so no results/ folder or CSV file is created.
- never called from here: run_cycle, run_forecast, advance_day, approve, reject or any
  function that changes stock or data.
"""

import ast
import csv
import re
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pandas as pd

from agents.coordinator import pending_proposals
from agents.planning_agent import run_planning
from agents.priority_agent import run_priority
from agents.stock_agent import RULE_CODES, run_scenario
from dashboard import plain
from config import DATA_DIR, DB_PATH

# Tables the dashboard needs. They are created by db/seed.py (stock_agent.SCHEMA).
REQUIRED_TABLES = ("medication", "department", "stock_batch", "threshold", "expected_need",
                   "stock_movement", "planned_need", "request", "recommendation", "history",
                   "config", "priority_rules", "transfer_cost")

SEED_HINT = "python db/seed.py --reset"

# History events that only the Coordinator writes during run_cycle() (agents/coordinator.py).
CYCLE_EVENTS = ("RECOMMENDATION_EXPLAINED", "COORDINATOR_BLOCKED", "CANDIDATES_REJECTED", "ESCALATION")

# Demand scenarios of the project (config.SCENARIOS) and their labels in the design.
SCENARIO_LABELS = {"low": "Calme", "expected": "Normal", "high": "Chargé"}

MONTHS_FR = ("JANV.", "FÉVR.", "MARS", "AVR.", "MAI", "JUIN",
             "JUIL.", "AOÛT", "SEPT.", "OCT.", "NOV.", "DÉC.")

CENTRAL_PHARMACY = "PH01"
ALERTS_SHOWN = 8                       # the reference shows the 8 most serious alerts

# Alert levels of the reference, most serious first (rank, label, colour key).
ALERT_LEVELS = {
    "EXPIRED": (4.0, "Lot périmé", "bad"),
    "CRITICAL": (3.0, "Critique", "bad"),          # decision F2: stock below safety stock
    "SHORTAGE": (2.0, "Pénurie", "bad"),
    "NEAR_EXPIRY": (1.5, "Périme dans {days} j", "warn"),
    "EARLY": (1.0, "Alerte précoce", "warn"),
}

# Redistribution rejection codes (agents/redistribution_agent.py) -> words of the reference.
REJECTION_LABELS = {
    "SOURCE_HAS_OPEN_REQUEST": "a sa propre demande",
    "NO_TRANSFERABLE_SURPLUS": "pas de surplus",
    "EXPIRED_BATCH": "lot périmé",
    "RISKY_UNDER_HIGH_DEMAND": "risqué si semaine chargée",
}


# ================================================================ Phase 1 and 2: safety check, sidebar
def read_only_connection(db_path=DB_PATH):
    """Open the database in read-only mode. Raises FileNotFoundError if the file is missing."""
    path = Path(db_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Base de données introuvable : {path}")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def database_status(db_path=DB_PATH):
    """Check that the database exists and contains the expected tables. Never writes.

    Returns {"ok": bool, "path": str, "message": str, "missing_tables": list}.
    """
    path = Path(db_path).resolve()
    result = {"ok": False, "path": str(path), "message": "", "missing_tables": []}

    if not path.is_file():
        result["message"] = ("La base de données n'existe pas encore. Créez-la une fois depuis le "
                             f"terminal avec : {SEED_HINT}")
        return result
    if path.stat().st_size == 0:
        result["message"] = f"Le fichier de base de données est vide. Recréez-le avec : {SEED_HINT}"
        return result

    try:
        with closing(read_only_connection(path)) as conn:
            found = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.DatabaseError as err:
        result["message"] = f"Le fichier n'est pas une base SQLite lisible : {err}"
        return result

    missing = [t for t in REQUIRED_TABLES if t not in found]
    if missing:
        result["missing_tables"] = missing
        result["message"] = f"Tables manquantes : {', '.join(missing)}. Recréez la base avec : {SEED_HINT}"
        return result

    result["ok"] = True
    result["message"] = "Base de données disponible."
    return result


def config_value(parameter, db_path=DB_PATH):
    """One value of the config table, or None if the parameter is absent."""
    with closing(read_only_connection(db_path)) as conn:
        row = conn.execute("SELECT value FROM config WHERE parameter = ?", (parameter,)).fetchone()
    return row[0] if row else None


def simulation_date(db_path=DB_PATH):
    """Current simulation date (config.SIMULATION_DATE) as 'YYYY-MM-DD', or None if absent."""
    return config_value("SIMULATION_DATE", db_path)


def initial_simulation_date(csv_path=DATA_DIR / "config.csv"):
    """Day 1 of the simulation: SIMULATION_DATE in the original dataset (data/config.csv).
    Only reads the CSV file; returns None if it cannot be found."""
    try:
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                if row.get("parameter") == "SIMULATION_DATE":
                    return row.get("value")
    except OSError:
        return None
    return None


def day_number(sim_date, start_date):
    """'JOUR n': 1 on the first simulated day, +1 for each advance_day()."""
    if not sim_date or not start_date:
        return None
    return (date.fromisoformat(sim_date) - date.fromisoformat(start_date)).days + 1


def date_label_fr(iso_date):
    """'2026-10-11' -> '11 OCT. 2026' (same format as the design)."""
    if not iso_date:
        return "—"
    d = date.fromisoformat(iso_date)
    return f"{d.day} {MONTHS_FR[d.month - 1]} {d.year}"


def last_cycle_time(db_path=DB_PATH):
    """Real time ('YYYY-MM-DDTHH:MM:SS') of the latest Coordinator cycle found in history,
    or None if no cycle has run on this database yet."""
    placeholders = ", ".join("?" for _ in CYCLE_EVENTS)
    with closing(read_only_connection(db_path)) as conn:
        row = conn.execute(f"SELECT MAX(timestamp) FROM history WHERE event_type IN ({placeholders})",
                           CYCLE_EVENTS).fetchone()
    return row[0] if row and row[0] else None


def configured_scenario(db_path=DB_PATH):
    """Scenario used by the agents for safety checks (config.SAFETY_CHECK_SCENARIO)."""
    return config_value("SAFETY_CHECK_SCENARIO", db_path) or "expected"


def sidebar_info(db_path=DB_PATH):
    """Everything the sidebar shows, read in one go (read-only)."""
    sim = simulation_date(db_path)
    return {
        "sim_date": sim,
        "day_number": day_number(sim, config_value("SIMULATION_START", db_path) or initial_simulation_date()),
        "date_label": date_label_fr(sim),
        "last_cycle": last_cycle_time(db_path),
        "scenario": configured_scenario(db_path),
    }


# ================================================================ Phase 3: small read-only helpers
def _read(sql, params=(), db_path=DB_PATH):
    """Run one SELECT on a read-only connection and return a DataFrame."""
    with closing(read_only_connection(db_path)) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def _names(db_path=DB_PATH):
    """Display names: medicines {id: (name, unit)} and locations {id: name}."""
    meds = _read("SELECT id_med, nom_reference, unite_stock FROM medication", db_path=db_path)
    depts = _read("SELECT id_department, name FROM department", db_path=db_path)
    return ({r.id_med: (r.nom_reference, r.unite_stock) for r in meds.itertuples()},
            dict(zip(depts.id_department, depts.name)))


def _transferred_units(db_path=DB_PATH):
    """Units really moved by approved transfers (TRANSFER_IN rows of the stock ledger)."""
    df = _read("SELECT COALESCE(SUM(quantity), 0) AS n FROM stock_movement "
               "WHERE movement_type = 'TRANSFER_IN'", db_path=db_path)
    return int(df.n.iloc[0])


def _last_cycle_events(db_path=DB_PATH):
    """ESCALATION and CANDIDATES_REJECTED rows written by the most recent real cycle.

    A cycle starts with run_forecast() (FORECAST_UPDATED) and ends with its last Coordinator
    event. Returns an empty DataFrame when no cycle has ever run: nothing is invented.
    """
    last = last_cycle_time(db_path)
    if last is None:
        return pd.DataFrame(columns=["timestamp", "event_type", "details"])
    start = _read("SELECT MAX(timestamp) AS t FROM history WHERE event_type = 'FORECAST_UPDATED' "
                  "AND timestamp <= ?", (last,), db_path).t.iloc[0] or last
    return _read("SELECT timestamp, event_type, details FROM history "
                 "WHERE event_type IN ('ESCALATION', 'CANDIDATES_REJECTED') "
                 "AND timestamp >= ? AND timestamp <= ? ORDER BY id_event", (start, last), db_path)


def _parse_escalation(details):
    """Coordinator text 'R007 (normal) : 5/25 u. de M001 non couvertes pour D04. <reason>.'"""
    m = re.match(r"^(\S+) \(.*?\) : (\d+)/(\d+) u\.", details or "")
    if not m:
        return None
    code = next((c for c in ("ESCALATE_CENTRAL_PHARMACY", "ESCALATE_REPLENISHMENT")
                 if RULE_CODES[c] in details), None)
    return {"id_request": m.group(1), "unmet": int(m.group(2)), "need": int(m.group(3)),
            "code": code, "text": details}


def _parse_rejections(details, locations):
    """Coordinator text 'R007 : D01 SOURCE_HAS_OPEN_REQUEST ; D02 NO_TRANSFERABLE_SURPLUS (lot B0005)'."""
    if " : " not in (details or ""):
        return None, []
    id_request, rest = details.split(" : ", 1)
    out = []
    for part in rest.split(" ; "):
        bits = part.split(" ", 2)
        if len(bits) >= 2:
            source, code = bits[0], bits[1]
            out.append(f"{locations.get(source, source)} ({REJECTION_LABELS.get(code, code)})")
    return id_request, list(dict.fromkeys(out))          # same source twice (two batches) -> once


# ================================================================ Phase 3: alerts
def _alert_rows(alerts, summary, warnings, meds, locations, db_path=DB_PATH):
    """All alerts of the reference, most serious first. OVERSTOCK is left out (decision F4)."""
    batch_numbers = dict(_read("SELECT id_batch, batch_number FROM stock_batch",
                               db_path=db_path).itertuples(index=False, name=None))
    safety = {(r.id_med, r.id_department): r.safety_stock for r in summary.itertuples()}
    rows = []

    def add(kind, med, loc, value, days=None):
        rank, label, colour = ALERT_LEVELS[kind]
        rows.append({"kind": kind, "rank": rank, "label": label.format(days=days), "colour": colour,
                     "id_med": med, "med": meds.get(med, (med, ""))[0],
                     "id_department": loc, "loc": locations.get(loc, loc), "value": value})

    for a in alerts.to_dict("records"):
        if a["alert_type"] == "SHORTAGE":
            stock = int(a["quantity"])
            kind = "CRITICAL" if stock < safety.get((a["id_med"], a["id_department"]), 0) else "SHORTAGE"
            add(kind, a["id_med"], a["id_department"], f"{stock} / min {int(a['threshold'])}")
        elif a["alert_type"] in ("EXPIRED", "NEAR_EXPIRY"):
            lot = batch_numbers.get(a["id_batch"], a["id_batch"])
            add(a["alert_type"], a["id_med"], a["id_department"], f"{int(a['quantity'])} · {lot}",
                days=int(a["days_remaining"]))
    for w in warnings.to_dict("records"):
        add("EARLY", w["id_med"], w["id_department"],
            f"{int(w['non_expired_stock'])} / min {int(w['required_level'])}")

    rows.sort(key=lambda r: -r["rank"])                   # stable: keeps the agents' own order inside a level
    return rows


# ================================================================ Phase 3: decision cards
def _decision_cards(ranked, proposals, events, meds, locations, db_path=DB_PATH):
    """One card per open request that has proposals and/or an escalation from the last real cycle.
    Empty when no cycle has run (decision F1)."""
    costs = {(r.source, r.destination): int(r.cout)
             for r in _read("SELECT source, destination, cout FROM transfer_cost", db_path=db_path).itertuples()}

    escalations, rejected = {}, {}
    for e in events.to_dict("records"):
        if e["event_type"] == "ESCALATION":
            esc = _parse_escalation(e["details"])
            if esc:
                escalations[esc["id_request"]] = esc
        else:
            rid, parts = _parse_rejections(e["details"], locations)
            if rid:
                rejected[rid] = parts

    cards = []
    for req in ranked.to_dict("records"):                 # Priority Agent order
        rid = req["id_request"]
        mine = proposals[proposals.id_request == rid] if not proposals.empty else proposals
        if mine.empty and rid not in escalations:
            continue
        lines = []
        for source, rows in mine.groupby("source", sort=False):      # one trip per source
            rules = " ".join(rows.rules_applied.fillna(""))
            lines.append({"source": source, "name": locations.get(source, source),
                          "quantity": int(rows.quantity.sum()),
                          "cost": costs.get((source, req["id_department"])),
                          "risky": "HC_RISKY_UNDER_HIGH_DEMAND" in rules,
                          "fallback": source == CENTRAL_PHARMACY,
                          "batches": rows.id_batch.tolist(), "id_recos": rows.id_reco.tolist()})
        name, unit = meds.get(req["id_med"], (req["id_med"], ""))
        known = [ln["cost"] for ln in lines if ln["cost"] is not None]
        cards.append({
            "id_request": rid, "urgency": req["urgency"], "time": str(req["timestamp"])[11:16],
            "id_med": req["id_med"], "med": name, "unit": unit,
            "destination": req["id_department"], "destination_name": locations.get(req["id_department"],
                                                                                 req["id_department"]),
            "quantity": int(req["remaining_quantity"]),
            "lines": lines, "total_cost": sum(known) if known else None,
            "needs_confirmation": bool(mine.needs_confirmation.astype(bool).any()) if not mine.empty else False,
            "transfer_rule": mine.transfer_rule.iloc[0] if not mine.empty else None,
            "explanations": mine.explanation.dropna().tolist() if not mine.empty else [],
            "rejected": rejected.get(rid, []),
            "escalation": escalations.get(rid),
        })
    return cards


# ================================================================ Phase 3: the whole overview page
def overview_data(scenario="expected", db_path=DB_PATH):
    """Everything the 'Vue d'ensemble' page and the menu badges show. Read-only.

    The selected scenario only changes the early-shortage alerts (decision D5); shortages,
    lots, requests and proposals do not depend on it.
    Returns {"ok": True, ...} or {"ok": False, "error": message} if an agent refuses to compute.
    """
    status = database_status(db_path)               # the agents use sqlite3.connect(), which would
    if not status["ok"]:                            # create an empty file if the database were missing
        return {"ok": False, "error": status["message"]}
    try:
        stock = run_scenario("expected", export=False, db_path=db_path)   # thresholds + expiry alerts
        planning = run_planning(export=False, db_path=db_path)            # early shortages, all scenarios
        ranked = run_priority(db_path=db_path)                            # open requests, priority order
        proposals = pending_proposals(db_path=db_path)                    # 'proposed' rows only
    except ValueError as err:
        return {"ok": False, "error": str(err)}

    meds, locations = _names(db_path)
    alerts, summary = stock["alerts"], stock["summary"]
    warnings = planning["warnings"].get(scenario, planning["warnings"]["expected"])
    rows = _alert_rows(alerts, summary, warnings, meds, locations, db_path)
    cards = _decision_cards(ranked, proposals, _last_cycle_events(db_path), meds, locations, db_path)
    moves = int(_read("SELECT COUNT(*) AS n FROM stock_movement", db_path=db_path).n.iloc[0])
    requests_total = int(_read("SELECT COUNT(*) AS n FROM request", db_path=db_path).n.iloc[0])

    kpis = {
        "shortages": int((alerts.alert_type == "SHORTAGE").sum()),
        "early": len(warnings),
        "lots": int(alerts.alert_type.isin(["EXPIRED", "NEAR_EXPIRY"]).sum()),
        "open_requests": len(ranked),                                  # decision F3
        "transferred_units": _transferred_units(db_path),
    }
    return {
        "ok": True, "scenario": scenario, "kpis": kpis,
        "alerts": rows, "alerts_top": rows[:ALERTS_SHOWN],
        "cards": cards,
        "badges": {"home": kpis["open_requests"], "stock": kpis["shortages"], "new": 0,
                   "moves": moves, "req": requests_total},
    }

# ================================================================ PAGE STOCK
# Statuts de la page Stock, du plus grave au moins grave (rang = data.ALERT_LEVELS).
# La couleur vient de ALERT_LEVELS : "bad" = critique (rouge), "warn" = avertissement (ambre).
# OVERSTOCK n'est pas un statut de cette page (décision F4 : laissé de côté, comme la vue d'ensemble).
STOCK_STATUS_LABELS = {
    "EXPIRED": "Lot périmé",
    "CRITICAL": "Critique",
    "SHORTAGE": "Pénurie",
    "NEAR_EXPIRY": "Péremption proche",
    "EARLY": "Alerte précoce",
}

# Colonnes de la table medication déjà connues : jamais prises pour catégorie ou conservation.
_MEDICATION_KNOWN = {"id_med", "nom_reference", "INN_substance_active", "forme", "dosage", "unite_stock"}
_CATEGORY_PATTERN = re.compile(r"categ|class|famille|therap", re.IGNORECASE)
_STORAGE_PATTERN = re.compile(r"conserv|stockage|storage|temp", re.IGNORECASE)


def _int_config(parameter, db_path=DB_PATH):
    """A config value as an integer, or None if absent or not a number."""
    try:
        return int(config_value(parameter, db_path))
    except (TypeError, ValueError):
        return None


def _require_columns(df, columns, name):
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"Colonnes manquantes dans {name} : {', '.join(missing)}")


def _scenario_warnings(planning, scenario):
    """Early-shortage warnings of the scenario (same fallback as overview_data), never None."""
    by_scenario = planning.get("warnings") or {}
    warnings = by_scenario.get(scenario)
    if warnings is None:
        warnings = by_scenario.get("expected")
    return warnings if warnings is not None else pd.DataFrame(columns=["id_med", "id_department"])


def _alert_kinds(alerts, summary, warnings):
    """{(id_med, id_department): [kinds]}, most serious first.

    Same rules as _alert_rows(): a SHORTAGE whose stock is below the safety stock is CRITICAL;
    EXPIRED and NEAR_EXPIRY come from the stock agent; EARLY comes from the planning agent.
    """
    safety = {(r.id_med, r.id_department): r.safety_stock for r in summary.itertuples()}
    kinds = {}

    def add(key, kind):
        found = kinds.setdefault(key, [])
        if kind not in found:
            found.append(kind)

    for a in alerts.to_dict("records"):
        key = (a["id_med"], a["id_department"])
        kind = a["alert_type"]
        if kind == "SHORTAGE":
            stock = pd.to_numeric(a.get("quantity"), errors="coerce")
            limit = pd.to_numeric(safety.get(key), errors="coerce")
            add(key, "CRITICAL" if pd.notna(stock) and pd.notna(limit) and stock < limit else "SHORTAGE")
        elif kind in ("EXPIRED", "NEAR_EXPIRY"):
            add(key, kind)
    for w in warnings.to_dict("records"):
        add((w["id_med"], w["id_department"]), "EARLY")

    for found in kinds.values():
        found.sort(key=lambda k: -ALERT_LEVELS[k][0])
    return kinds


def _status(kinds):
    """(severity, label) of a list of alert kinds: 'bad' / 'warn' / 'ok'."""
    if not kinds:
        return "ok", "OK"
    top = max(kinds, key=lambda k: ALERT_LEVELS[k][0])
    return ALERT_LEVELS[top][2], STOCK_STATUS_LABELS[top]


def _stock_frame(result, warnings, meds, locations):
    """One row per (medicine, location): stock, thresholds, reserved need, surplus, alerts, status.
    Used by stock_page_data() and medication_stock_details(), so both give the same columns."""
    summary, availability, alerts = result["summary"], result["availability"], result["alerts"]
    _require_columns(summary, ["id_med", "id_department", "non_expired_stock", "safety_stock", "min_stock"],
                     "summary")
    _require_columns(availability, ["id_med", "id_department"], "availability")

    wanted = ["id_med", "id_department", "reserved_need", "potential_surplus", "transfer_rule"]
    df = summary.merge(availability[[c for c in wanted if c in availability.columns]],
                       on=["id_med", "id_department"], how="left")
    for column in ("reserved_need", "potential_surplus", "transfer_rule"):
        if column not in df.columns:
            df[column] = None

    # Missing numbers stay missing (shown as '—'); only the usable stock counts as 0 when absent.
    for column in ("safety_stock", "min_stock", "reserved_need", "potential_surplus"):
        df[column] = pd.to_numeric(df[column], errors="coerce")
    df["non_expired_stock"] = pd.to_numeric(df["non_expired_stock"], errors="coerce").fillna(0)
    df["transfer_rule"] = df["transfer_rule"].where(df["transfer_rule"].notna(), "")

    df["medication"] = df["id_med"].map(lambda mid: meds.get(mid, (mid, ""))[0])
    df["unit"] = df["id_med"].map(lambda mid: meds.get(mid, (mid, ""))[1])
    df["location"] = df["id_department"].map(lambda did: locations.get(did, did))

    kinds = _alert_kinds(alerts, summary, warnings)
    df["alert_types"] = [kinds.get((r.id_med, r.id_department), []) for r in df.itertuples()]
    df["has_alert"] = df["alert_types"].map(bool)
    statuses = df["alert_types"].map(_status)
    df["severity"] = [s[0] for s in statuses]
    df["status_label"] = [s[1] for s in statuses]
    return df


def stock_page_data(search="", alerts_only=False, scenario="expected", db_path=DB_PATH):
    """Données de la page Stock. Lecture seule : aucun changement dans la DB.

    One row per (medicine, location). Columns: id_med, id_department, medication, unit, location,
    non_expired_stock, safety_stock, min_stock, reserved_need, potential_surplus, transfer_rule,
    alert_types, has_alert, severity, status_label (location level) and med_severity,
    med_status_label, med_has_alert (the worst status of the medicine over its locations).
    The search and the 'alerts only' filter work per MEDICINE: a medicine that is kept keeps all
    its locations, so its total is never partial.
    """
    status = database_status(db_path)
    if not status["ok"]:
        return {"ok": False, "error": status["message"]}

    try:
        result = run_scenario(scenario, export=False, db_path=db_path)
        planning = run_planning(export=False, db_path=db_path)
        meds, locations = _names(db_path)
        df = _stock_frame(result, _scenario_warnings(planning, scenario), meds, locations)
    except (ValueError, sqlite3.Error) as err:
        return {"ok": False, "error": str(err)}

    # Worst status of each medicine, over all its locations.
    worst = {}
    for r in df.itertuples():
        kinds = r.alert_types
        if kinds and (r.id_med not in worst or ALERT_LEVELS[kinds[0]][0] > ALERT_LEVELS[worst[r.id_med]][0]):
            worst[r.id_med] = kinds[0]
    df["med_severity"] = df["id_med"].map(lambda m: _status([worst[m]] if m in worst else [])[0])
    df["med_status_label"] = df["id_med"].map(lambda m: _status([worst[m]] if m in worst else [])[1])
    df["med_has_alert"] = df["id_med"].isin(worst)

    term = str(search or "").strip().casefold()
    if term:
        mask = (df["medication"].astype(str).str.casefold().str.contains(term, regex=False, na=False)
                | df["id_med"].astype(str).str.casefold().str.contains(term, regex=False, na=False))
        df = df[mask]
    if alerts_only:
        df = df[df["med_has_alert"]]

    df = df.sort_values(["medication", "id_med", "location"], kind="stable").reset_index(drop=True)

    return {
        "ok": True,
        "scenario": scenario,
        "rows": df,
        "medications": meds,
        "locations": locations,
        "alert_count": int(df.loc[df["med_has_alert"], "id_med"].nunique()),
        "alerts": result["alerts"],
        "problems": result.get("problems"),
    }


def _lot_status(days, near_expiry_days):
    """'Périmé' / 'Expire bientôt' / 'Valide' / 'Date inconnue'. 'Expire bientôt' only exists when
    NEAR_EXPIRY_DAYS is configured: no threshold is invented."""
    if pd.isna(days):
        return "Date inconnue"
    if days < 0:
        return "Périmé"
    if near_expiry_days is not None and days <= near_expiry_days:
        return "Expire bientôt"
    return "Valide"


def _medication_info(row, columns):
    """The medication row as a dict without NaN, plus 'category' and 'storage' (None when the
    table has no such column or the value is empty). Columns are looked up in the real schema."""
    info = {k: (None if pd.isna(v) else v) for k, v in row.items()}

    def pick(pattern):
        for column in columns:
            if column in _MEDICATION_KNOWN or not pattern.search(column):
                continue
            value = info.get(column)
            if value is not None and str(value).strip():
                return str(value).strip()
        return None

    info["category"] = pick(_CATEGORY_PATTERN)
    info["storage"] = pick(_STORAGE_PATTERN)
    return info


def medication_stock_details(id_med, db_path=DB_PATH, scenario="expected"):
    """Détails d'un médicament : stocks par emplacement et lots FEFO.
    Lecture seule, y compris pour les lots périmés.

    stock_by_location has the same columns as stock_page_data()["rows"]. lots has: id_batch,
    batch_number, id_med, id_department, quantity, expiry_date, days_remaining (Int64, <NA> if the
    date is missing or invalid), location, lot_status. Lots are sorted FEFO (soonest expiry first,
    missing or invalid dates last, then id_batch)."""
    status = database_status(db_path)
    if not status["ok"]:
        return {"ok": False, "error": status["message"]}

    if not id_med:
        return {"ok": False, "error": "Aucun médicament sélectionné."}

    try:
        result = run_scenario(scenario, export=False, db_path=db_path)
        planning = run_planning(export=False, db_path=db_path)
        meds, locations = _names(db_path)

        if id_med not in meds:
            return {"ok": False, "error": f"Médicament inconnu : {id_med}"}

        frame = _stock_frame(result, _scenario_warnings(planning, scenario), meds, locations)
        stock = frame[frame["id_med"] == id_med].copy()

        lots = _read(
            "SELECT id_batch, batch_number, id_med, id_department, quantity, expiry_date "
            "FROM stock_batch WHERE id_med = ?",
            (id_med,),
            db_path,
        )
        medication_df = _read("SELECT * FROM medication WHERE id_med = ?", (id_med,), db_path)
    except (ValueError, sqlite3.Error) as err:
        return {"ok": False, "error": str(err)}

    if medication_df.empty:
        return {"ok": False, "error": f"Médicament inconnu : {id_med}"}
    medication = _medication_info(medication_df.iloc[0].to_dict(), list(medication_df.columns))

    # Date of the simulation: the stock agent's date first, then the config; None if neither exists.
    sim_date = None
    agent_alerts = result["alerts"]
    if "simulation_date" in agent_alerts.columns and not agent_alerts.empty:
        value = agent_alerts["simulation_date"].iloc[0]
        sim_date = None if pd.isna(value) else str(value)[:10]
    if sim_date is None:
        sim_date = simulation_date(db_path)

    # FEFO: parse the dates (an invalid or missing date becomes NaT) and sort in pandas, because
    # SQL would put missing dates FIRST and sort invalid texts as plain strings.
    expiry = pd.to_datetime(lots["expiry_date"], format="ISO8601", errors="coerce")
    sim_ts = pd.to_datetime(sim_date, format="ISO8601", errors="coerce") if sim_date else pd.NaT
    lots["days_remaining"] = (expiry - sim_ts).dt.days.astype("Int64")
    lots["_expiry"] = expiry
    lots = (lots.sort_values(["_expiry", "id_batch"], kind="stable", na_position="last")
                .drop(columns="_expiry").reset_index(drop=True))

    near_days = _int_config("NEAR_EXPIRY_DAYS", db_path)
    lots["location"] = lots["id_department"].map(lambda did: locations.get(did, did))
    lots["lot_status"] = lots["days_remaining"].map(lambda d: _lot_status(d, near_days))

    return {
        "ok": True,
        "medication": medication,
        "stock_by_location": stock.sort_values("location", kind="stable").reset_index(drop=True),
        "lots": lots,
        "simulation_date": sim_date,
        "planning_horizon_days": _int_config("PLANNING_HORIZON_DAYS", db_path),
    }

# ================================================================ PAGES Demandes, Mouvements, Nouveau médicament,
# messages des agents (lecture seule : uniquement des SELECT sur une connexion mode=ro)
URGENCY_ORDER = {"critical": 0, "high": 1, "normal": 2, "low": 3}
REQUEST_STATUS_LABELS = {"pending": "En attente", "partially_fulfilled": "Partiellement servie",
                         "fulfilled": "Servie", "rejected": "Rejetée à l’entrée"}
MOVEMENT_LABELS = {"EXIT": "SORTIE", "DELIVERY": "LIVRAISON", "DISPOSAL": "DESTRUCTION",
                   "TRANSFER_OUT": "TRANSFERT", "TRANSFER_IN": "TRANSFERT"}
SUPPLIER = "Fournisseur"

# history.event_type -> (sender initials, sender, tag, tone). Unknown types are shown as 'Système · INFO'.
HISTORY_MESSAGES = {
    "REQUEST_REGISTERED": ("St", "Stock Agent", "DEMANDE", "info"),
    "REQUEST_REJECTED": ("St", "Stock Agent", "REFUS", "bad"),
    "STOCK_EXIT": ("St", "Stock Agent", "SORTIE", "info"),
    "DELIVERY_RECEIVED": ("Fo", "Fournisseur", "LIVRAISON", "info"),
    "BATCH_DISCARDED": ("St", "Stock Agent", "DESTRUCTION", "bad"),
    "NEED_PLANNED": ("Pl", "Planning Agent", "BESOIN", "info"),
    "MEDICATION_ADDED": ("St", "Stock Agent", "NOUVEAU", "ok"),
    "CLOCK_ADVANCED": ("Sy", "Système", "JOUR", "info"),
    "FORECAST_UPDATED": ("Fc", "Forecast Agent", "PRÉVISION", "info"),
    "RECOMMENDATION_CREATED": ("Co", "Coordinator", "PROPOSITION", "info"),
    "RECOMMENDATION_EXPLAINED": ("Co", "Coordinator", "EXPLICATION", "info"),
    "CANDIDATES_REJECTED": ("Rd", "Redistribution Agent", "ÉCARTÉES", "warn"),
    "COORDINATOR_BLOCKED": ("Co", "Coordinator", "BLOQUÉE", "bad"),
    "ESCALATION": ("Co", "Coordinator", "ESCALADE", "bad"),
    "TRANSFER_APPROVED": ("Ph", "Pharmacien", "APPROUVÉE", "ok"),
    "TRANSFER_REJECTED": ("Ph", "Pharmacien", "REJETÉE", "warn"),
}


def requests_page_data(db_path=DB_PATH):
    """Every request of the request table, plus the requests refused at entry (history
    REQUEST_REJECTED), as the 'Demandes' page shows them: open ones first, then by urgency and time.
    escalated = the last real cycle escalated this request (Coordinator ESCALATION event)."""
    status = database_status(db_path)
    if not status["ok"]:
        return {"ok": False, "error": status["message"]}
    try:
        meds, locations = _names(db_path)
        req = _read("SELECT id_request, id_med, id_department, quantity, urgency, timestamp, status "
                    "FROM request", db_path=db_path)
        rejected = _read("SELECT details, timestamp FROM history WHERE event_type = 'REQUEST_REJECTED' "
                         "ORDER BY id_event", db_path=db_path)
        escalated = {e["id_request"] for e in (_parse_escalation(d) for d in
                     _last_cycle_events(db_path).query("event_type == 'ESCALATION'")["details"]) if e}
    except (ValueError, sqlite3.Error) as err:
        return {"ok": False, "error": str(err)}

    rows = []
    for r in req.to_dict("records"):
        rows.append({"id_request": r["id_request"], "time": str(r["timestamp"])[11:16], "timestamp": r["timestamp"],
                     "id_med": r["id_med"], "medication": meds.get(r["id_med"], (r["id_med"], ""))[0],
                     "id_department": r["id_department"],
                     "department": locations.get(r["id_department"], r["id_department"]),
                     "quantity": r["quantity"], "urgency": r["urgency"], "status": r["status"],
                     "status_label": REQUEST_STATUS_LABELS.get(r["status"], r["status"]),
                     "escalated": r["id_request"] in escalated and r["status"] != "fulfilled"})
    for r in rejected.to_dict("records"):
        raw = (r["details"] or "").split("Données reçues : ", 1)
        try:
            got = ast.literal_eval(raw[1]) if len(raw) == 2 else {}
        except (ValueError, SyntaxError):
            got = {}
        if not isinstance(got, dict):
            got = {}
        rows.append({"id_request": got.get("id_request") or "—", "time": str(r["timestamp"])[11:16],
                     "timestamp": r["timestamp"], "id_med": got.get("id_med"),
                     "medication": meds.get(got.get("id_med"), (got.get("id_med") or "—", ""))[0],
                     "id_department": got.get("id_department"),
                     "department": locations.get(got.get("id_department"), got.get("id_department") or "—"),
                     "quantity": got.get("quantity"), "urgency": got.get("urgency") or "normal",
                     "status": "rejected", "status_label": REQUEST_STATUS_LABELS["rejected"],
                     "reason": raw[0].strip().rstrip("."), "escalated": False})
    open_first = {"pending": 0, "partially_fulfilled": 0, "fulfilled": 1, "rejected": 2}
    rows.sort(key=lambda r: (open_first.get(r["status"], 1), URGENCY_ORDER.get(r["urgency"], 9),
                             str(r["timestamp"]), str(r["id_request"])))
    return {"ok": True, "rows": rows}


def movements_ledger(limit=80, db_path=DB_PATH):
    """The stock ledger (stock_movement), most recent first. A transfer (TRANSFER_OUT + TRANSFER_IN
    written by the same approval) is shown once, 'source -> destination'. A delivery comes from
    the supplier. Quantities are the real moved quantities."""
    status = database_status(db_path)
    if not status["ok"]:
        return {"ok": False, "error": status["message"]}
    try:
        meds, locations = _names(db_path)
        mv = _read("SELECT id_movement, timestamp, movement_date, movement_type, id_med, id_department, "
                   "id_batch, quantity, reference FROM stock_movement ORDER BY timestamp DESC, id_movement DESC",
                   db_path=db_path)
        sim = simulation_date(db_path)
    except (ValueError, sqlite3.Error) as err:
        return {"ok": False, "error": str(err)}
    rows, used = [], set()
    records = mv.to_dict("records")
    for i, m in enumerate(records):
        if m["id_movement"] in used:
            continue
        kind, route = m["movement_type"], locations.get(m["id_department"], m["id_department"])
        if kind in ("TRANSFER_OUT", "TRANSFER_IN"):
            other_kind = "TRANSFER_IN" if kind == "TRANSFER_OUT" else "TRANSFER_OUT"
            pair = next((o for o in records[i + 1:] if o["movement_type"] == other_kind
                         and o["id_movement"] not in used and o["reference"] == m["reference"]
                         and o["id_med"] == m["id_med"] and o["quantity"] == m["quantity"]), None)
            if pair is not None:
                used.add(pair["id_movement"])
                src, dst = (m, pair) if kind == "TRANSFER_OUT" else (pair, m)
                route = (f"{locations.get(src['id_department'], src['id_department'])} → "
                         f"{locations.get(dst['id_department'], dst['id_department'])}")
        elif kind == "DELIVERY":
            route = f"{SUPPLIER} → {route}"
        day = day_number(m["movement_date"],
                         config_value("SIMULATION_START", db_path) or initial_simulation_date())
        rows.append({"id_movement": m["id_movement"], "type": MOVEMENT_LABELS.get(kind, kind), "kind": kind,
                     "time": (f"J{day} " if day else "") + str(m["timestamp"])[11:16],
                     "medication": meds.get(m["id_med"], (m["id_med"], ""))[0], "route": route,
                     "quantity": int(m["quantity"])})
        if len(rows) >= limit:
            break
    return {"ok": True, "rows": rows, "simulation_date": sim}


def agent_messages(limit=30, db_path=DB_PATH):
    """The latest history events as agent messages (most recent first). Text = the agents' own
    'details' field: nothing is invented."""
    status = database_status(db_path)
    if not status["ok"]:
        return {"ok": False, "error": status["message"]}
    try:
        df = _read("SELECT id_event, timestamp, event_type, details FROM history "
                   "ORDER BY timestamp DESC, id_event DESC LIMIT ?", (int(limit),), db_path=db_path)
    except (ValueError, sqlite3.Error) as err:
        return {"ok": False, "error": str(err)}
    rows = []
    meds, locations = _names(db_path)
    for e in df.to_dict("records"):
        ini, who, tag, tone = HISTORY_MESSAGES.get(e["event_type"], ("Sy", "Système", "INFO", "info"))
        text = str(e["details"] or "")
        if e["event_type"] == "REQUEST_REJECTED":          # 'reason. Données reçues : {python dict}'
            text = _rejected_request_text(text, meds, locations)
        rows.append({"id_event": e["id_event"], "time": str(e["timestamp"])[11:16], "ini": ini, "who": who,
                     "tag": tag, "tone": tone, "text": text,
                     "plain": plain.explain(e["event_type"], str(e["details"] or ""), meds, locations)})
    return {"ok": True, "rows": rows}


def _rejected_request_text(details, meds, locations):
    """'Quantité invalide. Données reçues : {...}' -> 'R006 refusée à l’entrée : Quantité invalide
    (Oméprazole, Réanimation, quantité -2).' Same facts, readable; the raw text if it cannot be read."""
    reason, _, raw = details.partition("Données reçues : ")
    try:
        got = ast.literal_eval(raw) if raw else None
    except (ValueError, SyntaxError):
        got = None
    if not isinstance(got, dict):
        return details
    med = meds.get(got.get("id_med"), (got.get("id_med") or "médicament ?", ""))[0]
    loc = locations.get(got.get("id_department"), got.get("id_department") or "lieu ?")
    return (f"{got.get('id_request') or 'Demande'} refusée à l’entrée : {reason.strip().rstrip('.')} "
            f"({med}, {loc}, quantité {got.get('quantity')}).")


def next_medication_id(db_path=DB_PATH):
    """Identifier the next new medicine will get: 'M' + (largest number + 1), 3 digits minimum."""
    meds = _read("SELECT id_med FROM medication", db_path=db_path)["id_med"]
    nums = [int(m[1:]) for m in meds if isinstance(m, str) and m[:1] == "M" and m[1:].isdigit()]
    return f"M{(max(nums) if nums else 0) + 1:03d}"


def expired_batches(id_med, id_department, db_path=DB_PATH):
    """Lots of this medicine and location that are expired at the simulation date and not empty
    (the ones 'Destruction des périmés' would discard). [{id_batch, batch_number, quantity, expiry_date}]."""
    sim = simulation_date(db_path)
    df = _read("SELECT id_batch, batch_number, quantity, expiry_date FROM stock_batch WHERE id_med = ? "
               "AND id_department = ? AND quantity > 0 AND expiry_date < ? ORDER BY expiry_date, id_batch",
               (id_med, id_department, sim), db_path)
    return df.to_dict("records")


def hospital_view(rows, id_med, db_path=DB_PATH):
    """One entry per location for the medicine shown in the hospital: usable stock, thresholds,
    state (same rule as the Stock page) and the open request of this location, if any.
    rows = stock_page_data()["rows"] (already read for the page)."""
    if rows is None or rows.empty or id_med is None:
        return {}
    pending = _read("SELECT id_request, id_department FROM request WHERE id_med = ? AND status IN "
                    "('pending', 'partially_fulfilled') ORDER BY timestamp, id_request", (id_med,), db_path)
    open_req = {}
    for r in pending.itertuples():
        open_req.setdefault(r.id_department, r.id_request)
    out = {}
    for r in rows[rows["id_med"] == id_med].itertuples():
        out[r.id_department] = {"location": r.location, "unit": r.unit, "stock": r.non_expired_stock,
                                "min": r.min_stock, "max": r.max_stock, "safety": r.safety_stock,
                                "alert_types": r.alert_types, "request": open_req.get(r.id_department)}
    return out


def batch_count(id_med, id_department, db_path=DB_PATH):
    """Number of lots (any quantity) of this medicine and location: used for the default lot number."""
    return int(_read("SELECT COUNT(*) AS n FROM stock_batch WHERE id_med = ? AND id_department = ?",
                     (id_med, id_department), db_path).n.iloc[0])
