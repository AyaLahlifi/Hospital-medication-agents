"""Tests for the Expiry Optimization Agent.

Part A: unit tests on hand-built candidates (no database, no other agents).
Part B: integration tests on the seeded database (full pipeline).
"""
import sqlite3
from contextlib import closing

import pytest

from agents.expiry_agent import (
    DEFAULTS,
    _optimize_one_request,
    _search_request,
    comparison_table,
    enumeration_search,
    evaluate_plan,
    greedy_search,
    load_settings,
    rank_key,
    run_expiry_optimization,
)

S = dict(DEFAULTS)                                   # greedy, no per-trip fee
REF = {**DEFAULTS, "SEARCH_STRATEGY": "enumeration"}


# ================================================================ helpers
def cand(source, batch, qty, days=100, cost=4, offer=None, near=None,
         risk="safe", dest="D01"):
    """One candidate row shaped like the Redistribution Agent's output.
    near_expiry defaults to days <= 30 (NEAR_EXPIRY_DAYS of the dataset)."""
    return {
        "id_request": "RTEST", "id_med": "MTEST",
        "source": source, "destination": dest, "id_batch": batch,
        "quantity": qty, "days_remaining": days, "near_expiry": days <= 30 if near is None else near,
        "transfer_cost": cost, "transfer_minutes": 2 * cost,
        "source_offer": qty if offer is None else offer,
        "risk_decision": risk, "rules_applied": [],
    }


def sources(plan):
    return sorted({p["source"] for p in plan})


def batches(plan):
    return sorted(p["id_batch"] for p in plan)


def supplied(plan):
    return sum(int(p["quantity"]) for p in plan)


def search(c, need, settings=S):
    return _search_request(c, need, settings)


# ================================================================ PART A: settings
def test_greedy_is_the_default_strategy():
    assert DEFAULTS["SEARCH_STRATEGY"] == "greedy"


