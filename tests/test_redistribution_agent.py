import sqlite3
from contextlib import closing

import pytest

from agents.redistribution_agent import run_redistribution
from agents.stock_agent import (MESSAGE_FIELDS, approve_recommendation, save_recommendation, seed_database,
                                source_surplus)


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


@pytest.fixture()
def out(db):
    return run_redistribution(export=False, db_path=db)


def _result(out, id_request):
    return next(r for r in out["results"] if r["request"]["id_request"] == id_request)


def _set_config(db, parameter, value):
    with closing(sqlite3.connect(db)) as c:
        c.execute("UPDATE config SET value = ? WHERE parameter = ?", (value, parameter))
        c.commit()


def test_s2_emergency_from_surgery(out):                                                     # S2, §6.3
    r = _result(out, "R001")
    plan = r["provisional_plan"]
    assert [(p["source"], p["id_batch"], p["quantity"]) for p in plan] == [("D02", "B0002", 15)]
    s = r["summary"]
    assert s["coverage"] == "departments" and s["escalation_quantity"] == 0
    assert (s["destination_stock"], s["destination_after"], s["destination_min"]) == (12, 27, 30)
    assert s["destination_remains_below_min"]                  # demande satisfaite mais toujours < min


def test_source_with_its_own_open_request_is_not_used(out):
    r = _result(out, "R001")                                   # D04 attend aussi du M001 (R007)
    assert "D04" not in {c["source"] for c in r["candidates"]}
    rej = next(x for x in r["rejections"] if x["source"] == "D04")
    assert rej["reason"] == "SOURCE_HAS_OPEN_REQUEST" and rej["details"]["open_requests"] == ["R007"]


def test_s3_source_without_surplus_rejected_with_reason(out):                                 # S3
    r = _result(out, "R017")
    rej = {x["source"]: x for x in r["rejections"]}
    assert rej["D02"]["reason"] == "NO_TRANSFERABLE_SURPLUS"
    assert "HC_NO_SURPLUS" in rej["D02"]["rules_applied"]
    assert {"non_expired_stock", "safety_stock", "reserved_need"} <= set(rej["D02"]["details"])


def test_s4_competing_requests_share_surplus(db):                                             # S4
    seq = _result(run_redistribution(export=False, db_path=db), "R007")["summary"]
    assert (seq["department_offer"], seq["central_offer"], seq["coverable_quantity"]) == (10, 10, 20)
    assert (seq["coverage"], seq["escalation_quantity"]) == ("partial", 5)
    alone = _result(run_redistribution(export=False, sequential=False, db_path=db), "R007")["summary"]
    assert alone["coverage"] == "departments"                  # sans R001, D02+D03 suffiraient


def test_s6_expired_batch_never_candidate(out):                                               # S6
    assert (out["candidates"]["days_remaining"] >= 0).all()
    rej = [x for x in _result(out, "R008")["rejections"] if x["reason"] == "EXPIRED_BATCH"]
    assert [x["id_batch"] for x in rej] == ["B0037"] and rej[0]["rules_applied"] == ["HC_EXPIRED_BATCH"]


def test_s16_earlier_expiring_batch_first(out):                                               # S5 / S16
    r = _result(out, "R008")
    d02 = [c for c in r["candidates"] if c["source"] == "D02"]
    assert d02[0]["id_batch"] == "B0035" and d02[0]["fefo_rank"] == 1 and d02[0]["near_expiry"]
    assert r["provisional_plan"][0]["id_batch"] == "B0035"


def test_s7_central_pharmacy_fallback(out):                                                   # S7
    r = _result(out, "R010")
    assert r["summary"]["coverage"] == "central_pharmacy" and r["summary"]["department_offer"] == 0
    assert {c["source"] for c in r["candidates"]} == {"PH01"}
    assert sum(p["quantity"] for p in r["provisional_plan"]) == 14


def test_central_pharmacy_only_when_departments_insufficient(out):
    assert "PH01" not in {c["source"] for c in _result(out, "R001")["candidates"]}


def test_s11_critical_without_safe_source_escalates(out):                                     # S11
    r = _result(out, "R009")
    assert r["request"]["urgency"] == "critical" and r["candidates"] == []
    s = r["summary"]
    assert (s["coverage"], s["escalation_quantity"], s["suggested_escalation"]) == \
           ("none", 6, "ESCALATE_REPLENISHMENT")
    assert any(x["source"] == "PH01" and x["reason"] == "EXPIRED_BATCH" for x in r["rejections"])


