import argparse
import itertools
import sqlite3
from contextlib import closing
from datetime import datetime

import numpy as np
import pandas as pd

from config import DATA_DIR, DB_PATH, RESULTS_DIR, SCENARIOS

ALERT_COLUMNS = ["alert_type", "id_med", "id_department", "id_batch", "quantity",
                 "threshold", "gap", "expiry_date", "days_remaining", "message"]
KEY = ["id_med", "id_department"]
KNOWN_TRANSFER_RULES = {"autorise", "chaine_du_froid_obligatoire", "double_validation_pharmacien"}


# ================================================================ PARTIE 1 : base de données
SCHEMA = """
CREATE TABLE IF NOT EXISTS medication (
    id_med TEXT PRIMARY KEY NOT NULL, 
    nom_reference TEXT NOT NULL,
    INN_substance_active TEXT NOT NULL, 
    forme TEXT NOT NULL, dosage TEXT NOT NULL,
    unite_stock TEXT NOT NULL, categorie TEXT, 
    source_verification TEXT, notes TEXT,
    specialite_exemple_maroc TEXT, 
    code_ATC TEXT, conditionnement TEXT,
    regime_reglementaire TEXT, 
    stockage TEXT, 
    transfert_inter_services TEXT NOT NULL);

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
    source TEXT,           -- NULL = besoin déclaré (CSV) ; 'forecast_history' / 'forecast_declared' = Forecast Agent
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_department) REFERENCES department(id_department),
    UNIQUE (id_med, id_department, expected_date, scenario, source));

-- Registre de tous les mouvements de stock (le « grand livre ») : chaque entrée / sortie datée.
CREATE TABLE IF NOT EXISTS stock_movement (
    id_movement TEXT PRIMARY KEY NOT NULL, timestamp TEXT NOT NULL, movement_date TEXT NOT NULL,
    movement_type TEXT NOT NULL CHECK (movement_type IN
        ('DELIVERY', 'EXIT', 'DISPOSAL', 'TRANSFER_OUT', 'TRANSFER_IN')),
    id_med TEXT NOT NULL, id_department TEXT NOT NULL, id_batch TEXT,
    quantity INTEGER NOT NULL CHECK (quantity > 0), reference TEXT, entered_by TEXT,
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_department) REFERENCES department(id_department));

-- Besoins CONNUS à l'avance (traitements en cours, opérations programmées, admissions prévues).
CREATE TABLE IF NOT EXISTS planned_need (
    id_plan TEXT PRIMARY KEY NOT NULL, id_med TEXT NOT NULL, id_department TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0), need_date TEXT NOT NULL, reason TEXT NOT NULL,
    entered_by TEXT, timestamp TEXT NOT NULL,
    FOREIGN KEY (id_med) REFERENCES medication(id_med),
    FOREIGN KEY (id_department) REFERENCES department(id_department));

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

def seed_database(reset=False, db_path=DB_PATH):
    """Crée la base et importe les CSV (tout ou rien)."""
    if reset and db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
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
    print("Base prête :", db_path if ok else "ERREURS DÉTECTÉES")


# ================================================================ PARTIE 2 : définition partagée
def transferable_surplus(eligible_available, safety_stock, reserved_needs):
    """Surplus transférable = max(0, stock éligible - stock de sécurité - besoins réservés)."""
    return max(0, eligible_available - safety_stock - reserved_needs)

# ================================================================ PARTIE 2b : format de message partagé (5.1)
# Tous les agents échangent des dictionnaires créés par make_message().
#   msg_type : ALERT | REQUEST | CANDIDATE | REJECTION | RECOMMENDATION | ESCALATION
#   status   : open | pending | proposed | approved | rejected | escalated
#   source / destination : emplacements du transfert. Pour une ALERT, `source` = emplacement concerné.
#   rules_applied : liste de codes de RULE_CODES ; reason : motif court (ex. SHORTAGE, HC_EXPIRED_BATCH)
#   details : dictionnaire libre pour les valeurs chiffrées (seuil, écart, jours restants...)
MESSAGE_FIELDS = ["msg_id", "timestamp", "sender", "receiver", "msg_type",
                  "id_request", "id_med", "forme", "dosage",
                  "source", "destination", "id_batch", "quantity", "expiry_date",
                  "urgency", "status", "rules_applied", "reason", "details"]
MSG_TYPES = ("ALERT", "REQUEST", "CANDIDATE", "REJECTION", "RECOMMENDATION", "ESCALATION")
STATUSES = ("open", "pending", "proposed", "approved", "rejected", "escalated")

RULE_CODES = {
    # contraintes dures (5.2, niveau 1) : jamais contournées, même pour une demande critique
    "HC_EXPIRED_BATCH": "Lot périmé : exclu de tout transfert",
    "HC_QUANTITY_EXCEEDS_BATCH": "Quantité supérieure à celle du lot",
    "HC_SOURCE_SAFETY_STOCK": "Le transfert entamerait le stock de sécurité de la source",
    "HC_SOURCE_RESERVED_NEED": "Le transfert entamerait les besoins réservés de la source",
    "HC_NO_SURPLUS": "Aucun surplus transférable à la source",
    "HC_SAME_SOURCE_DEST": "Source et destination identiques",
    "HC_TRANSFER_RULE": "Condition de transfert (chaîne du froid / double validation) non satisfaite",
    "HC_RISKY_UNDER_HIGH_DEMAND": "Sûr en demande faible mais non sûr en demande forte (S15)",
    # priorité, expiration, coût (5.2, niveaux 2 à 4)
    "PRIORITY_RANK": "Ordre de traitement selon priority_rules",
    "EXPIRY_FEFO": "Lot qui expire le plus tôt préféré",
    "COST_TIEBREAK": "Plan le moins coûteux / avec le moins de transferts",
    # escalade
    "ESCALATE_CENTRAL_PHARMACY": "Aucun service ne peut fournir : pharmacie centrale consultée",
    "ESCALATE_REPLENISHMENT": "Aucun stock éligible : besoin de réapprovisionnement enregistré",
    # alertes
    "R_SHORTAGE_BELOW_MIN": "Stock non périmé inférieur au minimum",
    "R_OVERSTOCK_ABOVE_MAX": "Stock non périmé supérieur au maximum",
    "R_BATCH_EXPIRED": "Lot périmé à la date de simulation",
    "R_NEAR_EXPIRY": "Lot proche de la péremption",
    "R_EARLY_SHORTAGE": "Stock après besoins réservés inférieur au niveau requis",
}
ALERT_RULES = {"SHORTAGE": "R_SHORTAGE_BELOW_MIN", "OVERSTOCK": "R_OVERSTOCK_ABOVE_MAX",
               "EXPIRED": "R_BATCH_EXPIRED", "NEAR_EXPIRY": "R_NEAR_EXPIRY"}
_message_counter = itertools.count(1)


def make_message(**fields):
    """Construit un message conforme à 5.1 : tous les champs présents (None si absents),
    champs inconnus / types / statuts / codes de règle invalides refusés."""
    unknown = set(fields) - set(MESSAGE_FIELDS)
    if unknown:
        raise ValueError(f"Champs inconnus : {sorted(unknown)}")
    msg = {f: fields.get(f) for f in MESSAGE_FIELDS}
    if msg["msg_type"] not in MSG_TYPES:
        raise ValueError(f"msg_type invalide : {msg['msg_type']}")
    if msg["status"] is not None and msg["status"] not in STATUSES:
        raise ValueError(f"status invalide : {msg['status']}")
    rules = msg["rules_applied"]
    if rules is not None:
        rules = [rules] if isinstance(rules, str) else list(rules)
        bad = [r for r in rules if r not in RULE_CODES]
        if bad:
            raise ValueError(f"Codes de règle inconnus : {bad}")
        msg["rules_applied"] = rules
    msg["msg_id"] = msg["msg_id"] or f"MSG_{next(_message_counter):06d}"
    msg["timestamp"] = msg["timestamp"] or _now()
    return msg


def _py(value):
    """Valeur Python simple (None au lieu de NaN, int au lieu de numpy.int64)."""
    if value is None or (not isinstance(value, str) and pd.isna(value)):
        return None
    return value.item() if hasattr(value, "item") else value


def alerts_to_messages(alerts, catalogue, timestamp=None):
    """Convertit le tableau d'alertes du Stock Agent en messages ALERT."""
    cat = catalogue.set_index("id_med")
    messages = []
    for r in alerts.to_dict("records"):
        messages.append(make_message(
            msg_type="ALERT", sender="StockAgent", receiver="ALL", timestamp=timestamp,
            id_med=r["id_med"], forme=cat.at[r["id_med"], "forme"], dosage=cat.at[r["id_med"], "dosage"],
            source=r["id_department"], id_batch=_py(r["id_batch"]) or None,
            quantity=_py(r["quantity"]), expiry_date=_py(r["expiry_date"]), status="open",
            rules_applied=[ALERT_RULES[r["alert_type"]]], reason=r["alert_type"],
            details={"threshold": _py(r["threshold"]), "gap": _py(r["gap"]),
                     "days_remaining": _py(r["days_remaining"]), "text": r["message"]}))
    return messages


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
            "SELECT id_med, id_department, quantity, expected_date, scenario, "
            "COALESCE(source, 'declared') AS source FROM expected_need", conn)
        medications = pd.read_sql_query(
            "SELECT id_med, unite_stock AS unit, transfert_inter_services AS transfer_rule "
            "FROM medication", conn)
        catalogue = pd.read_sql_query("SELECT id_med, forme, dosage FROM medication", conn)
        cfg = dict(conn.execute("SELECT parameter, value FROM config").fetchall())
    return {
        "lots": lots, "thresholds": thresholds, "needs": needs, "medications": medications,
        "catalogue": catalogue,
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
    df["days_remaining"], df["threshold"], df["gap"] = df["days"], near_expiry_days, None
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
        d["quantity"] = d["non_expired_stock"]               # stock constaté (pas l'écart)
        d["threshold"] = d[col]                               # seuil franchi
        d["gap"] = (d["non_expired_stock"] - d[col]).abs()    # manque (pénurie) ou excès (surstock)
        d["expiry_date"], d["days_remaining"] = None, None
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
    """Besoins du scénario choisi dont la date est dans [sim_date, sim_date + horizon].
    Si le Forecast Agent a produit une prévision pour un (médicament, lieu), elle remplace les
    besoins déclarés de ce couple (pas de double comptage)."""
    end = sim_date + pd.Timedelta(days=horizon_days)
    dates = pd.to_datetime(needs["expected_date"])
    sel = needs[(needs["scenario"] == scenario) & (dates >= sim_date) & (dates <= end)]
    if "source" in sel.columns:
        is_fc = sel["source"].fillna("declared").str.startswith("forecast")
        fc_pairs = set(map(tuple, sel.loc[is_fc, KEY].values))
        keep = is_fc | ~sel[KEY].apply(tuple, axis=1).isin(fc_pairs)
        sel = sel[keep]
    return sel[KEY + ["quantity", "expected_date"]].reset_index(drop=True)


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
            "availability": availability, "problems": problems,
            "messages": alerts_to_messages(alerts, state["catalogue"])}


