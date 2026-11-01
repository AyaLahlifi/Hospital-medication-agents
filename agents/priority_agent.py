import sqlite3
from contextlib import closing

import pandas as pd

from agents.stock_agent import make_message
from config import DB_PATH

OPEN_STATUSES = ("pending", "partially_fulfilled")      # demandes encore à traiter


def prioritize(requests, rules):
    """Retourne les demandes triées, avec priority_rank, priority_rule et processing_order."""
    out = requests.merge(rules[["urgency", "priority_rank", "rule_description"]], on="urgency", how="left")
    unknown = sorted(out.loc[out["priority_rank"].isna(), "urgency"].unique())
    if unknown:
        raise ValueError(f"Urgence inconnue dans la table priority_rules : {unknown}")
    out = out.rename(columns={"rule_description": "priority_rule"})
    out["priority_rank"] = out["priority_rank"].astype(int)
    out = out.sort_values(["priority_rank", "timestamp", "id_request"], kind="stable").reset_index(drop=True)
    out["processing_order"] = out.index + 1
    return out


def load_open_requests(conn):
    """Demandes encore ouvertes, avec la quantité restante (demandée - déjà approuvée)."""
    placeholders = ", ".join("?" for _ in OPEN_STATUSES)
    return pd.read_sql_query(
        "SELECT q.id_request, q.id_med, q.id_department, q.quantity, q.urgency, q.timestamp, q.status, "
        "q.quantity - COALESCE((SELECT SUM(r.quantity) FROM recommendation r "
        "    WHERE r.id_request = q.id_request AND r.status = 'approved'), 0) AS remaining_quantity "
        f"FROM request q WHERE q.status IN ({placeholders})", conn, params=OPEN_STATUSES)


def run_priority(db_path=DB_PATH):
    with closing(sqlite3.connect(db_path)) as conn:
        requests = load_open_requests(conn)
        rules = pd.read_sql_query("SELECT urgency, priority_rank, rule_description FROM priority_rules", conn)
    ranked = prioritize(requests, rules)
    return ranked[ranked["remaining_quantity"] > 0].reset_index(drop=True)


def priority_messages(ranked):
    """Une demande classée -> un message REQUEST (§5.1) pour les agents suivants."""
    return [make_message(
        msg_type="REQUEST", sender="PriorityAgent", receiver="RedistributionAgent",
        id_request=r["id_request"], id_med=r["id_med"], destination=r["id_department"],
        quantity=int(r["remaining_quantity"]), urgency=r["urgency"], timestamp=r["timestamp"],
        status="pending", rules_applied=["PRIORITY_RANK"], reason=f"rank {int(r['priority_rank'])}",
        details={"priority_rank": int(r["priority_rank"]), "processing_order": int(r["processing_order"]),
                 "requested_quantity": int(r["quantity"]), "request_status": r["status"],
                 "rule": r["priority_rule"]})
        for r in ranked.to_dict("records")]


if __name__ == "__main__":
    print(run_priority()[["processing_order", "id_request", "urgency", "id_department",
                          "id_med", "quantity", "remaining_quantity"]].to_string(index=False))