"""Forecast Agent : calcule chaque jour les besoins des 7 prochains jours (fenêtre glissante).

Dans un vrai hôpital, personne ne « déclare » ses besoins de la semaine une fois pour toutes.
Les besoins viennent de deux sources, combinées ici pour chaque (médicament, emplacement) :

  1. la consommation habituelle, calculée sur l'historique des SORTIES (stock_movement, type EXIT)
     des FORECAST_HISTORY_WEEKS dernières semaines :
        expected = moyenne des semaines
        low      = percentile FORECAST_LOW_PERCENTILE  (semaine calme)
        high     = percentile FORECAST_HIGH_PERCENTILE (semaine chargée)
  2. les besoins CONNUS (planned_need : traitements en cours, opérations programmées…) de la
     fenêtre [date du jour, date du jour + 7 j], ajoutés aux trois scénarios car ils sont certains.

Démarrage : tant que l'historique compte moins de FORECAST_MIN_WEEKS semaines, la consommation
habituelle est remplacée par les besoins déclarés (expected_need.csv), ceux de la fenêtre ou, si
la fenêtre est passée, la dernière semaine déclarée.

Le résultat est écrit dans expected_need avec source = 'forecast_history' ou 'forecast_declared'.
Tous les autres agents lisent expected_need comme avant : ils utilisent la prévision dès qu'elle
existe pour un couple (règle unique de select_needs / source_surplus). Statistiques simples sur
l'historique, pas d'apprentissage automatique.
"""
import math
import sqlite3
from contextlib import closing

import numpy as np
import pandas as pd

from agents.stock_agent import _log, _now
from config import DB_PATH, RESULTS_DIR, SCENARIOS

DEFAULTS = {"FORECAST_HISTORY_WEEKS": 8, "FORECAST_MIN_WEEKS": 4,
            "FORECAST_LOW_PERCENTILE": 25, "FORECAST_HIGH_PERCENTILE": 90}


def forecast_settings(conn):
    cfg = dict(conn.execute("SELECT parameter, value FROM config").fetchall())
    s = {k: float(cfg.get(k, v)) for k, v in DEFAULTS.items()}
    s["FORECAST_HISTORY_WEEKS"], s["FORECAST_MIN_WEEKS"] = int(s["FORECAST_HISTORY_WEEKS"]), int(s["FORECAST_MIN_WEEKS"])
    if not (0 <= s["FORECAST_LOW_PERCENTILE"] <= 50 <= s["FORECAST_HIGH_PERCENTILE"] <= 100):
        raise ValueError("Percentiles invalides : il faut 0 <= low <= 50 <= high <= 100")
    if not (1 <= s["FORECAST_MIN_WEEKS"] <= s["FORECAST_HISTORY_WEEKS"]):
        raise ValueError("Il faut 1 <= FORECAST_MIN_WEEKS <= FORECAST_HISTORY_WEEKS")
    s["SIMULATION_DATE"] = pd.Timestamp(cfg["SIMULATION_DATE"])
    s["HORIZON"] = int(cfg["PLANNING_HORIZON_DAYS"])
    return s


