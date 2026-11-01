import sqlite3
from contextlib import closing

import pytest

from agents.planning_agent import (assess_transfer, early_shortage_messages, planning_settings,
                                   residual_estimates, run_planning)
from agents.stock_agent import MESSAGE_FIELDS, load_state, run_scenario, seed_database


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


def _set_config(db, parameter, value):
    with closing(sqlite3.connect(db)) as c:
        c.execute("UPDATE config SET value = ? WHERE parameter = ?", (value, parameter))
        c.commit()


def _row(df, med, dept):
    return df[(df.id_med == med) & (df.id_department == dept)].iloc[0]


def test_settings_read_from_config(db):
    assert planning_settings(db) == {"required_level": "min_stock", "high_demand_policy": "flag",
                                     "safety_scenario": "expected"}
    _set_config(db, "HIGH_DEMAND_POLICY", "maybe")
    with pytest.raises(ValueError, match="HIGH_DEMAND_POLICY"):
        planning_settings(db)


def test_s8_early_shortage_m010_d04(db):                                                   # S8 / FR-06
    res = run_planning(export=False, db_path=db)
    row = _row(res["residual"]["expected"], "M010", "D04")
    assert (row.non_expired_stock, row.reserved_need, row.residual_stock) == (20, 25, -5)
    assert (row.required_level, row.residual_need) == (15, 20)
    assert not row.already_short and row.early_shortage           # stock 20 >= min 15 : pas de SHORTAGE
    warn = res["warnings"]["expected"]
    assert ((warn.id_med == "M010") & (warn.id_department == "D04")).any()


def test_warning_counts_by_scenario(db):
    w = run_planning(export=False, db_path=db)["warnings"]
    assert {sc: len(df) for sc, df in w.items()} == {"low": 5, "expected": 18, "high": 53}


def test_early_warnings_do_not_duplicate_stock_shortages(db):
    shortages = run_scenario("expected", export=False, db_path=db)["alerts"]
    short_keys = set(zip(*shortages[shortages.alert_type == "SHORTAGE"][["id_med", "id_department"]].values.T))
    warn = run_planning(export=False, db_path=db)["warnings"]["expected"]
    assert short_keys.isdisjoint(zip(warn.id_med, warn.id_department))
    assert (warn.residual_stock < warn.required_level).all()


def test_residual_uses_shared_surplus_definition(db):                                      # §6.2
    state = load_state(db)
    for sc in ("low", "expected", "high"):
        mine = residual_estimates(state, sc).set_index(["id_med", "id_department"]).potential_surplus
        ref = run_scenario(sc, export=False, db_path=db)["availability"]
        ref = ref.set_index(["id_med", "id_department"]).potential_surplus.astype(int)
        assert mine.sort_index().equals(ref.sort_index())


def test_required_level_is_configurable(db):
    _set_config(db, "EARLY_SHORTAGE_LEVEL", "safety_stock")
    res = run_planning(export=False, db_path=db)
    row = _row(res["residual"]["expected"], "M010", "D04")
    assert (row.required_level, row.residual_need) == (8, 13)    # -5 < safety 8 -> encore alerte
    assert len(res["warnings"]["expected"]) < 18


def test_s15_transfer_flagged_under_high_demand(db):                                        # S15
    a = assess_transfer("M017", "D03", 10, db_path=db)
    assert a["surplus"] == {"low": 30, "expected": 15, "high": 0}
    assert a["safe"] == {"low": True, "expected": True, "high": False}
    assert a["decision"] == "flagged" and a["rules_applied"] == ["HC_RISKY_UNDER_HIGH_DEMAND"]


def test_s15_reject_policy(db):
    _set_config(db, "HIGH_DEMAND_POLICY", "reject")
    a = assess_transfer("M017", "D03", 10, db_path=db)
    assert a["decision"] == "rejected" and a["rules_applied"] == ["HC_RISKY_UNDER_HIGH_DEMAND"]


def test_transfer_above_configured_surplus_rejected(db):                                    # S3
    a = assess_transfer("M001", "D02", 25, db_path=db)           # surplus expected = 20
    assert a["decision"] == "rejected" and "HC_SOURCE_SAFETY_STOCK" in a["rules_applied"]
    b = assess_transfer("M017", "D01", 1, db_path=db)            # surplus 0
    assert b["decision"] == "rejected" and b["rules_applied"] == ["HC_NO_SURPLUS"]


def test_transfer_safe_in_all_scenarios(db):
    a = assess_transfer("M010", "D03", 10, db_path=db)           # surplus 69 / 62 / 52
    assert a["decision"] == "safe" and a["rules_applied"] == []


def test_risk_table_m017_d03(db):
    risk = run_planning(export=False, db_path=db)["risk"]
    row = _row(risk, "M017", "D03")
    assert (row.surplus_low, row.surplus_expected, row.surplus_high) == (30, 15, 0)
    assert row.high_demand_risk and row.safe_under_all_scenarios == 0


def test_early_shortage_messages_follow_format(db):
    res = run_planning(export=False, db_path=db)
    msgs = res["messages"]["expected"]
    assert len(msgs) == 18 and all(list(m) == MESSAGE_FIELDS for m in msgs)
    m = next(m for m in msgs if m["id_med"] == "M010" and m["source"] == "D04")
    assert (m["msg_type"], m["sender"], m["reason"], m["rules_applied"]) == \
           ("ALERT", "PlanningAgent", "EARLY_SHORTAGE", ["R_EARLY_SHORTAGE"])
    assert (m["quantity"], m["details"]["threshold"], m["details"]["gap"]) == (-5, 15, 20)
    assert early_shortage_messages(res["warnings"]["low"].iloc[:0], load_state(db)["catalogue"]) == []


def test_planning_does_not_write_to_database(db):
    with closing(sqlite3.connect(db)) as c:
        before = c.execute("SELECT (SELECT COUNT(*) FROM history), (SELECT SUM(quantity) FROM stock_batch)").fetchone()
    run_planning(export=False, db_path=db)
    assess_transfer("M017", "D03", 10, db_path=db)
    with closing(sqlite3.connect(db)) as c:
        after = c.execute("SELECT (SELECT COUNT(*) FROM history), (SELECT SUM(quantity) FROM stock_batch)").fetchone()
    assert before == after