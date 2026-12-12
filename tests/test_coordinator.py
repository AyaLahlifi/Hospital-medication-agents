"""Tests for the Coordinator Agent (FR-09 to FR-13, scenarios S4, S11, S12, S13, S17)."""
import sqlite3
from contextlib import closing

import pytest

from agents.coordinator import approve, pending_proposals, reject, run_cycle, verify_plan
from agents.stock_agent import MESSAGE_FIELDS, seed_database, source_surplus


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


@pytest.fixture()
def cycle(db):
    return db, run_cycle(db_path=db)


def _q(db, sql, *args):
    with closing(sqlite3.connect(db)) as c:
        return c.execute(sql, args).fetchall()


def _stock(db):
    return _q(db, "SELECT id_batch, id_department, quantity FROM stock_batch ORDER BY id_batch")


def _total(db, med, dept):
    return _q(db, "SELECT COALESCE(SUM(quantity),0) FROM stock_batch WHERE id_med=? AND id_department=?",
              med, dept)[0][0]


def _proposal(res, id_request):
    p = res["proposals"]
    return p[p.id_request == id_request].to_dict("records")


# ---------------------------------------------------------------- the cycle
def test_cycle_proposes_but_never_moves_stock(db):                       # FR-12
    before = _stock(db)
    res = run_cycle(db_path=db)
    assert len(res["proposals"]) > 0
    assert _stock(db) == before
    assert {r[0] for r in _q(db, "SELECT status FROM recommendation")} == {"proposed"}


def test_every_proposal_is_explained(cycle):                             # FR-11
    db, res = cycle
    assert res["proposals"]["explanation"].str.len().gt(0).all()
    pending = pending_proposals(db)
    assert len(pending) == len(res["proposals"]) and pending["explanation"].notna().all()


def test_proposals_respect_hard_constraints_all_together(cycle):         # FR-09, S17
    db, res = cycle
    p = res["proposals"]
    for (med, src), qty in p.groupby(["id_med", "source"])["quantity"].sum().items():
        assert qty <= source_surplus(med, src, db_path=db)
    batches = dict(_q(db, "SELECT id_batch, quantity FROM stock_batch"))
    for batch, qty in p.groupby("id_batch")["quantity"].sum().items():
        assert qty <= batches[batch]
    assert (p["days_remaining"] >= 0).all() and (p["source"] != p["destination"]).all()


def test_priority_order_s4(cycle):                                       # S4
    _, res = cycle
    assert sum(r["quantity"] for r in _proposal(res, "R001")) == 15       # critical, fully served
    r007 = next(e for e in res["escalations"] if e["id_request"] == "R007")
    assert r007["unmet"] == 5                                            # normal, partial -> escalated


def test_s11_escalation_recorded(cycle):                                 # S11
    db, res = cycle
    e = next(e for e in res["escalations"] if e["id_request"] == "R009")
    assert e["escalation"] == "ESCALATE_REPLENISHMENT" and e["unmet"] == 6
    assert _q(db, "SELECT COUNT(*) FROM history WHERE event_type='ESCALATION'")[0][0] == len(res["escalations"])


def test_rejected_candidates_are_recorded(cycle):                        # §5.1
    db, _ = cycle
    assert _q(db, "SELECT COUNT(*) FROM history WHERE event_type='CANDIDATES_REJECTED'")[0][0] > 0


def test_special_rules_need_confirmation(cycle):
    _, res = cycle
    flagged = set(res["proposals"].loc[res["proposals"].needs_confirmation, "id_request"])
    assert {"R012", "R018"} <= flagged


def test_messages_follow_the_format(cycle):                              # 5.1
    _, res = cycle
    assert res["messages"] and all(list(m) == MESSAGE_FIELDS for m in res["messages"])
    kinds = {m["msg_type"] for m in res["messages"]}
    assert {"RECOMMENDATION", "ESCALATION"} <= kinds


def test_second_cycle_replaces_old_proposals(db):
    first = run_cycle(db_path=db)
    second = run_cycle(db_path=db)
    assert len(second["withdrawn"]) == len(first["proposals"])
    assert len(pending_proposals(db)) == len(second["proposals"])        # no duplicates


# ---------------------------------------------------------------- conflict resolution (FR-10)
def test_conflict_more_urgent_request_keeps_the_stock(db):
    surplus = source_surplus("M001", "D02", db_path=db)                   # 20 in the reference data
    rows = [
        {"id_request": "R001", "processing_order": 1, "id_med": "M001", "source": "D02",
         "destination": "D01", "id_batch": "B0002", "quantity": 15},
        {"id_request": "R007", "processing_order": 9, "id_med": "M001", "source": "D02",
         "destination": "D04", "id_batch": "B0002", "quantity": surplus - 15 + 1},   # 1 too many
    ]
    accepted, blocked = verify_plan(list(reversed(rows)), db_path=db)      # order of input doesn't matter
    assert [a["id_request"] for a in accepted] == ["R001"]
    assert blocked[0]["id_request"] == "R007"
    assert blocked[0]["block_reason"] in ("EXCEEDS_SOURCE_SURPLUS", "EXCEEDS_BATCH")


def test_expired_batch_blocked_by_final_check(db):
    batch, dept, med = _q(db, "SELECT id_batch, id_department, id_med FROM stock_batch WHERE id_batch='B0037'")[0]
    dest = "PH01" if dept != "PH01" else "D01"
    _, blocked = verify_plan([{"id_request": "R001", "processing_order": 1, "id_med": med, "source": dept,
                               "destination": dest, "id_batch": batch, "quantity": 1}], db_path=db)
    assert blocked and blocked[0]["block_reason"] in ("EXPIRED_BATCH", "REQUEST_MISMATCH")


# ---------------------------------------------------------------- pharmacist decisions
def test_approval_moves_stock_and_closes_request(cycle):                 # S12
    db, res = cycle
    reco = _proposal(res, "R001")[0]
    src0, dst0 = _total(db, "M001", reco["source"]), _total(db, "M001", "D01")
    assert approve(reco["id_reco"], db_path=db)["ok"]
    assert _total(db, "M001", reco["source"]) == src0 - reco["quantity"]
    assert _total(db, "M001", "D01") == dst0 + reco["quantity"]
    assert _q(db, "SELECT status FROM request WHERE id_request='R001'")[0][0] == "fulfilled"
    again = run_cycle(db_path=db)                                        # R001 not proposed again
    assert not _proposal(again, "R001")


def test_rejection_leaves_stock_unchanged(cycle):                        # S13
    db, res = cycle
    reco = _proposal(res, "R001")[0]
    before = _stock(db)
    assert reject(reco["id_reco"], "test", db_path=db)["ok"]
    assert _stock(db) == before
    assert _q(db, "SELECT status FROM request WHERE id_request='R001'")[0][0] == "pending"


def test_confirmation_required_for_special_medication(cycle):
    db, res = cycle
    reco = _proposal(res, "R012")[0]
    refused = approve(reco["id_reco"], db_path=db)
    assert not refused["ok"] and "confirmation" in refused["error"]
    assert approve(reco["id_reco"], handling_confirmed=True, db_path=db)["ok"]


def test_double_approval_is_refused(cycle):
    db, res = cycle
    reco = _proposal(res, "R003")[0]
    assert approve(reco["id_reco"], db_path=db)["ok"]
    assert not approve(reco["id_reco"], db_path=db)["ok"]