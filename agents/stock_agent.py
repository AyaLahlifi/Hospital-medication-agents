import argparse
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from config import DATA_DIR, DB_PATH, RESULTS_DIR, SCENARIOS

ALERT_COLUMNS = ["alert_type", "id_med", "id_department", "id_batch", "quantity", "message"]
KEY = ["id_med", "id_department"]
KNOWN_TRANSFER_RULES = {"autorise", "chaine_du_froid_obligatoire", "double_validation_pharmacien"}


# ================================================================ PARTIE 1 : base de données
SCHEMA = """
CREATE TABLE IF NOT EXISTS medication (
    id_med TEXT PRIMARY KEY NOT NULL, nom_reference TEXT NOT NULL,
    INN_substance_active TEXT NOT NULL, forme TEXT NOT NULL, dosage TEXT NOT NULL,
    unite_stock TEXT NOT NULL, categorie TEXT, source_verification TEXT, notes TEXT,
    specialite_exemple_maroc TEXT, code_ATC TEXT, conditionnement TEXT,
    regime_reglementaire TEXT, stockage TEXT, transfert_inter_services TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS department (
    id_department TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL,
    location_type TEXT NOT NULL, description TEXT);

CREATE TABLE IF NOT EXISTS stock_batch (
    id_batch TEXT PRIMARY KEY NOT NULL, id_med TEXT NOT NULL, id_department TEXT NOT NULL,
    batch_number TEXT NOT NULL, quantity INTEGER NOT NULL CHECK (quantity >= 0),
    expiry_date TEXT NOT NULL,
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_department) REFERENCES department(id_department));

CREATE TABLE IF NOT EXISTS threshold (
    id_med TEXT NOT NULL, id_department TEXT NOT NULL, min_stock INTEGER NOT NULL,
    max_stock INTEGER NOT NULL, safety_stock INTEGER NOT NULL,
    PRIMARY KEY (id_med, id_department),
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_department) REFERENCES department(id_department),
    CHECK (0 <= safety_stock AND safety_stock <= min_stock AND min_stock <= max_stock));

CREATE TABLE IF NOT EXISTS expected_need (
    id_need TEXT PRIMARY KEY NOT NULL, id_med TEXT NOT NULL, id_department TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity >= 0), expected_date TEXT NOT NULL,
    scenario TEXT NOT NULL CHECK (scenario IN ('low', 'expected', 'high')),
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_department) REFERENCES department(id_department),
    UNIQUE (id_med, id_department, expected_date, scenario));

CREATE TABLE IF NOT EXISTS request (
    id_request TEXT PRIMARY KEY NOT NULL, id_med TEXT NOT NULL, id_department TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    urgency TEXT NOT NULL CHECK (urgency IN ('critical', 'high', 'normal', 'low')),
    timestamp TEXT NOT NULL, status TEXT NOT NULL, test_note TEXT,
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_department) REFERENCES department(id_department));

CREATE TABLE IF NOT EXISTS recommendation (
    id_reco TEXT PRIMARY KEY NOT NULL, id_request TEXT NOT NULL, source TEXT NOT NULL,
    destination TEXT NOT NULL, id_med TEXT NOT NULL, id_batch TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0), rules_applied TEXT NOT NULL,
    status TEXT NOT NULL,
    FOREIGN KEY (id_request) REFERENCES request(id_request),
    FOREIGN KEY (source) REFERENCES department(id_department),
    FOREIGN KEY (destination) REFERENCES department(id_department),
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_batch) REFERENCES stock_batch(id_batch),
    CHECK (source <> destination));

CREATE TABLE IF NOT EXISTS history (
    id_event TEXT PRIMARY KEY NOT NULL, timestamp TEXT NOT NULL, event_type TEXT NOT NULL,
    details TEXT NOT NULL, decision TEXT, stock_change_reference TEXT);

CREATE TABLE IF NOT EXISTS config (
    parameter TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL, description TEXT);

CREATE TABLE IF NOT EXISTS priority_rules (
    urgency TEXT PRIMARY KEY NOT NULL,
    priority_rank INTEGER NOT NULL UNIQUE CHECK (priority_rank > 0),
    rule_description TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS transfer_cost (
    source TEXT NOT NULL, destination TEXT NOT NULL,
    cout INTEGER NOT NULL CHECK (cout >= 0),
    minutes_estimees INTEGER NOT NULL CHECK (minutes_estimees >= 0),
    PRIMARY KEY (source, destination),
    FOREIGN KEY (source) REFERENCES department(id_department),
    FOREIGN KEY (destination) REFERENCES department(id_department),
    CHECK (source <> destination));
"""