# ================================================================ PARTIE 4 : fonctions pour les autres agents
VALID_URGENCIES = ("critical", "high", "normal", "low")   # repli si priority_rules est vide
DEFAULT_SAFETY_SCENARIO = "expected"                       # repli si config.SAFETY_CHECK_SCENARIO absent
RULE_ALLOWED = "autorise"                                  # seule condition de transfert sans confirmation


def _connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _next_id(conn, table, column, prefix):
    """Prochain identifiant : prefix + (plus grand numéro existant + 1), ex. R019, REC001, EVT_000001."""
    width = 6 if prefix == "EVT_" else 3
    last = conn.execute(
        f"SELECT MAX(CAST(SUBSTR({column}, {len(prefix) + 1}) AS INTEGER)) FROM {table} "
        f"WHERE {column} LIKE ?", (prefix + "%",)).fetchone()[0]
    return f"{prefix}{(last or 0) + 1:0{width}d}"


def _log(conn, event_type, details, decision=None, stock_change_reference=None, timestamp=None):
    """Écrit un événement dans history (sans commit : l'appelant décide)."""
    event_id = _next_id(conn, "history", "id_event", "EVT_")
    conn.execute(
        "INSERT INTO history (id_event, timestamp, event_type, details, decision, "
        "stock_change_reference) VALUES (?, ?, ?, ?, ?, ?)",
        (event_id, timestamp or _now(), event_type, details, decision, stock_change_reference))
    return event_id