def weeks_of_history(exits, today, max_weeks):
    """Nombre de semaines complètes d'historique disponibles avant aujourd'hui."""
    if exits.empty:
        return 0
    first = pd.to_datetime(exits["movement_date"]).min()
    return int(min(max_weeks, (today - first).days // 7))


def weekly_consumption(exits, today, weeks):
    """Consommation par semaine : semaine k = [today - 7(k+1), today - 7k[ ; 0 si aucune sortie."""
    dates = pd.to_datetime(exits["movement_date"])
    values = []
    for k in range(weeks):
        start, end = today - pd.Timedelta(days=7 * (k + 1)), today - pd.Timedelta(days=7 * k)
        values.append(int(exits.loc[(dates >= start) & (dates < end), "quantity"].sum()))
    return values


def scenario_values(values, low_pct, high_pct, scale=1.0):
    """low / expected / high à partir des semaines passées (entiers, arrondis au-dessus)."""
    expected = math.ceil(float(np.mean(values)) * scale)
    low = min(expected, math.ceil(float(np.percentile(values, low_pct)) * scale))
    high = max(expected, math.ceil(float(np.percentile(values, high_pct)) * scale))
    return {"low": low, "expected": expected, "high": high}


def build_forecast(conn):
    """Prévision pour tous les couples (médicament, emplacement) qui ont des seuils."""
    s = forecast_settings(conn)
    today, horizon = s["SIMULATION_DATE"], s["HORIZON"]
    end = today + pd.Timedelta(days=horizon)
    t0, t1 = str(today.date()), str(end.date())
    pairs = pd.read_sql_query("SELECT id_med, id_department FROM threshold ORDER BY id_med, id_department", conn)
    since = str((today - pd.Timedelta(days=7 * s["FORECAST_HISTORY_WEEKS"])).date())
    exits = pd.read_sql_query("SELECT id_med, id_department, movement_date, quantity FROM stock_movement "
                              "WHERE movement_type = 'EXIT' AND movement_date >= ? AND movement_date < ?",
                              conn, params=(since, t0))
    weeks = weeks_of_history(exits, today, s["FORECAST_HISTORY_WEEKS"])
    use_history = weeks >= s["FORECAST_MIN_WEEKS"]
    planned = pd.read_sql_query("SELECT id_med, id_department, SUM(quantity) AS planned FROM planned_need "
                                "WHERE need_date >= ? AND need_date <= ? GROUP BY id_med, id_department",
                                conn, params=(t0, t1)).set_index(["id_med", "id_department"])["planned"]
    declared = pd.read_sql_query("SELECT id_med, id_department, scenario, expected_date, quantity "
                                 "FROM expected_need WHERE source IS NULL", conn)

    rows = []
    by_pair = exits.groupby(["id_med", "id_department"]) if not exits.empty else None
    for med, dept in pairs.itertuples(index=False):
        plan = int(planned.get((med, dept), 0))
        if use_history:
            mine = by_pair.get_group((med, dept)) if by_pair is not None and (med, dept) in by_pair.groups \
                else exits.iloc[0:0]
            vals = weekly_consumption(mine, today, weeks)
            base = scenario_values(vals, s["FORECAST_LOW_PERCENTILE"], s["FORECAST_HIGH_PERCENTILE"], horizon / 7)
            method, mean = "history", round(float(np.mean(vals)), 1)
        else:
            d = declared[(declared.id_med == med) & (declared.id_department == dept)]
            in_win = d[(d.expected_date >= t0) & (d.expected_date <= t1)]
            if in_win.empty and not d.empty:                 # fenêtre dépassée : dernière semaine déclarée
                in_win = d[d.expected_date == d.expected_date.max()]
            base = {sc: int(in_win.loc[in_win.scenario == sc, "quantity"].sum()) for sc in SCENARIOS}
            method, mean = "declared", None
        rows.append({"id_med": med, "id_department": dept, "method": method, "weeks_used": weeks if use_history else 0,
                     "weekly_mean": mean, "planned": plan, **{sc: base[sc] + plan for sc in SCENARIOS},
                     "window_start": t0, "window_end": t1})
    return pd.DataFrame(rows), {"weeks_of_history": weeks, "use_history": use_history, "window": (t0, t1)}


def run_forecast(export=True, db_path=DB_PATH):
    """Recalcule la prévision et l'écrit dans expected_need (remplace la prévision précédente)."""
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            table, info = build_forecast(conn)
            t0, t1 = info["window"]
            conn.execute("DELETE FROM expected_need WHERE source LIKE 'forecast%' AND expected_date >= ?", (t0,))
            stamp = t0.replace("-", "")
            records = [(f"F{stamp}-{r.id_med}-{r.id_department}-{sc}", r.id_med, r.id_department, int(getattr(r, sc)),
                        t1, sc, f"forecast_{r.method}") for r in table.itertuples() for sc in SCENARIOS]
            conn.executemany("INSERT INTO expected_need (id_need, id_med, id_department, quantity, expected_date, "
                             "scenario, source) VALUES (?, ?, ?, ?, ?, ?, ?)", records)
            how = (f"historique de {info['weeks_of_history']} semaines" if info["use_history"]
                   else f"besoins déclarés (historique : {info['weeks_of_history']} semaine(s), insuffisant)")
            _log(conn, "FORECAST_UPDATED", f"Prévision {t0} -> {t1} pour {len(table)} couples, base : {how}; "
                 f"{int((table.planned > 0).sum())} couples avec besoins planifiés", "recorded", None, _now())
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    if export:
        folder = RESULTS_DIR / f"{info['window'][0]}_forecast"
        folder.mkdir(parents=True, exist_ok=True)
        table.to_csv(folder / "forecast.csv", index=False, encoding="utf-8-sig")
    return {"forecast": table, **info}


if __name__ == "__main__":
    out = run_forecast()
    t0, t1 = out["window"]
    print(f"Fenêtre {t0} -> {t1} | historique : {out['weeks_of_history']} semaine(s) | "
          f"base : {'historique des sorties' if out['use_history'] else 'besoins déclarés (démarrage)'}")
    f = out["forecast"]
    print(f[["id_med", "id_department", "method", "weekly_mean", "planned", "low", "expected", "high"]]
          .head(10).to_string(index=False))
