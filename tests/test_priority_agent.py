import pandas as pd
import pytest

from agents.priority_agent import prioritize, priority_messages, run_priority
from agents.stock_agent import (MESSAGE_FIELDS, approve_recommendation, eligible_batches,
                                register_request, save_recommendation, seed_database)

RULES = pd.DataFrame({"urgency": ["critical", "high", "normal", "low"], "priority_rank": [1, 2, 3, 4],
                      "rule_description": ["c", "h", "n", "l"]})


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


def _req(id_request, urgency, timestamp):
    return {"id_request": id_request, "id_med": "M001", "id_department": "D01", "quantity": 1,
            "urgency": urgency, "timestamp": timestamp, "status": "pending", "remaining_quantity": 1}


def test_rank_then_arrival_then_id():                                                      # FR-05
    reqs = pd.DataFrame([_req("R3", "low", "2026-10-11T08:00:00"),
                         _req("R2", "critical", "2026-10-11T10:00:00"),
                         _req("R9", "critical", "2026-10-11T09:00:00"),
                         _req("R1", "critical", "2026-10-11T09:00:00")])           # égalité -> id
    out = prioritize(reqs, RULES)
    assert out.id_request.tolist() == ["R1", "R9", "R2", "R3"]
    assert out.processing_order.tolist() == [1, 2, 3, 4]


def test_unknown_urgency_is_refused():
    with pytest.raises(ValueError, match="urgent!!"):
        prioritize(pd.DataFrame([_req("R1", "urgent!!", "2026-10-11T09:00:00")]), RULES)


def test_order_matches_rule_table_on_dataset(db):                                          # FR-05
    out = run_priority(db_path=db)
    assert len(out) == 16                                       # R005 et R006 rejetées à l'import
    assert out.priority_rank.is_monotonic_increasing
    assert out.groupby("priority_rank").timestamp.apply(lambda s: s.is_monotonic_increasing).all()
    assert out.id_request.tolist()[:5] == ["R001", "R009", "R012", "R015", "R018"]      # critiques


def test_s4_critical_r001_served_before_normal_r007(db):                                  # S4
    order = run_priority(db_path=db).set_index("id_request").processing_order
    assert order["R001"] < order["R007"]


def test_partial_requests_stay_with_remaining_quantity(db):
    batch = eligible_batches("M001", "D02", db_path=db).iloc[0].id_batch
    approve_recommendation(save_recommendation("R001", "D02", "D01", "M001", batch, 5, "t", db_path=db),
                           db_path=db)
    row = run_priority(db_path=db).set_index("id_request").loc["R001"]
    assert (row.status, row.remaining_quantity) == ("partially_fulfilled", 10)
    approve_recommendation(save_recommendation("R001", "D02", "D01", "M001", batch, 10, "t", db_path=db),
                           db_path=db)
    assert "R001" not in run_priority(db_path=db).id_request.tolist()                     # satisfaite


def test_new_request_is_ranked(db):
    new = register_request("M002", "D01", 3, "critical", timestamp="2026-10-11T11:00:00", db_path=db)
    out = run_priority(db_path=db)
    critical = out[out.urgency == "critical"].id_request.tolist()
    assert critical[-1] == new["id_request"]                    # critique, mais arrivée la plus tardive


def test_priority_messages_follow_format(db):
    msgs = priority_messages(run_priority(db_path=db))
    assert len(msgs) == 16 and all(list(m) == MESSAGE_FIELDS for m in msgs)
    first = msgs[0]
    assert (first["msg_type"], first["id_request"], first["destination"], first["quantity"]) == \
           ("REQUEST", "R001", "D01", 15)
    assert first["rules_applied"] == ["PRIORITY_RANK"] and first["details"]["processing_order"] == 1