def log_event(event_type, details, decision=None, stock_change_reference=None,
              timestamp=None, db_path=DB_PATH):
    """FR-13 : enregistre un événement (demande, proposition, décision...) dans history."""
    with closing(_connect(db_path)) as conn:
        event_id = _log(conn, event_type, details, decision, stock_change_reference, timestamp)
        conn.commit()
    return event_id


def _config_value(conn, parameter, default=None):
    row = conn.execute("SELECT value FROM config WHERE parameter = ?", (parameter,)).fetchone()
    return row[0] if row else default


def _valid_urgencies(conn):
    """Urgences autorisées = celles de la table priority_rules (règle configurable, FR-05)."""
    rows = [r[0] for r in conn.execute("SELECT urgency FROM priority_rules").fetchall()]
    return tuple(rows) or VALID_URGENCIES


def _source_surplus(conn, id_med, id_department, scenario):
    """Surplus transférable ACTUEL d'un emplacement (même définition que potential_surplus, §6.2)."""
    sim_date = _config_value(conn, "SIMULATION_DATE")
    horizon = int(_config_value(conn, "PLANNING_HORIZON_DAYS", 0))
    end_date = str((pd.to_datetime(sim_date) + pd.Timedelta(days=horizon)).date())
    available = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM stock_batch WHERE id_med = ? AND id_department = ? "
        "AND expiry_date >= ?", (id_med, id_department, sim_date)).fetchone()[0]
    row = conn.execute("SELECT safety_stock FROM threshold WHERE id_med = ? AND id_department = ?",
                       (id_med, id_department)).fetchone()
    if row is None:
        raise ValueError(f"Aucun seuil défini pour {id_med} / {id_department}")
    window = ("id_med = ? AND id_department = ? AND scenario = ? AND expected_date >= ? "
              "AND expected_date <= ?")
    args = (id_med, id_department, scenario, sim_date, end_date)
    has_fc = conn.execute(f"SELECT 1 FROM expected_need WHERE {window} AND source LIKE 'forecast%'",
                          args).fetchone() is not None
    origin = "source LIKE 'forecast%'" if has_fc else "source IS NULL"     # même règle que select_needs
    reserved = conn.execute(f"SELECT COALESCE(SUM(quantity), 0) FROM expected_need WHERE {window} "
                            f"AND {origin}", args).fetchone()[0]
    return transferable_surplus(available, row[0], reserved)


