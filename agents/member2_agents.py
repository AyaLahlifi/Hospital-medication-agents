"""Agents du membre 2 : Priority, Planning, Redistribution.

Priority Agent : classe les demandes selon la table priority_rules (FR-05).
Règle : rang d'urgence croissant (critical = 1 ... low = 4), puis ordre d'arrivée (timestamp).
Rappel : une demande critique ne contourne JAMAIS les contraintes dures.
"""
import sqlite3
from contextlib import closing

import pandas as pd

from config import DB_PATH


def prioritize(requests, rules):
    """Retourne les demandes triées, avec priority_rank et processing_order."""
    out = requests.merge(rules[["urgency", "priority_rank"]], on="urgency", how="left")
    if out["priority_rank"].isna().any():
        raise ValueError("Urgence inconnue dans la table priority_rules")
    out = out.sort_values(["priority_rank", "timestamp"]).reset_index(drop=True)
    out["processing_order"] = out.index + 1
    return out


def run_priority(db_path=DB_PATH):
    with closing(sqlite3.connect(db_path)) as conn:
        requests = pd.read_sql_query("SELECT * FROM request WHERE status = 'pending'", conn)
        rules = pd.read_sql_query("SELECT * FROM priority_rules", conn)
    return prioritize(requests, rules)


if __name__ == "__main__":
    print(run_priority()[["processing_order", "id_request", "urgency",
                          "id_department", "id_med", "quantity"]])