# Ordre compatible avec les clés étrangères
INITIAL_TABLES = ["medication", "department", "config", "priority_rules", "threshold",
                  "stock_batch", "expected_need", "transfer_cost"]


def read_csv(name):
    return pd.read_csv(DATA_DIR / f"{name}.csv", encoding="utf-8-sig")


def table_is_empty(conn, table):
    # `table` vient d'une liste fixe du programme, jamais d'une saisie utilisateur
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def import_initial_tables(conn):
    for name in INITIAL_TABLES:
        if not table_is_empty(conn, name):
            print(f"{name}: table déjà remplie")
            continue
        df = read_csv(name)
        if name == "stock_batch":
            pd.to_datetime(df["expiry_date"], format="%Y-%m-%d")      # erreur si format invalide
        if name == "expected_need":
            pd.to_datetime(df["expected_date"], format="%Y-%m-%d")
        df.to_sql(name, conn, if_exists="append", index=False)
        print(f"{name}: {len(df)} lignes importées")


def import_requests(conn):
    """Importe les demandes de quantité > 0 ; trace les autres dans history (scénario S10)."""
    req = read_csv("request")
    pd.to_datetime(req["timestamp"], format="%Y-%m-%dT%H:%M:%S")
    valid, rejected = req[req["quantity"] > 0], req[req["quantity"] <= 0]
    print(f"Demandes valides : {len(valid)} | rejetées : {len(rejected)}")

    if table_is_empty(conn, "request"):
        valid.to_sql("request", conn, if_exists="append", index=False)

    for row in rejected.to_dict("records"):        # accès par NOM de colonne, pas par position
        event_id = f"IMPORT_REJECT_{row['id_request']}"
        exists = conn.execute("SELECT 1 FROM history WHERE id_event = ?", (event_id,)).fetchone()
        if exists is None:
            conn.execute(
                "INSERT INTO history (id_event, timestamp, event_type, details, decision, "
                "stock_change_reference) VALUES (?, ?, ?, ?, ?, ?)",
                (event_id, row["timestamp"], "REQUEST_REJECTED",
                 f"Quantité invalide. Données reçues : {row}", "rejected", None))


def check_integrity(conn):
    for table in INITIAL_TABLES + ["request", "recommendation", "history"]:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table}: {n}")
    problems = conn.execute("PRAGMA foreign_key_check").fetchall()
    print("Références invalides :", problems)
    return not problems

def seed_database(reset=False):
    """Crée la base et importe les CSV (tout ou rien)."""
    if reset and DB_PATH.exists():
        DB_PATH.unlink()
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            conn.executescript(SCHEMA)
            import_initial_tables(conn)
            import_requests(conn)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        ok = check_integrity(conn)
    print("Base prête :", DB_PATH if ok else "ERREURS DÉTECTÉES")


# ================================================================ PARTIE 2 : définition partagée
def transferable_surplus(eligible_available, safety_stock, reserved_needs):
    """Surplus transférable = max(0, stock éligible - stock de sécurité - besoins réservés)."""
    return max(0, eligible_available - safety_stock - reserved_needs)

