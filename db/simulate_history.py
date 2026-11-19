"""Crée un historique de consommation SYNTHÉTIQUE pour la démonstration.

Un vrai hôpital accumule cet historique au fil des semaines (chaque sortie saisie par le pharmacien).
Notre dataset n'en contient pas : ce script génère des sorties passées (type EXIT) pour les N
semaines avant la date de simulation, autour des besoins déclarés « expected » (variation aléatoire
reproductible). Ces sorties sont PASSÉES : le stock actuel n'est pas modifié.
Elles sont marquées reference = 'SYNTHETIC_HISTORY' pour ne jamais être confondues avec des vraies.

Usage :  python db/simulate_history.py              (8 semaines)
         python db/simulate_history.py --weeks 6
"""
import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents.stock_agent import _log, _num_id  # noqa: E402
from config import DB_PATH  # noqa: E402


def simulate_history(weeks=8, seed=42, db_path=DB_PATH):
    rng = np.random.default_rng(seed)
    with closing(sqlite3.connect(db_path)) as conn:
        today = pd.Timestamp(conn.execute("SELECT value FROM config WHERE parameter='SIMULATION_DATE'").fetchone()[0])
        if conn.execute("SELECT 1 FROM stock_movement WHERE reference = 'SYNTHETIC_HISTORY'").fetchone():
            raise SystemExit("Un historique synthétique existe déjà : relancer `python db/seed.py --reset` d'abord.")
        base = pd.read_sql_query("SELECT id_med, id_department, MAX(expected_date) AS d, quantity FROM expected_need "
                                 "WHERE source IS NULL AND scenario = 'expected' GROUP BY id_med, id_department", conn)
        start_id = int(_num_id(conn, "stock_movement", "id_movement", "MV", 6)[2:])
        rows, n = [], start_id
        for r in base.itertuples():
            for k in range(1, weeks + 1):
                week_total = max(0, int(round(r.quantity * rng.normal(1.0, 0.25))))
                for day in range(7):                      # réparti sur les 7 jours de la semaine
                    q = week_total // 7 + (1 if day < week_total % 7 else 0)
                    if q <= 0:
                        continue
                    date = str((today - pd.Timedelta(days=7 * k - day)).date())
                    rows.append((f"MV{n:06d}", date + "T18:00:00", date, "EXIT", r.id_med, r.id_department, None, q,
                                 "SYNTHETIC_HISTORY", "simulation"))
                    n += 1
        conn.executemany("INSERT INTO stock_movement (id_movement, timestamp, movement_date, movement_type, id_med, "
                         "id_department, id_batch, quantity, reference, entered_by) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        _log(conn, "HISTORY_SIMULATED", f"{len(rows)} sorties synthétiques sur {weeks} semaines avant {today.date()}",
             "recorded")
        conn.commit()
    return len(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--weeks", type=int, default=8)
    n = simulate_history(p.parse_args().weeks)
    print(f"{n} sorties synthétiques créées. Lancer ensuite : python -m agents.forecast_agent")
