import sqlite3
from contextlib import closing

import pandas as pd
import pytest

from agents.forecast_agent import run_forecast, scenario_values, weekly_consumption
from agents.stock_agent import (add_medication, add_planned_need, advance_day, approve_recommendation,
                                discard_batch, eligible_batches, receive_delivery, record_exit, run_scenario,
                                save_recommendation, seed_database, source_surplus)
from db.simulate_history import simulate_history


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


def q(db, sql, args=()):
    with closing(sqlite3.connect(db)) as c:
        return c.execute(sql, args).fetchall()


def batch_qty(db, id_batch):
    return q(db, "SELECT quantity FROM stock_batch WHERE id_batch = ?", (id_batch,))[0][0]


# ---------------------------------------------------------------- events entered by the pharmacist
def test_delivery_creates_batch_movement_and_history(db):
    b = receive_delivery("M008", "PH01", "LOT-2207", 200, "2027-12-31", db_path=db)
    assert batch_qty(db, b) == 200
    assert q(db, "SELECT movement_type, quantity FROM stock_movement WHERE id_batch = ?", (b,)) == [("DELIVERY", 200)]
    assert q(db, "SELECT COUNT(*) FROM history WHERE event_type = 'DELIVERY_RECEIVED'")[0][0] == 1
    assert receive_delivery("M008", "PH01", "LOT-2207", 50, "2027-12-31", db_path=db) == b      # same batch
    assert batch_qty(db, b) == 250


@pytest.mark.parametrize("args,msg", [
    (("M008", "PH01", "L1", 10, "2026-10-01"), "expire"),          # already expired
    (("M999", "PH01", "L1", 10, "2027-01-01"), "inconnu"),         # unknown medicine
    (("M008", "PH01", "L1", 0, "2027-01-01"), "entier"),           # quantity 0
    (("M008", "PH01", "L1", True, "2027-01-01"), "entier"),
])
def test_delivery_refused(db, args, msg):
    with pytest.raises(ValueError, match=msg):
        receive_delivery(*args, db_path=db)


def test_exit_takes_earliest_batch_first(db):                                                # FEFO
    first = eligible_batches("M007", "D02", db_path=db).iloc[0]       # B0035, expires 2026-10-28
    used = record_exit("M007", "D02", 5, db_path=db)
    assert used == [f"{first.id_batch}:5"] and batch_qty(db, first.id_batch) == int(first.quantity) - 5


def test_exit_cannot_exceed_stock(db):
    with pytest.raises(ValueError, match="disponibles"):
        record_exit("M001", "D01", 13, db_path=db)                     # only 12 in stock
    assert batch_qty(db, "B0001") == 12


def test_discard_batch(db):
    assert discard_batch("B0037", db_path=db) > 0 and batch_qty(db, "B0037") == 0
    with pytest.raises(ValueError, match="vide"):
        discard_batch("B0037", db_path=db)


def test_add_medication_requires_all_thresholds(db):
    med = {"id_med": "M031", "nom_reference": "Ondansétron", "INN_substance_active": "ONDANSETRON",
           "forme": "Comprimé", "dosage": "8 mg", "unite_stock": "boîte", "transfert_inter_services": "autorise"}
    with pytest.raises(ValueError, match="Seuils manquants"):
        add_medication(med, {"D01": (10, 40, 5)}, db_path=db)
    th = {d: (10, 40, 5) for d in ("D01", "D02", "D03", "D04", "PH01")}
    with pytest.raises(ValueError, match="invalides"):
        add_medication(med, {**th, "D01": (10, 40, 20)}, db_path=db)  # safety > min
    add_medication(med, th, db_path=db)
    receive_delivery("M031", "D01", "L-1", 3, "2027-06-01", db_path=db)
    alerts = run_scenario("expected", export=False, db_path=db)["alerts"]
    assert ((alerts.id_med == "M031") & (alerts.alert_type == "SHORTAGE")).sum() == 5   # visible everywhere