def source_surplus(id_med, id_department, scenario=None, db_path=DB_PATH):
    """Surplus transférable actuel (pour les agents Planning / Redistribution).
    Sans `scenario`, utilise le scénario de sécurité configuré (SAFETY_CHECK_SCENARIO)."""
    with closing(_connect(db_path)) as conn:
        scenario = scenario or _config_value(conn, "SAFETY_CHECK_SCENARIO", DEFAULT_SAFETY_SCENARIO)
        return _source_surplus(conn, id_med, id_department, scenario)


def eligible_batches(id_med, id_department, db_path=DB_PATH, min_days_remaining=0):
    """Lots transférables d'un médicament dans un emplacement : quantité > 0, non périmés,
    triés par date de péremption croissante (FEFO : le plus proche de la péremption d'abord).
    `min_days_remaining` permet d'exiger une marge (ex. durée avant livraison)."""
    state = load_state(db_path)
    lots = state["lots"]
    lots = lots[(lots["id_med"] == id_med) & (lots["id_department"] == id_department)
                & (lots["quantity"] > 0)].copy()
    lots["days_remaining"] = (pd.to_datetime(lots["expiry_date"]) - state["sim_date"]).dt.days
    lots = lots[lots["days_remaining"] >= min_days_remaining]
    rule = state["medications"].set_index("id_med")["transfer_rule"].get(id_med, "MISSING_RULE")
    lots["transfer_rule"] = rule              # à faire respecter par l'agent de redistribution
    return lots.sort_values(["expiry_date", "id_batch"]).reset_index(drop=True)


def register_request(id_med, id_department, quantity, urgency, timestamp=None,
                     test_note=None, db_path=DB_PATH):
    """FR-04 / S10 : valide puis enregistre une demande. Une demande invalide est rejetée
    à l'entrée et tracée dans history. Retourne {"accepted": bool, ...}."""
    timestamp = timestamp or _now()
    with closing(_connect(db_path)) as conn:
        reason = None
        try:
            if isinstance(quantity, bool):        # True/False ne sont pas des quantités
                raise TypeError
            qty = int(quantity)
            if qty != quantity:
                raise ValueError
        except (TypeError, ValueError):
            qty, reason = None, "Quantité non entière"
        if reason is None and qty <= 0:
            reason = "Quantité invalide (doit être > 0)"
        elif reason is None and urgency not in _valid_urgencies(conn):
            reason = f"Urgence inconnue : {urgency}"
        elif reason is None and not conn.execute(
                "SELECT 1 FROM medication WHERE id_med = ?", (id_med,)).fetchone():
            reason = f"Médicament inconnu : {id_med}"
        elif reason is None and not conn.execute(
                "SELECT 1 FROM department WHERE id_department = ?", (id_department,)).fetchone():
            reason = f"Emplacement inconnu : {id_department}"

        if reason:
            _log(conn, "REQUEST_REJECTED",
                 f"{reason}. Données reçues : {id_med}, {id_department}, {quantity}, {urgency}",
                 "rejected", None, timestamp)
            conn.commit()
            return {"accepted": False, "reason": reason}

        id_request = _next_id(conn, "request", "id_request", "R")
        conn.execute(
            "INSERT INTO request (id_request, id_med, id_department, quantity, urgency, "
            "timestamp, status, test_note) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
            (id_request, id_med, id_department, qty, urgency, timestamp, test_note))
        _log(conn, "REQUEST_REGISTERED",
             f"{id_request} : {qty} x {id_med} pour {id_department} ({urgency})",
             "pending", None, timestamp)
        conn.commit()
        return {"accepted": True, "id_request": id_request}


def _approved_quantity(conn, id_request):
    return conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM recommendation "
                        "WHERE id_request = ? AND status = 'approved'", (id_request,)).fetchone()[0]


def _validate_against_request(conn, id_request, destination, id_med, quantity):
    """La proposition doit correspondre à la demande et ne pas dépasser sa quantité restante (§6.2)."""
    req = conn.execute("SELECT id_med, id_department, quantity, status FROM request WHERE id_request = ?",
                       (id_request,)).fetchone()
    if req is None:
        raise ValueError(f"Demande inconnue : {id_request}")
    if req[0] != id_med or req[1] != destination:
        raise ValueError("La proposition ne correspond pas au médicament / service de la demande")
    if req[3] in ("fulfilled", "rejected"):
        raise ValueError(f"Demande déjà clôturée (statut : {req[3]})")
    remaining = req[2] - _approved_quantity(conn, id_request)
    if quantity > remaining:
        raise ValueError(f"Quantité ({quantity}) > quantité restante de la demande ({remaining})")


