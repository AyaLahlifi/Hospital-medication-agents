"""Saisie des événements par le pharmacien (en attendant les formulaires du dashboard).
Après chaque événement, la prévision des 7 prochains jours est recalculée automatiquement.

  python db/pharmacy.py delivery M008 PH01 LOT-2207 200 2027-12-31   livraison reçue
  python db/pharmacy.py exit M001 D01 12                              sortie / consommation
  python db/pharmacy.py discard B0037                                 destruction d'un lot
  python db/pharmacy.py plan M003 D02 30 2026-10-14 "12 opérations"   besoin connu à l'avance
  python db/pharmacy.py next-day [--days 3]                           avancer l'horloge
  python db/pharmacy.py add-med nouveau_med.json                      nouveau médicament + seuils
  python db/pharmacy.py status                                        état du jour
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agents import stock_agent as sa  # noqa: E402
from agents.forecast_agent import run_forecast  # noqa: E402


def status():
    res = sa.run_scenario("expected", export=False)
    fc = run_forecast(export=False)
    counts = res["alerts"]["alert_type"].value_counts().to_dict()
    print(f"Date : {sa.load_state()['sim_date_text']} | alertes : {counts}")
    print(f"Prévision {fc['window'][0]} -> {fc['window'][1]} | base : "
          f"{'historique ' + str(fc['weeks_of_history']) + ' sem.' if fc['use_history'] else 'besoins déclarés'}")


def main():
    p = argparse.ArgumentParser(description="Événements de la pharmacie")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("delivery"); d.add_argument("med"); d.add_argument("loc"); d.add_argument("batch")
    d.add_argument("qty", type=int); d.add_argument("expiry")
    e = sub.add_parser("exit"); e.add_argument("med"); e.add_argument("loc"); e.add_argument("qty", type=int)
    x = sub.add_parser("discard"); x.add_argument("batch"); x.add_argument("--reason", default="Lot périmé détruit")
    pl = sub.add_parser("plan"); pl.add_argument("med"); pl.add_argument("loc"); pl.add_argument("qty", type=int)
    pl.add_argument("date"); pl.add_argument("reason")
    n = sub.add_parser("next-day"); n.add_argument("--days", type=int, default=1)
    m = sub.add_parser("add-med"); m.add_argument("json_file")
    sub.add_parser("status")
    a = p.parse_args()
    try:
        if a.cmd == "delivery":
            print("Lot :", sa.receive_delivery(a.med, a.loc, a.batch, a.qty, a.expiry))
        elif a.cmd == "exit":
            print("Sorti :", sa.record_exit(a.med, a.loc, a.qty))
        elif a.cmd == "discard":
            print("Détruit :", sa.discard_batch(a.batch, a.reason), "unités")
        elif a.cmd == "plan":
            print("Besoin planifié :", sa.add_planned_need(a.med, a.loc, a.qty, a.date, a.reason))
        elif a.cmd == "next-day":
            print("Nouvelle date :", sa.advance_day(a.days))
        elif a.cmd == "add-med":
            spec = json.loads(Path(a.json_file).read_text(encoding="utf-8"))
            print("Ajouté :", sa.add_medication(spec["medication"], {k: tuple(v) for k, v in spec["thresholds"].items()}))
        status()
    except ValueError as err:
        print("Refusé :", err)
        sys.exit(1)


if __name__ == "__main__":
    main()