def test_planned_need_validation(db):
    with pytest.raises(ValueError, match="passée"):
        add_planned_need("M003", "D02", 30, "2026-10-01", "op", db_path=db)
    with pytest.raises(ValueError, match="raison"):
        add_planned_need("M003", "D02", 30, "2026-10-14", " ", db_path=db)


def test_advance_day_makes_batches_expire(db):
    before = run_scenario("expected", export=False, db_path=db)["alerts"]
    assert "B0035" not in set(before[before.alert_type == "EXPIRED"].id_batch)
    assert advance_day(18, db_path=db) == "2026-10-29"
    after = run_scenario("expected", export=False, db_path=db)["alerts"]
    assert "B0035" in set(after[after.alert_type == "EXPIRED"].id_batch)       # expired on its own


def test_approved_transfer_is_in_the_ledger(db):
    b = eligible_batches("M001", "D02", db_path=db).iloc[0].id_batch
    approve_recommendation(save_recommendation("R001", "D02", "D01", "M001", b, 15, "t", db_path=db), db_path=db)
    assert sorted(q(db, "SELECT movement_type, id_department, quantity FROM stock_movement")) == \
           [("TRANSFER_IN", "D01", 15), ("TRANSFER_OUT", "D02", 15)]


# ---------------------------------------------------------------- forecast
def test_forecast_maths():
    assert scenario_values([10, 10, 10, 10], 25, 90) == {"low": 10, "expected": 10, "high": 10}
    v = scenario_values([4, 6, 8, 10, 12, 14, 16, 18], 25, 90)
    assert v["low"] <= v["expected"] <= v["high"] and v["expected"] == 11
    exits = pd.DataFrame({"movement_date": ["2026-10-10", "2026-10-04", "2026-10-03"], "quantity": [3, 4, 5]})
    assert weekly_consumption(exits, pd.Timestamp("2026-10-11"), 2) == [7, 5]


def test_bootstrap_forecast_keeps_declared_needs(db):                                        # S2 unchanged
    out = run_forecast(export=False, db_path=db)
    assert not out["use_history"] and (out["forecast"].method == "declared").all()
    assert source_surplus("M001", "D02", db_path=db) == 20
    av = run_scenario("expected", export=False, db_path=db)["availability"]
    assert av[av.id_med == "M001"].set_index("id_department").potential_surplus.to_dict() == \
           {"D01": 0, "D02": 20, "D03": 5, "D04": 20, "PH01": 10}


def test_forecast_from_history(db):
    simulate_history(weeks=8, db_path=db)
    out = run_forecast(export=False, db_path=db)
    f = out["forecast"]
    assert out["use_history"] and out["weeks_of_history"] == 8 and (f.method == "history").all()
    assert ((f.low <= f.expected) & (f.expected <= f.high)).all()


def test_planned_need_added_to_every_scenario(db):
    base = run_forecast(export=False, db_path=db)["forecast"].set_index(["id_med", "id_department"]).loc[("M003", "D02")]
    add_planned_need("M003", "D02", 30, "2026-10-14", "12 opérations programmées", db_path=db)
    new = run_forecast(export=False, db_path=db)["forecast"].set_index(["id_med", "id_department"]).loc[("M003", "D02")]
    assert [new[s] - base[s] for s in ("low", "expected", "high")] == [30, 30, 30]


def test_forecast_never_double_counts(db):
    run_forecast(export=False, db_path=db)
    run_forecast(export=False, db_path=db)                              # run twice: replaced, not added
    assert source_surplus("M001", "D02", db_path=db) == 20
    assert q(db, "SELECT COUNT(*) FROM expected_need WHERE source LIKE 'forecast%'")[0][0] == 150 * 3


def test_window_slides_with_the_clock(db):
    simulate_history(weeks=8, db_path=db)
    advance_day(10, db_path=db)                                         # declared week is now in the past
    out = run_forecast(export=False, db_path=db)
    assert out["window"] == ("2026-10-21", "2026-10-28")
    assert int(out["forecast"].expected.sum()) > 0                      # needs still known: no unsafe zero