def _validate_transfer(conn, source, destination, id_med, id_batch, quantity):
    """Contraintes DURES vérifiées avant toute écriture (FR-09). Lève ValueError si violées.
    Inclut le surplus de la source (stock de sécurité + besoins réservés) : vérifié à la
    proposition ET de nouveau à l'approbation, sur le stock du moment."""
    if source == destination:
        raise ValueError("Source et destination identiques")
    if isinstance(quantity, bool) or int(quantity) != quantity or quantity <= 0:
        raise ValueError("La quantité transférée doit être un entier > 0")
    batch = conn.execute(
        "SELECT id_med, id_department, quantity, expiry_date FROM stock_batch WHERE id_batch = ?",
        (id_batch,)).fetchone()
    if batch is None:
        raise ValueError(f"Lot inconnu : {id_batch}")
    if batch[0] != id_med or batch[1] != source:
        raise ValueError("Le lot ne correspond pas au médicament / à la source indiqués")
    if quantity > batch[2]:
        raise ValueError(f"Quantité demandée ({quantity}) > quantité du lot ({batch[2]})")
    sim_date = conn.execute("SELECT value FROM config WHERE parameter = 'SIMULATION_DATE'").fetchone()[0]
    if batch[3] < sim_date:                    # format AAAA-MM-JJ : la comparaison de texte est correcte
        raise ValueError(f"Lot périmé ({batch[3]}) : transfert interdit")
    scenario = _config_value(conn, "SAFETY_CHECK_SCENARIO", DEFAULT_SAFETY_SCENARIO)
    surplus = _source_surplus(conn, id_med, source, scenario)
    if quantity > surplus:
        raise ValueError(f"Quantité ({quantity}) > surplus transférable de {source} ({surplus}, "
                         f"scénario {scenario}) : stock de sécurité / besoins réservés protégés")


def save_recommendation(id_request, source, destination, id_med, id_batch, quantity,
                        rules_applied, db_path=DB_PATH):
    """Enregistre une proposition (statut 'proposed'). Aucun stock n'est modifié ici."""
    if isinstance(rules_applied, (list, tuple)):
        rules_applied = ", ".join(rules_applied)
    with closing(_connect(db_path)) as conn:
        _validate_against_request(conn, id_request, destination, id_med, quantity)
        _validate_transfer(conn, source, destination, id_med, id_batch, quantity)
        id_reco = _next_id(conn, "recommendation", "id_reco", "REC")
        conn.execute(
            "INSERT INTO recommendation (id_reco, id_request, source, destination, id_med, "
            "id_batch, quantity, rules_applied, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'proposed')",
            (id_reco, id_request, source, destination, id_med, id_batch, int(quantity), rules_applied))
        _log(conn, "RECOMMENDATION_CREATED",
             f"{id_reco} : {quantity} x {id_med}, lot {id_batch}, {source} -> {destination}. "
             f"Règles : {rules_applied}", "proposed", id_reco)
        conn.commit()
    return id_reco