# ================================================================ PARTIE 3 : Stock Agent
# ---------------------------------------------------------------- chargement
def load_state(db_path=DB_PATH):
    """Lit un instantané de la base (aucune écriture)."""
    with closing(sqlite3.connect(db_path)) as conn:
        lots = pd.read_sql_query(
            "SELECT id_batch, id_med, id_department, batch_number, quantity, expiry_date "
            "FROM stock_batch", conn)
        thresholds = pd.read_sql_query(
            "SELECT id_med, id_department, min_stock, max_stock, safety_stock FROM threshold", conn)
        needs = pd.read_sql_query(
            "SELECT id_med, id_department, quantity, expected_date, scenario FROM expected_need", conn)
        medications = pd.read_sql_query(
            "SELECT id_med, unite_stock AS unit, transfert_inter_services AS transfer_rule "
            "FROM medication", conn)
        cfg = dict(conn.execute("SELECT parameter, value FROM config").fetchall())
    return {
        "lots": lots, "thresholds": thresholds, "needs": needs, "medications": medications,
        "sim_date_text": cfg["SIMULATION_DATE"],
        "sim_date": pd.to_datetime(cfg["SIMULATION_DATE"]),
        "near_expiry_days": int(cfg["NEAR_EXPIRY_DAYS"]),
        "horizon_days": int(cfg["PLANNING_HORIZON_DAYS"]),
    }


# ---------------------------------------------------------------- alertes
def expiry_alerts(lots, sim_date, near_expiry_days):
    """EXPIRED si jours < 0 ; NEAR_EXPIRY si 0 <= jours <= fenêtre. Ignore les lots vides."""
    df = lots[lots["quantity"] > 0].copy()
    df["days"] = (pd.to_datetime(df["expiry_date"]) - sim_date).dt.days
    df = df[df["days"] <= near_expiry_days]
    df["alert_type"] = np.where(df["days"] < 0, "EXPIRED", "NEAR_EXPIRY")
    df["message"] = "Expiry date: " + df["expiry_date"] + "; days remaining: " + df["days"].astype(str)
    return df[ALERT_COLUMNS].reset_index(drop=True)


def stock_summary(lots, thresholds, sim_date):
    """Une ligne par (médicament, emplacement) de `threshold` : stock enregistré et non périmé."""
    lots = lots.assign(expiry=pd.to_datetime(lots["expiry_date"]))
    recorded = lots.groupby(KEY)["quantity"].sum().rename("recorded_stock").reset_index()
    valid = (lots[lots["expiry"] >= sim_date].groupby(KEY)["quantity"].sum()
             .rename("non_expired_stock").reset_index())
    out = thresholds.merge(recorded, on=KEY, how="left").merge(valid, on=KEY, how="left")
    out[["recorded_stock", "non_expired_stock"]] = (
        out[["recorded_stock", "non_expired_stock"]].fillna(0).astype(int))
    return out[KEY + ["recorded_stock", "non_expired_stock", "min_stock", "max_stock", "safety_stock"]]


def threshold_alerts(summary):
    """SHORTAGE si stock non périmé < minimum ; OVERSTOCK si > maximum (égalité : pas d'alerte)."""
    def build(mask, kind, label, col):
        d = summary[mask].copy()
        d["alert_type"], d["id_batch"] = kind, ""
        d["quantity"] = d["non_expired_stock"]
        d["message"] = ("Non-expired stock: " + d["non_expired_stock"].astype(str)
                        + f"; {label}: " + d[col].astype(str))
        return d[ALERT_COLUMNS]

    short = build(summary["non_expired_stock"] < summary["min_stock"], "SHORTAGE", "minimum", "min_stock")
    over = build(summary["non_expired_stock"] > summary["max_stock"], "OVERSTOCK", "maximum", "max_stock")
    return pd.concat([short, over], ignore_index=True)


def all_alerts(summary, lots, sim_date, sim_date_text, near_expiry_days):
    alerts = pd.concat([threshold_alerts(summary), expiry_alerts(lots, sim_date, near_expiry_days)],
                       ignore_index=True)
    alerts["agent"] = "StockAgent"
    alerts["simulation_date"] = sim_date_text
    return alerts


