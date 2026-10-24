import sqlite3
from contextlib import closing

import pytest

from agents.stock_agent import (approve_recommendation, eligible_batches, load_state, register_request,
                                reject_recommendation, run_scenario, save_recommendation, seed_database,
                                transferable_surplus)


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


def total(db, med, dept):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT COALESCE(SUM(quantity),0) FROM stock_batch WHERE id_med=? AND id_department=?",
                         (med, dept)).fetchone()[0]


def n_events(db, kind):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT COUNT(*) FROM history WHERE event_type=?", (kind,)).fetchone()[0]


def test_surplus_formula_worked_example():
    assert transferable_surplus(80, 30, 30) == 20
    assert transferable_surplus(12, 10, 7) == 0


def test_alerts_match_reference(db):
    a = run_scenario("expected", export=False, db_path=db)["alerts"]
    counts = a["alert_type"].value_counts().to_dict()
    assert counts == {"SHORTAGE": 21, "OVERSTOCK": 2, "EXPIRED": 4, "NEAR_EXPIRY": 5}      # S1 S5 S6 S9
    assert sorted(a[a.alert_type == "EXPIRED"].id_batch) == ["B0037", "B0045", "B0127", "B0139"]


def test_surplus_m001_and_scenarios(db):
    av = run_scenario("expected", export=False, db_path=db)["availability"]
    got = av[av.id_med == "M001"].set_index("id_department")["potential_surplus"].to_dict()
    assert got == {"D01": 0, "D02": 20, "D03": 5, "D04": 20, "PH01": 10}                  # S2
    s15 = {}
    for sc in ("low", "expected", "high"):
        x = run_scenario(sc, export=False, db_path=db)["availability"]
        s15[sc] = int(x[(x.id_med == "M017") & (x.id_department == "D03")].potential_surplus.iloc[0])
    assert s15 == {"low": 30, "expected": 15, "high": 0}                                  # S15


def test_eligible_batches_fefo_and_no_expired(db):
    state = load_state(db)
    expired = state["lots"][state["lots"].id_batch == "B0037"].iloc[0]
    res = eligible_batches(expired.id_med, expired.id_department, db_path=db)
    assert "B0037" not in res.id_batch.tolist()                                           # S6
    assert (res.days_remaining >= 0).all()
    assert res.expiry_date.tolist() == sorted(res.expiry_date.tolist())                   # FEFO


def test_invalid_requests_rejected_at_entry(db):
    before = n_events(db, "REQUEST_REJECTED")
    assert not register_request("M001", "D01", 0, "high", db_path=db)["accepted"]         # S10
    assert not register_request("M001", "D01", -2, "high", db_path=db)["accepted"]
    assert not register_request("M001", "D01", 5, "urgent!!", db_path=db)["accepted"]
    assert n_events(db, "REQUEST_REJECTED") == before + 3
    ok = register_request("M001", "D01", 5, "high", db_path=db)
    assert ok["accepted"] and ok["id_request"] == "R019"


def _proposal(db):
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0]
    qty = int(min(15, batch.quantity))
    reco = save_recommendation("R001", "D02", "D01", "M001", batch.id_batch, qty, "test", db_path=db)
    return reco, qty


def test_approval_updates_both_stocks_and_history(db):                                    # S12
    src0, dst0 = total(db, "M001", "D02"), total(db, "M001", "D01")
    reco, qty = _proposal(db)
    assert total(db, "M001", "D02") == src0                      # une proposition ne change rien
    approve_recommendation(reco, db_path=db)
    assert total(db, "M001", "D02") == src0 - qty and total(db, "M001", "D01") == dst0 + qty
    assert n_events(db, "TRANSFER_APPROVED") == 1
    with pytest.raises(ValueError):                              # pas de double application
        approve_recommendation(reco, db_path=db)


def test_rejection_leaves_stock_unchanged(db):                                            # S13
    src0, dst0 = total(db, "M001", "D02"), total(db, "M001", "D01")
    reco, _ = _proposal(db)
    reject_recommendation(reco, "test", db_path=db)
    assert (total(db, "M001", "D02"), total(db, "M001", "D01")) == (src0, dst0)
    assert n_events(db, "TRANSFER_REJECTED") == 1


def test_hard_constraints_block_unsafe_transfers(db):                                     # FR-09
    with pytest.raises(ValueError):                              # lot périmé
        save_recommendation("R001", _dept_of(db, "B0037"), "PH01", _med_of(db, "B0037"),
                            "B0037", 1, "test", db_path=db)
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0]
    with pytest.raises(ValueError):                              # plus que le lot
        save_recommendation("R001", "D02", "D01", "M001", batch.id_batch, int(batch.quantity) + 1, "t", db_path=db)
    with pytest.raises(ValueError):                              # source = destination
        save_recommendation("R001", "D02", "D02", "M001", batch.id_batch, 1, "t", db_path=db)


def _dept_of(db, batch):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT id_department FROM stock_batch WHERE id_batch=?", (batch,)).fetchone()[0]


def _med_of(db, batch):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT id_med FROM stock_batch WHERE id_batch=?", (batch,)).fetchone()[0]