def approve_recommendation(id_reco, handling_confirmed=False, db_path=DB_PATH):
    """FR-12 / S12 : après approbation du pharmacien, met à jour source ET destination en une
    seule transaction (tout ou rien) et journalise. Les contraintes sont revérifiées.
    Pour un médicament dont transfert_inter_services n'est pas 'autorise' (chaîne du froid,
    double validation), le pharmacien doit confirmer explicitement : handling_confirmed=True."""
    with closing(_connect(db_path)) as conn:
        try:
            reco = conn.execute(
                "SELECT id_request, source, destination, id_med, id_batch, quantity, status "
                "FROM recommendation WHERE id_reco = ?", (id_reco,)).fetchone()
            if reco is None:
                raise ValueError(f"Proposition inconnue : {id_reco}")
            id_request, source, destination, id_med, id_batch, qty, status = reco
            if status != "proposed":
                raise ValueError(f"Proposition déjà traitée (statut : {status})")
            rule = conn.execute("SELECT transfert_inter_services FROM medication WHERE id_med = ?",
                                (id_med,)).fetchone()[0]
            if rule != RULE_ALLOWED and not handling_confirmed:
                raise ValueError(f"Condition de transfert '{rule}' : confirmation explicite du "
                                 f"pharmacien requise (handling_confirmed=True)")
            _validate_against_request(conn, id_request, destination, id_med, qty)
            _validate_transfer(conn, source, destination, id_med, id_batch, qty)

            conn.execute("UPDATE stock_batch SET quantity = quantity - ? WHERE id_batch = ?", (qty, id_batch))
            number, expiry = conn.execute(
                "SELECT batch_number, expiry_date FROM stock_batch WHERE id_batch = ?", (id_batch,)).fetchone()
            existing = conn.execute(
                "SELECT id_batch FROM stock_batch WHERE id_med = ? AND id_department = ? "
                "AND batch_number = ? AND expiry_date = ?", (id_med, destination, number, expiry)).fetchone()
            if existing:
                conn.execute("UPDATE stock_batch SET quantity = quantity + ? WHERE id_batch = ?",
                             (qty, existing[0]))
            else:
                conn.execute(
                    "INSERT INTO stock_batch (id_batch, id_med, id_department, batch_number, quantity, "
                    "expiry_date) VALUES (?, ?, ?, ?, ?, ?)",
                    (f"{id_batch}-{destination}", id_med, destination, number, qty, expiry))

            sim = _config_value(conn, "SIMULATION_DATE")
            _movement(conn, "TRANSFER_OUT", id_med, source, id_batch, qty, sim, id_reco, "pharmacist")
            _movement(conn, "TRANSFER_IN", id_med, destination, id_batch, qty, sim, id_reco, "pharmacist")
            conn.execute("UPDATE recommendation SET status = 'approved' WHERE id_reco = ?", (id_reco,))
            requested = conn.execute("SELECT quantity FROM request WHERE id_request = ?",
                                     (id_request,)).fetchone()[0]
            new_status = "fulfilled" if _approved_quantity(conn, id_request) >= requested else "partially_fulfilled"
            conn.execute("UPDATE request SET status = ? WHERE id_request = ?", (new_status, id_request))
            confirmation = f" Condition '{rule}' confirmée par le pharmacien." if rule != RULE_ALLOWED else ""
            _log(conn, "TRANSFER_APPROVED",
                 f"{id_reco} : {qty} x {id_med}, lot {id_batch}, {source} -> {destination}. "
                 f"Demande {id_request} : {new_status}.{confirmation}",
                 "approved", f"{id_batch}:{source}->{destination}:{qty}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def reject_recommendation(id_reco, reason="", db_path=DB_PATH):
    """FR-12 / S13 : le pharmacien refuse. Les stocks restent inchangés ; le rejet est journalisé."""
    with closing(_connect(db_path)) as conn:
        status = conn.execute("SELECT status FROM recommendation WHERE id_reco = ?", (id_reco,)).fetchone()
        if status is None:
            raise ValueError(f"Proposition inconnue : {id_reco}")
        if status[0] != "proposed":
            raise ValueError(f"Proposition déjà traitée (statut : {status[0]})")
        conn.execute("UPDATE recommendation SET status = 'rejected' WHERE id_reco = ?", (id_reco,))
        _log(conn, "TRANSFER_REJECTED", f"{id_reco} rejetée. {reason}".strip(), "rejected", id_reco)
        conn.commit()


def recommendation_to_message(id_reco, db_path=DB_PATH):
    """Relit une proposition enregistrée sous forme de message RECOMMENDATION (pour le dashboard)."""
    with closing(_connect(db_path)) as conn:
        row = conn.execute(
            "SELECT r.id_request, r.source, r.destination, r.id_med, r.id_batch, r.quantity, "
            "r.rules_applied, r.status, q.urgency, b.expiry_date, m.forme, m.dosage "
            "FROM recommendation r JOIN request q ON q.id_request = r.id_request "
            "JOIN stock_batch b ON b.id_batch = r.id_batch JOIN medication m ON m.id_med = r.id_med "
            "WHERE r.id_reco = ?", (id_reco,)).fetchone()
    if row is None:
        raise ValueError(f"Proposition inconnue : {id_reco}")
    (id_request, source, destination, id_med, id_batch, quantity,
     rules_text, status, urgency, expiry, forme, dosage) = row
    codes = [c.strip() for c in rules_text.split(",") if c.strip() in RULE_CODES]
    return make_message(
        msg_type="RECOMMENDATION", sender="Coordinator", receiver="Pharmacist",
        id_request=id_request, id_med=id_med, forme=forme, dosage=dosage, source=source,
        destination=destination, id_batch=id_batch, quantity=quantity, expiry_date=expiry,
        urgency=urgency, status=status, rules_applied=codes, reason=id_reco,
        details={"rules_text": rules_text})


# ================================================================ PARTIE 5 : événements saisis par le pharmacien
# Le stock évolue en continu : chaque entrée / sortie est enregistrée dans stock_movement (le registre)
# ET appliquée à stock_batch (l'état actuel), dans la même transaction, avec une trace dans history.
# On ne reconstruit plus la base : seul `db/seed.py --reset` (tests, démo) repart des CSV.
LOCATIONS_REQUIRED = ("D01", "D02", "D03", "D04", "PH01")


def _num_id(conn, table, column, prefix, width):
    """Prochain identifiant numérique pur : B0183, MV000001, PN0001… (ignore les ids composés)."""
    rows = conn.execute(f"SELECT {column} FROM {table} WHERE {column} LIKE ?", (prefix + "%",)).fetchall()
    nums = [int(r[0][len(prefix):]) for r in rows if r[0][len(prefix):].isdigit()]
    return f"{prefix}{(max(nums) if nums else 0) + 1:0{width}d}"


def _movement(conn, kind, id_med, id_department, id_batch, quantity, movement_date, reference=None,
              entered_by=None):
    conn.execute(
        "INSERT INTO stock_movement (id_movement, timestamp, movement_date, movement_type, id_med, "
        "id_department, id_batch, quantity, reference, entered_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (_num_id(conn, "stock_movement", "id_movement", "MV", 6), _now(), movement_date, kind, id_med,
         id_department, id_batch, int(quantity), reference, entered_by))


