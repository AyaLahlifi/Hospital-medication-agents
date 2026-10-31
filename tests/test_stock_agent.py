import sqlite3
from contextlib import closing

import pytest

from agents.stock_agent import (MESSAGE_FIELDS, alerts_to_messages, approve_recommendation, eligible_batches,
                                load_state, make_message, recommendation_to_message, register_request,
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
    # B0037 = M007 à D03, périmé ; R008 = demande de M007 pour D01
    assert (_med_of(db, "B0037"), _dept_of(db, "B0037")) == ("M007", "D03")
    with pytest.raises(ValueError, match="périmé"):              # lot périmé
        save_recommendation("R008", "D03", "D01", "M007", "B0037", 1, "test", db_path=db)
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


# ---------------------------------------------------------------- format de message (5.1)
def test_alert_fields_are_structured(db):
    a = run_scenario("expected", export=False, db_path=db)["alerts"]
    row = a[(a.alert_type == "SHORTAGE") & (a.id_med == "M001") & (a.id_department == "D01")].iloc[0]
    assert (row.quantity, row.threshold, row.gap) == (12, 30, 18)       # stock, minimum, manque
    near = a[a.alert_type == "NEAR_EXPIRY"].iloc[0]
    assert near.expiry_date and near.days_remaining >= 0


def test_make_message_validation():
    m = make_message(msg_type="CANDIDATE", id_med="M001", source="D02", destination="D01", quantity=15)
    assert list(m) == MESSAGE_FIELDS and m["id_batch"] is None and m["msg_id"].startswith("MSG_")
    with pytest.raises(ValueError):
        make_message(msg_type="CANDIDATE", colour="red")                  # champ inconnu
    with pytest.raises(ValueError):
        make_message(msg_type="CANDIDATE", status="maybe")                # statut inconnu
    with pytest.raises(ValueError):
        make_message(msg_type="REJECTION", rules_applied=["NOT_A_RULE"])  # code de règle inconnu


def test_alert_messages_follow_the_format(db):
    state = load_state(db)
    res = run_scenario("expected", export=False, db_path=db)
    msgs = alerts_to_messages(res["alerts"], state["catalogue"])
    assert len(msgs) == 32 and all(list(m) == MESSAGE_FIELDS for m in msgs)
    m = next(m for m in msgs if m["reason"] == "SHORTAGE" and m["id_med"] == "M001" and m["source"] == "D01")
    assert m["forme"] and m["dosage"] and m["details"]["gap"] == 18 and m["rules_applied"] == ["R_SHORTAGE_BELOW_MIN"]
    assert len(res["messages"]) == 32


def test_recommendation_message(db):
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0]
    reco = save_recommendation("R001", "D02", "D01", "M001", batch.id_batch, 5,
                               ["PRIORITY_RANK", "EXPIRY_FEFO"], db_path=db)
    m = recommendation_to_message(reco, db_path=db)
    assert (m["msg_type"], m["source"], m["destination"], m["urgency"], m["status"]) == \
           ("RECOMMENDATION", "D02", "D01", "critical", "proposed")
    assert m["rules_applied"] == ["PRIORITY_RANK", "EXPIRY_FEFO"] and m["expiry_date"] == batch.expiry_date


# ---------------------------------------------------------------- corrections de la revue (FR-09, §6.2)
from agents.stock_agent import source_surplus  # noqa: E402


def _status(db, id_request):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT status FROM request WHERE id_request=?", (id_request,)).fetchone()[0]


def test_source_surplus_matches_availability(db):
    assert source_surplus("M001", "D02", "expected", db_path=db) == 20          # §6.3 / S2
    assert source_surplus("M001", "D02", "high", db_path=db) == 0
    assert source_surplus("M001", "D02", db_path=db) == 20                      # scénario configuré


def test_proposal_above_source_surplus_is_rejected(db):                                   # S3
    req = register_request("M001", "D01", 25, "critical", db_path=db)["id_request"]
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0]
    with pytest.raises(ValueError, match="surplus"):            # 25 > surplus de 20
        save_recommendation(req, "D02", "D01", "M001", batch.id_batch, 25, "t", db_path=db)
    save_recommendation(req, "D02", "D01", "M001", batch.id_batch, 20, "t", db_path=db)  # 20 = limite OK


def test_surplus_rechecked_at_approval(db):                                               # S4
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0].id_batch
    first = save_recommendation("R001", "D02", "D01", "M001", batch, 15, "t", db_path=db)
    second = save_recommendation("R007", "D02", "D04", "M001", batch, 15, "t", db_path=db)
    approve_recommendation(first, db_path=db)                   # surplus D02 : 20 -> 5
    src = total(db, "M001", "D02")
    with pytest.raises(ValueError, match="surplus"):
        approve_recommendation(second, db_path=db)
    assert total(db, "M001", "D02") == src                      # rien n'a bougé (rollback)


def test_proposal_must_match_request(db):
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0].id_batch
    with pytest.raises(ValueError, match="ne correspond pas"):  # R001 = M001 pour D01, pas D03
        save_recommendation("R001", "D02", "D03", "M001", batch, 5, "t", db_path=db)
    with pytest.raises(ValueError, match="restante"):           # R001 demande 15
        save_recommendation("R001", "D02", "D01", "M001", batch, 16, "t", db_path=db)
    with pytest.raises(ValueError, match="inconnue"):
        save_recommendation("R999", "D02", "D01", "M001", batch, 5, "t", db_path=db)


def test_request_status_after_approval(db):
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0].id_batch
    approve_recommendation(save_recommendation("R001", "D02", "D01", "M001", batch, 5, "t", db_path=db),
                           db_path=db)
    assert _status(db, "R001") == "partially_fulfilled"
    approve_recommendation(save_recommendation("R001", "D02", "D01", "M001", batch, 10, "t", db_path=db),
                           db_path=db)
    assert _status(db, "R001") == "fulfilled"
    with pytest.raises(ValueError, match="clôturée"):           # demande satisfaite : plus de proposition
        save_recommendation("R001", "D02", "D01", "M001", batch, 1, "t", db_path=db)


def test_rejection_keeps_request_pending(db):
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0].id_batch
    reject_recommendation(save_recommendation("R001", "D02", "D01", "M001", batch, 5, "t", db_path=db),
                          db_path=db)
    assert _status(db, "R001") == "pending"


@pytest.mark.parametrize("id_request,id_med,dest", [("R012", "M011", "D03"),   # chaîne du froid
                                                    ("R018", "M026", "D03")])  # double validation
def test_special_transfer_rules_need_confirmation(db, id_request, id_med, dest):
    batch = eligible_batches(id_med, "PH01", db_path=db).iloc[0].id_batch
    reco = save_recommendation(id_request, "PH01", dest, id_med, batch, 5, "t", db_path=db)
    src = total(db, id_med, "PH01")
    with pytest.raises(ValueError, match="confirmation"):
        approve_recommendation(reco, db_path=db)
    assert total(db, id_med, "PH01") == src
    approve_recommendation(reco, handling_confirmed=True, db_path=db)
    assert total(db, id_med, "PH01") == src - 5


def test_boolean_quantity_rejected(db):
    assert not register_request("M001", "D01", True, "high", db_path=db)["accepted"]
    assert not register_request("M001", "D01", 2.5, "high", db_path=db)["accepted"]
    assert register_request("M001", "D01", 2.0, "high", db_path=db)["accepted"]