# ---------------------------------------------------------------- surplus
def select_needs(needs, scenario, sim_date, horizon_days):
    """Besoins du scénario choisi dont la date est dans [sim_date, sim_date + horizon]."""
    end = sim_date + pd.Timedelta(days=horizon_days)
    dates = pd.to_datetime(needs["expected_date"])
    mask = (needs["scenario"] == scenario) & (dates >= sim_date) & (dates <= end)
    return needs.loc[mask, KEY + ["quantity", "expected_date"]].reset_index(drop=True)


def potential_surplus(summary, selected_needs, medications, scenario, sim_date_text, end_date_text):
    """Surplus = max(0, non_expired - safety - reserved). NA si aucun besoin n'est connu."""
    reserved = (selected_needs.groupby(KEY)["quantity"].sum().rename("reserved_need").reset_index())
    out = (summary.merge(reserved, on=KEY, how="left").merge(medications, on="id_med", how="left"))
    out["transfer_rule"] = out["transfer_rule"].fillna("MISSING_RULE")
    out["reserved_need"] = out["reserved_need"].astype("Int64")
    out["potential_surplus"] = pd.array(
        [None if pd.isna(r) else transferable_surplus(s, sf, int(r))
         for s, sf, r in zip(out["non_expired_stock"], out["safety_stock"], out["reserved_need"])],
        dtype="Int64")
    out["scenario"], out["simulation_date"], out["planning_end_date"] = scenario, sim_date_text, end_date_text
    return out[["id_med", "id_department", "unit", "non_expired_stock", "safety_stock",
                "reserved_need", "potential_surplus", "transfer_rule",
                "scenario", "simulation_date", "planning_end_date"]]


def check_before_export(summary, availability):
    """Retourne la liste des problèmes bloquants (liste vide = export autorisé)."""
    problems = []
    if len(availability) != len(summary):
        problems.append("nombre de résultats incorrect")
    if availability["reserved_need"].isna().any():
        problems.append("prévisions manquantes")
    if not set(availability["transfer_rule"]) <= KNOWN_TRANSFER_RULES:
        problems.append("conditions de transfert inconnues")
    return problems


# ---------------------------------------------------------------- orchestration
def run_scenario(scenario="expected", export=True, db_path=DB_PATH):
    state = load_state(db_path)
    sim, horizon = state["sim_date"], state["horizon_days"]
    end_text = str((sim + pd.Timedelta(days=horizon)).date())

    summary = stock_summary(state["lots"], state["thresholds"], sim)
    alerts = all_alerts(summary, state["lots"], sim, state["sim_date_text"], state["near_expiry_days"])
    needs = select_needs(state["needs"], scenario, sim, horizon)
    availability = potential_surplus(summary, needs, state["medications"], scenario,
                                     state["sim_date_text"], end_text)

    problems = check_before_export(summary, availability)
    if export:
        if problems:
            raise ValueError("Export bloqué : " + "; ".join(problems))
        folder = RESULTS_DIR / f"{state['sim_date_text']}_{scenario}"
        folder.mkdir(parents=True, exist_ok=True)
        for name, df in {"stock_summary": summary, "stock_alerts": alerts,
                         "potential_surplus": availability, "selected_needs": needs}.items():
            df.to_csv(folder / f"{name}.csv", index=False, encoding="utf-8-sig")
        print("Résultats exportés dans :", folder)
    return {"summary": summary, "alerts": alerts, "needs": needs,
            "availability": availability, "problems": problems}


# ================================================================ lancement
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="reconstruit la base depuis les CSV")
    seed_database(reset=parser.parse_args().reset)
    for sc in SCENARIOS:
        res = run_scenario(sc)
        print(sc, "->", res["alerts"]["alert_type"].value_counts().to_dict())