def _positive_int(value, label="quantité"):
    if isinstance(value, bool) or int(value) != value or int(value) <= 0:
        raise ValueError(f"La {label} doit être un entier > 0")
    return int(value)


def _require(conn, id_med, id_department):
    if not conn.execute("SELECT 1 FROM medication WHERE id_med = ?", (id_med,)).fetchone():
        raise ValueError(f"Médicament inconnu : {id_med} (l'ajouter d'abord avec add_medication)")
    if not conn.execute("SELECT 1 FROM department WHERE id_department = ?", (id_department,)).fetchone():
        raise ValueError(f"Emplacement inconnu : {id_department}")
    if not conn.execute("SELECT 1 FROM threshold WHERE id_med = ? AND id_department = ?",
                        (id_med, id_department)).fetchone():
        raise ValueError(f"Aucun seuil pour {id_med} / {id_department} : définir les seuils d'abord")


def _write(db_path, work):
    """Exécute `work(conn)` en une transaction (tout ou rien)."""
    with closing(_connect(db_path)) as conn:
        try:
            result = work(conn)
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise


def receive_delivery(id_med, id_department, batch_number, quantity, expiry_date, entered_by="pharmacist",
                     db_path=DB_PATH):
    """Livraison du fournisseur (ou retour) : crée le lot, ou complète le même lot déjà présent."""
    qty = _positive_int(quantity)
    expiry = str(pd.to_datetime(expiry_date, format="%Y-%m-%d").date())

    def work(conn):
        _require(conn, id_med, id_department)
        sim = _config_value(conn, "SIMULATION_DATE")
        if expiry <= sim:
            raise ValueError(f"Lot refusé : il expire le {expiry}, avant ou à la date du jour ({sim})")
        row = conn.execute("SELECT id_batch FROM stock_batch WHERE id_med = ? AND id_department = ? AND "
                           "batch_number = ? AND expiry_date = ?",
                           (id_med, id_department, batch_number, expiry)).fetchone()
        if row:
            id_batch = row[0]
            conn.execute("UPDATE stock_batch SET quantity = quantity + ? WHERE id_batch = ?", (qty, id_batch))
        else:
            id_batch = _num_id(conn, "stock_batch", "id_batch", "B", 4)
            conn.execute("INSERT INTO stock_batch (id_batch, id_med, id_department, batch_number, quantity, "
                         "expiry_date) VALUES (?, ?, ?, ?, ?, ?)",
                         (id_batch, id_med, id_department, batch_number, qty, expiry))
        _movement(conn, "DELIVERY", id_med, id_department, id_batch, qty, sim, batch_number, entered_by)
        _log(conn, "DELIVERY_RECEIVED", f"{qty} x {id_med} reçus à {id_department}, lot {batch_number} "
             f"(expire {expiry}) -> {id_batch}", "recorded", id_batch)
        return id_batch
    return _write(db_path, work)


def record_exit(id_med, id_department, quantity, reference=None, entered_by="pharmacist", db_path=DB_PATH):
    """Sortie / consommation (dispensation aux patients) : retire le stock lot par lot, FEFO.
    Ces sorties forment l'historique de consommation utilisé par le Forecast Agent."""
    qty = _positive_int(quantity)

    def work(conn):
        _require(conn, id_med, id_department)
        sim = _config_value(conn, "SIMULATION_DATE")
        lots = conn.execute("SELECT id_batch, quantity FROM stock_batch WHERE id_med = ? AND id_department = ? "
                            "AND quantity > 0 AND expiry_date >= ? ORDER BY expiry_date, id_batch",
                            (id_med, id_department, sim)).fetchall()
        available = sum(q for _, q in lots)
        if qty > available:
            raise ValueError(f"Sortie refusée : {qty} demandés, {available} disponibles (non périmés)")
        left, used = qty, []
        for id_batch, q in lots:
            take = min(q, left)
            conn.execute("UPDATE stock_batch SET quantity = quantity - ? WHERE id_batch = ?", (take, id_batch))
            _movement(conn, "EXIT", id_med, id_department, id_batch, take, sim, reference, entered_by)
            used.append(f"{id_batch}:{take}")
            left -= take
            if left == 0:
                break
        _log(conn, "STOCK_EXIT", f"{qty} x {id_med} sortis de {id_department} ({', '.join(used)})",
             "recorded", reference)
        return used
    return _write(db_path, work)