def test_s14_single_cheaper_transfer_preferred(out):                                          # S14
    plan = _result(out, "R016")["provisional_plan"]
    assert [(p["source"], p["quantity"], p["transfer_cost"]) for p in plan] == [("D03", 20, 5)]


def test_s15_flagged_candidate(out):                                                          # S15
    c = next(c for c in _result(out, "R017")["candidates"] if c["source"] == "D03")
    assert c["risk_decision"] == "flagged" and "HC_RISKY_UNDER_HIGH_DEMAND" in c["rules_applied"]
    assert (c["surplus_low"], c["surplus_expected"], c["surplus_high"]) == (30, 15, 0)


def test_s15_reject_policy_removes_candidate(db):
    _set_config(db, "HIGH_DEMAND_POLICY", "reject")
    r = _result(run_redistribution(export=False, db_path=db), "R017")
    assert r["candidates"] == [] and r["summary"]["coverage"] == "none"
    assert any(x["reason"] == "RISKY_UNDER_HIGH_DEMAND" for x in r["rejections"])


def test_special_transfer_rules_are_marked(out):
    assert all(c["requires_pharmacist_confirmation"] for c in _result(out, "R012")["candidates"])   # froid
    assert all(c["requires_pharmacist_confirmation"] for c in _result(out, "R018")["candidates"])   # stupéfiant
    assert not any(c["requires_pharmacist_confirmation"] for c in _result(out, "R001")["candidates"])


def test_candidates_respect_hard_limits(out, db):                                             # FR-09
    for r in out["results"]:
        need = r["request"]["remaining_quantity"]
        assert all(c["id_med"] == r["request"]["id_med"] for c in r["candidates"])      # même forme/dosage
        assert all(c["source"] != c["destination"] for c in r["candidates"])
        assert sum(p["quantity"] for p in r["provisional_plan"]) <= need
    used = out["provisional_plan"].groupby(["id_med", "source"]).quantity.sum()
    for (med, src), qty in used.items():                       # aucune source n'est sur-engagée
        assert qty <= source_surplus(med, src, db_path=db)


def test_provisional_plans_pass_stock_agent_validation(out, db):                              # FR-09, S12
    """Chaque transfert provisoire est enregistrable ET approuvable par le Stock Agent, dans
    l'ordre de priorité : aucune contrainte dure n'est violée."""
    for p in out["provisional_plan"].to_dict("records"):
        reco = save_recommendation(p["id_request"], p["source"], p["destination"], p["id_med"],
                                   p["id_batch"], int(p["quantity"]), p["rules_applied"], db_path=db)
        approve_recommendation(reco, handling_confirmed=True, db_path=db)
    with closing(sqlite3.connect(db)) as c:
        assert c.execute("SELECT MIN(quantity) FROM stock_batch").fetchone()[0] >= 0
        assert c.execute("SELECT COUNT(*) FROM history WHERE event_type='TRANSFER_APPROVED'").fetchone()[0] \
            == len(out["provisional_plan"])


def test_messages_follow_format(out):                                                         # §5.1, FR-11
    msgs = out["messages"]
    assert all(list(m) == MESSAGE_FIELDS for m in msgs)
    cands = [m for m in msgs if m["msg_type"] == "CANDIDATE"]
    rejs = [m for m in msgs if m["msg_type"] == "REJECTION"]
    assert len(cands) == len(out["candidates"]) and len(rejs) == len(out["rejections"])
    assert all(m["rules_applied"] for m in msgs)               # chaque message cite ses règles
    assert all(m["receiver"] == "ExpiryOptimizationAgent" for m in cands)
    assert all(m["receiver"] == "Coordinator" and m["status"] == "rejected" for m in rejs)


def test_redistribution_does_not_write_to_database(db):
    q = "SELECT (SELECT COUNT(*) FROM history), (SELECT COUNT(*) FROM recommendation), " \
        "(SELECT SUM(quantity) FROM stock_batch)"
    with closing(sqlite3.connect(db)) as c:
        before = c.execute(q).fetchone()
    run_redistribution(export=False, db_path=db)
    with closing(sqlite3.connect(db)) as c:
        assert c.execute(q).fetchone() == before