def test_unknown_strategy_refused(tmp_path):
    bad = tmp_path / "config.csv"
    bad.write_text("parameter,value,description\nSEARCH_STRATEGY,astar,x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(bad)


# ================================================================ PART A: §5.2 ranking order
def test_1_coverage_first():
    # A cheap near-expiry source covering half loses to a full plan.
    plan, info = search([cand("D02", "B1", 5, days=3, cost=1), cand("PH01", "B2", 10, days=200, cost=6)], 10)
    assert supplied(plan) == 10 and info["best"]["unmet"] == 0


def test_2_expiry_beats_trips_and_cost():
    # Using 2 near-expiry units costs an extra trip: still preferred (expiry before transfers).
    c = [cand("D02", "NEAR", 2, days=5, cost=6), cand("D03", "SAFE", 10, days=300, cost=1)]
    plan, _ = search(c, 10)
    assert batches(plan) == ["NEAR", "SAFE"]


def test_2_earlier_expiry_inside_the_window():
    # Both near expiry: 3 days beats 25 days (uses days_remaining, not only the flag).
    c = [cand("D02", "D25", 10, days=25, cost=1), cand("D03", "D3", 10, days=3, cost=6)]
    plan, info = search(c, 10)
    assert batches(plan) == ["D3"] and info["best"]["near_unit_days"] == 30


def test_2_no_expiry_preference_outside_the_window():
    # Neither batch is at risk: cost decides, not the expiry date (S14 must stay true).
    c = [cand("D02", "D400", 10, days=400, cost=3), cand("D03", "D100", 10, days=100, cost=5)]
    plan, _ = search(c, 10)
    assert batches(plan) == ["D400"]


def test_3_s14_fewer_transfers_beat_lower_total_cost():                  # S14
    c = [cand("D03", "B1", 10, cost=5), cand("D02", "B2", 5, cost=3), cand("D04", "B3", 5, cost=5)]
    plan, info = search(c, 10)
    assert sources(plan) == ["D03"] and info["best"]["trips"] == 1


def test_4_cost_is_the_final_tiebreaker():
    c = [cand("D02", "B1", 10, cost=6), cand("D03", "B2", 10, cost=3)]
    plan, _ = _optimize_one_request(c, 10, S)
    assert sources(plan) == ["D03"] and "COST_TIEBREAK" in plan[0]["rules_applied"]


def test_cost_counted_once_per_trip():
    c = [cand("D02", "B1", 5, cost=4, offer=10), cand("D02", "B2", 5, cost=4, offer=10)]
    _, info = search(c, 10)
    assert (info["best"]["transport"], info["best"]["trips"]) == (4, 1)


def test_rank_key_follows_section_5_2():
    a = evaluate_plan([cand("D02", "X", 10, days=5, cost=9)], 10, S)
    b = evaluate_plan([cand("D03", "Y", 10, days=200, cost=1)], 10, S)
    assert rank_key(a, []) < rank_key(b, [])                           # expiry before cost


# ================================================================ PART A: greedy behaviour
def test_s16_fefo_inside_a_source():                                     # S16
    c = [cand("D02", "LATE", 10, days=200, offer=10), cand("D02", "EARLY", 10, days=40, offer=10)]
    plan, _ = search(c, 10)
    assert batches(plan) == ["EARLY"]


def test_greedy_continues_in_a_source_already_used():
    # After the near-expiry batch, the rest comes from the same source: no extra trip.
    c = [cand("D02", "NEAR", 3, days=5, offer=20), cand("D02", "REST", 20, days=300, offer=20),
         cand("D03", "OTHER", 20, days=300, cost=1)]
    plan, info = search(c, 10)
    assert sources(plan) == ["D02"] and info["best"]["trips"] == 1


def test_greedy_is_not_always_optimal():
    # Spec §6.4: greedy does not guarantee the best plan. Here it takes the biggest
    # source first (A, cost 6) and finishes with B; B + C would cost 2.
    c = [cand("A", "A1", 7, cost=6), cand("B", "B1", 5, cost=1), cand("C", "C1", 5, cost=1)]
    g, _ = search(c, 10)
    r, _ = search(c, 10, REF)
    assert sources(g) == ["A", "B"] and sources(r) == ["B", "C"]
    _, info = search(c, 10)
    assert info["matches_reference"] is False


def test_enumeration_is_only_a_reference():
    c = [cand("D02", "B1", 10), cand("D03", "B2", 10)]
    assert len(enumeration_search(c, 10)) == 2                         # D02 alone, D03 alone


# ================================================================ PART A: constraints & output
def test_invalid_candidates_excluded_before_ranking():                   # S6, S15, FR-09
    c = [cand("D02", "EXPIRED", 10, days=-1),
         cand("D03", "RISKY", 10, risk="rejected"),
         cand("D01", "SAME", 10),
         cand("PH01", "NOSURPLUS", 10, offer=0),
         cand("D04", "OK", 3)]
    plan, info = search(c, 10)
    assert batches(plan) == ["OK"]
    assert {x["reason"] for x in info["excluded"]} == {
        "EXPIRED_BATCH", "REJECTED_BY_DEMAND_SCENARIO",
        "SAME_SOURCE_AND_DESTINATION", "NO_TRANSFERABLE_SURPLUS"}


def test_source_offer_is_never_exceeded():                               # S3, FR-09
    plan, _ = search([cand("D02", "B1", 30, offer=20)], 25)
    assert supplied(plan) == 20


def test_never_more_than_the_need():
    plan, _ = search([cand("D02", "B1", 50), cand("D03", "B2", 50)], 12)
    assert supplied(plan) == 12


def test_no_candidates_gives_empty_plan():                               # S11
    plan, info = search([], 10)
    assert plan == [] and info["best"]["unmet"] == 10


def test_every_selected_row_is_explained():                              # FR-11
    plan, _ = _optimize_one_request([cand("D04", "NEAR", 10, days=10)], 10, S)
    assert plan and all("§5.2" in p["optimization_reason"] for p in plan)
    assert "EXPIRY_FEFO" in plan[0]["rules_applied"]


# ================================================================ PART B: integration
@pytest.fixture()
def db(tmp_path):
    from agents.stock_agent import seed_database
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


@pytest.fixture()
def result(db):
    return run_expiry_optimization(db_path=db)


def _stock_snapshot(db):
    with closing(sqlite3.connect(db)) as c:
        return c.execute("SELECT id_batch, id_department, quantity FROM stock_batch "
                         "ORDER BY id_batch, id_department").fetchall()


def test_optimizer_never_changes_the_database(db):                       # FR-12
    before = _stock_snapshot(db)
    run_expiry_optimization(db_path=db)
    assert _stock_snapshot(db) == before


def test_no_hard_constraint_violations(result):                          # FR-09
    plan = result["plan"]
    assert (plan["quantity"] > 0).all()
    assert (plan["source"] != plan["destination"]).all()
    assert (plan["days_remaining"] >= 0).all()


def test_expired_batches_never_selected(result):                         # S6
    assert not set(result["plan"]["id_batch"]) & {"B0037", "B0045", "B0127", "B0139"}


def test_s7_r010_served_by_central_pharmacy(result):                     # S7
    plan = result["plan"]
    assert set(plan[plan.id_request == "R010"]["source"]) == {"PH01"}


def test_s11_r009_escalated(result):                                     # S11
    d = next(d for d in result["decisions"] if d["id_request"] == "R009")
    assert d["status"] == "escalate" and d["unmet"] > 0


def test_s4_critical_request_served(result):                             # S4
    assert result["unmet_by_request"]["R001"] == 0


def test_greedy_matches_reference_on_dataset(result):                    # §6.4 comparison
    table = comparison_table(result)
    comparable = table[table["same_result"].notna()]
    assert len(comparable) > 0 and comparable["same_result"].all()


def test_one_decision_per_request_with_explanation(result):              # FR-11
    assert len(result["decisions"]) == len(result["summary"])
    assert all(d["explanation"] for d in result["decisions"])


def test_messages_follow_the_format(result):                             # 5.1
    from agents.stock_agent import MESSAGE_FIELDS
    msgs = result["messages"]
    assert len(msgs) == result["selected_transfer_count"]
    assert all(list(m) == MESSAGE_FIELDS and m["sender"] == "ExpiryOptimizationAgent" for m in msgs)