def discard_batch(id_batch, reason="Lot périmé détruit", entered_by="pharmacist", db_path=DB_PATH):
    """Destruction d'un lot (périmé, abîmé) : la quantité passe à 0, tracée comme DISPOSAL."""
    def work(conn):
        row = conn.execute("SELECT id_med, id_department, quantity FROM stock_batch WHERE id_batch = ?",
                           (id_batch,)).fetchone()
        if row is None:
            raise ValueError(f"Lot inconnu : {id_batch}")
        id_med, id_department, q = row
        if q <= 0:
            raise ValueError(f"Le lot {id_batch} est déjà vide")
        sim = _config_value(conn, "SIMULATION_DATE")
        conn.execute("UPDATE stock_batch SET quantity = 0 WHERE id_batch = ?", (id_batch,))
        _movement(conn, "DISPOSAL", id_med, id_department, id_batch, q, sim, reason, entered_by)
        _log(conn, "BATCH_DISCARDED", f"{id_batch} ({q} x {id_med}, {id_department}) détruit : {reason}",
             "recorded", id_batch)
        return q
    return _write(db_path, work)


def add_planned_need(id_med, id_department, quantity, need_date, reason, entered_by="department",
                     db_path=DB_PATH):
    """Besoin connu à l'avance : traitement en cours, opération programmée, admission prévue."""
    qty = _positive_int(quantity)
    day = str(pd.to_datetime(need_date, format="%Y-%m-%d").date())

    def work(conn):
        _require(conn, id_med, id_department)
        sim = _config_value(conn, "SIMULATION_DATE")
        if day < sim:
            raise ValueError(f"Date passée ({day}) : un besoin planifié doit être aujourd'hui ou plus tard")
        if not str(reason).strip():
            raise ValueError("Indiquer la raison du besoin (ex. 12 opérations programmées)")
        id_plan = _num_id(conn, "planned_need", "id_plan", "PN", 5)
        conn.execute("INSERT INTO planned_need (id_plan, id_med, id_department, quantity, need_date, reason, "
                     "entered_by, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (id_plan, id_med, id_department, qty, day, reason, entered_by, _now()))
        _log(conn, "NEED_PLANNED", f"{qty} x {id_med} prévus pour {id_department} le {day} : {reason}",
             "recorded", id_plan)
        return id_plan
    return _write(db_path, work)


MEDICATION_REQUIRED = ("id_med", "nom_reference", "INN_substance_active", "forme", "dosage", "unite_stock",
                       "transfert_inter_services")


def add_medication(medication, thresholds, db_path=DB_PATH):
    """Nouveau médicament au catalogue + ses seuils pour LES CINQ emplacements (sinon invisible
    pour les agents). `thresholds` = {id_department: (min_stock, max_stock, safety_stock)}."""
    missing = [f for f in MEDICATION_REQUIRED if not str(medication.get(f, "")).strip()]
    if missing:
        raise ValueError(f"Champs obligatoires manquants : {missing}")
    if medication["transfert_inter_services"] not in KNOWN_TRANSFER_RULES:
        raise ValueError(f"Règle de transfert inconnue : {medication['transfert_inter_services']}")
    absent = [d for d in LOCATIONS_REQUIRED if d not in thresholds]
    if absent:
        raise ValueError(f"Seuils manquants pour : {absent}")
    for d, (mn, mx, sf) in thresholds.items():
        if not (0 <= sf <= mn <= mx):
            raise ValueError(f"Seuils invalides pour {d} : il faut 0 <= sécurité <= min <= max")

    def work(conn):
        if conn.execute("SELECT 1 FROM medication WHERE id_med = ?", (medication["id_med"],)).fetchone():
            raise ValueError(f"{medication['id_med']} existe déjà")
        cols = [c[1] for c in conn.execute("PRAGMA table_info(medication)").fetchall()]
        row = {c: medication.get(c) for c in cols}
        conn.execute(f"INSERT INTO medication ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                     [row[c] for c in cols])
        for d, (mn, mx, sf) in thresholds.items():
            conn.execute("INSERT INTO threshold (id_med, id_department, min_stock, max_stock, safety_stock) "
                         "VALUES (?, ?, ?, ?, ?)", (medication["id_med"], d, int(mn), int(mx), int(sf)))
        _log(conn, "MEDICATION_ADDED", f"{medication['id_med']} {medication['nom_reference']} "
             f"{medication['dosage']} ajouté, seuils pour {len(thresholds)} emplacements", "recorded")
        return medication["id_med"]
    return _write(db_path, work)


def advance_day(days=1, db_path=DB_PATH):
    """Fait avancer l'horloge de la simulation : les lots expirent d'eux-mêmes et la fenêtre de
    7 jours avance. Relancer ensuite le Forecast Agent puis les autres agents."""
    n = _positive_int(days, "durée")

    def work(conn):
        old = _config_value(conn, "SIMULATION_DATE")
        new = str((pd.to_datetime(old) + pd.Timedelta(days=n)).date())
        conn.execute("UPDATE config SET value = ? WHERE parameter = 'SIMULATION_DATE'", (new,))
        _log(conn, "CLOCK_ADVANCED", f"Date de simulation {old} -> {new}", "recorded")
        return new
    return _write(db_path, work)


# ================================================================ lancement
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="reconstruit la base depuis les CSV")
    seed_database(reset=parser.parse_args().reset)
    for sc in SCENARIOS:
        res = run_scenario(sc)
        print(sc, "->", res["alerts"]["alert_type"].value_counts().to_dict())