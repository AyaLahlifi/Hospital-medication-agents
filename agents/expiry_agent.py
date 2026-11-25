
"""Expiry optimization agent.

Searches alternative feasible plans for each request in priority order.
The selected plan is reserved in memory before the next request is processed.
No stock is changed and no recommendation is approved by this agent.
"""

from contextlib import redirect_stdout
from io import StringIO
from itertools import combinations, permutations
from math import inf

import pandas as pd

from agents.priority_agent import run_priority
from agents.redistribution_agent import (
    candidate_message,
    generate_candidates,
    load_context,
    new_commitments,
    rejection_message,
    reserve,
)
from agents.stock_agent import make_message
from config import DB_PATH


def _rule_list(value):
    """Normalize rule codes to a list."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    if isinstance(value, str):
        return [x.strip() for x in value.split(",") if x.strip()]
    return []


def _expiry_sort_key(candidate):
    """FEFO order; missing expiry information goes last."""
    days = pd.to_numeric(
        pd.Series([candidate.get("days_remaining")]),
        errors="coerce",
    ).iloc[0]
    return (
        inf if pd.isna(days) else float(days),
        str(candidate.get("id_batch", "")),
    )


def _build_plan(candidates, source_order, need):
    """Build one feasible plan using the specified order of sources.

    Within each source, batches are allocated FEFO.
    Candidate quantities and source_offer limit the allocation.
    """
    plan = []
    remaining = max(0, int(need))

    for source in source_order:
        rows = [
            c for c in candidates
            if c["source"] == source
        ]
        rows.sort(key=_expiry_sort_key)

        source_limit = min(
            max(0, int(rows[0].get("source_offer", 0))),
            sum(max(0, int(c["quantity"])) for c in rows),
        ) if rows else 0

        source_used = 0

        for candidate in rows:
            if remaining <= 0 or source_used >= source_limit:
                break

            # Reject invalid candidates before scoring.
            days = pd.to_numeric(
                pd.Series([candidate.get("days_remaining")]),
                errors="coerce",
            ).iloc[0]

            if pd.isna(days) or days < 0:
                continue

            available = max(0, int(candidate["quantity"]))
            take = min(
                available,
                remaining,
                source_limit - source_used,
            )
            if take <= 0:
                continue

            item = dict(candidate)
            item["quantity"] = take
            plan.append(item)

            remaining -= take
            source_used += take

    return plan


def _plan_score(plan, need):
    """Lexicographic score: unmet, near-expiry use, transfers, cost.

    Hard constraints are checked during plan construction, not traded
    against the score.
    """
    supplied = sum(int(p["quantity"]) for p in plan)
    unmet = max(0, int(need) - supplied)

    near_expiry_units = sum(
        int(p["quantity"])
        for p in plan
        if bool(p.get("near_expiry", False))
    )

    transfer_count = len(plan)
    total_cost = sum(
        int(p.get("transfer_cost", 0) or 0)
        for p in plan
    )
    total_minutes = sum(
        int(p.get("transfer_minutes", 0) or 0)
        for p in plan
    )

    signature = tuple(sorted(
        (
            str(p["source"]),
            str(p["id_batch"]),
            int(p["quantity"]),
        )
        for p in plan
    ))

    # Lower tuple is better.
    return (
        unmet,
        -near_expiry_units,
        transfer_count,
        total_cost,
        total_minutes,
        signature,
    )


def _search_request(candidates, need):
    """Compare feasible plans across source combinations and orders."""
    if not candidates or int(need) <= 0:
        return [], {
            "score": _plan_score([], need),
            "alternatives": [],
        }

    # Candidates supplied by Redistribution have already passed its
    # eligibility checks. Recheck essential fields defensively here.
    eligible = []
    for c in candidates:
        try:
            quantity = int(c["quantity"])
            days = float(c["days_remaining"])
        except (TypeError, ValueError, KeyError):
            continue

        if quantity <= 0 or days < 0:
            continue

        if str(c.get("risk_decision", "")).lower() == "rejected":
            continue

        eligible.append(dict(c))

    if not eligible:
        return [], {
            "score": _plan_score([], need),
            "alternatives": [],
        }

    sources = sorted({str(c["source"]) for c in eligible})
    plans = {}

    # Enumerate every ordered subset of sources. The project has at most
    # four source locations per request, so this remains tractable.
    for size in range(1, len(sources) + 1):
        for subset in combinations(sources, size):
            for order in permutations(subset):
                plan = _build_plan(eligible, order, need)
                signature = tuple(sorted(
                    (
                        str(p["source"]),
                        str(p["id_batch"]),
                        int(p["quantity"]),
                    )
                    for p in plan
                ))
                score = _plan_score(plan, need)

                # Different source orders can produce the same plan.
                if signature not in plans or score < plans[signature][0]:
                    plans[signature] = (score, plan)

    ranked = sorted(
        plans.values(),
        key=lambda entry: entry[0],
    )
    best_score, best_plan = ranked[0]

    alternatives = [
        {"score": score, "plan": plan}
        for score, plan in ranked[1:4]
    ]

    return best_plan, {
        "score": best_score,
        "alternatives": alternatives,
    }


def _explain_plan(plan, need, search_result):
    """Explain the selected plan and the best distinct alternative."""
    supplied = sum(int(p["quantity"]) for p in plan)
    unmet = max(0, int(need) - supplied)
    total_cost = sum(
        int(p.get("transfer_cost", 0) or 0)
        for p in plan
    )
    near_units = sum(
        int(p["quantity"])
        for p in plan
        if bool(p.get("near_expiry", False))
    )

    best_alternative = next(
        (
            alt for alt in search_result["alternatives"]
            if _plan_score(alt["plan"], need)
            != search_result["score"]
        ),
        None,
    )

    if best_alternative is None:
        comparison = "No better distinct feasible alternative was found."
    else:
        other = best_alternative["plan"]
        other_cost = sum(
            int(p.get("transfer_cost", 0) or 0)
            for p in other
        )
        comparison = (
            f"Best alternative: {len(other)} transfer(s), "
            f"cost {other_cost}."
        )

    return (
        f"Selected plan: {len(plan)} transfer(s), "
        f"{supplied}/{int(need)} unit(s) supplied, "
        f"{unmet} unmet, {near_units} near-expiry unit(s), "
        f"total transfer cost {total_cost}. {comparison}"
    )


def _optimize_one_request(candidates, need):
    plan, search_result = _search_request(candidates, need)
    explanation = _explain_plan(plan, need, search_result)

    # COST_TIEBREAK is only appropriate when cost decides between
    # plans tied on unmet quantity, near-expiry units and transfer count.
    best_score = search_result["score"]
    cost_was_decisive = any(
        alt["score"][:3] == best_score[:3]
        and alt["score"][3] > best_score[3]
        for alt in search_result["alternatives"]
    )

    for item in plan:
        rules = _rule_list(item.get("rules_applied"))

        if item.get("near_expiry") and "EXPIRY_FEFO" not in rules:
            rules.append("EXPIRY_FEFO")

        if cost_was_decisive and "COST_TIEBREAK" not in rules:
            rules.append("COST_TIEBREAK")

        item["rules_applied"] = list(dict.fromkeys(rules))
        item["optimization_reason"] = explanation

    return plan, search_result


def optimize_candidates(candidates, summary=None):
    """Optimize candidate rows grouped by request.

    This utility optimizes the supplied candidate snapshot. For sequential
    reservation between requests, use run_expiry_optimization().
    """
    columns = (
        list(candidates.columns)
        if isinstance(candidates, pd.DataFrame)
        else []
    )

    if not columns or candidates.empty:
        return {
            "plan": pd.DataFrame(columns=columns),
            "messages": [],
            "summary": summary,
        }

    required = {
        "id_request", "id_med", "source", "destination",
        "id_batch", "quantity", "processing_order",
        "days_remaining", "transfer_cost", "source_type",
        "source_offer",
    }
    missing = required - set(candidates.columns)
    if missing:
        raise ValueError(
            f"Colonnes candidates manquantes : {sorted(missing)}"
        )

    need_by_request = {}
    if summary is not None and not summary.empty:
        need_by_request = {
            row["id_request"]: int(row["remaining_quantity"])
            for row in summary.to_dict("records")
        }

    selected = []
    work = candidates.sort_values(
        ["processing_order", "id_request"],
        kind="stable",
    )

    for request_id, group in work.groupby("id_request", sort=False):
        need = need_by_request.get(
            request_id,
            int(group["quantity"].sum()),
        )
        plan, _ = _optimize_one_request(
            group.to_dict("records"),
            need,
        )
        selected.extend(plan)

    plan_df = pd.DataFrame(selected)
    messages = []

    if not plan_df.empty:
        for item in plan_df.to_dict("records"):
            messages.append(
                make_message(
                    msg_type="CANDIDATE",
                    sender="ExpiryOptimizationAgent",
                    receiver="Coordinator",
                    id_request=item["id_request"],
                    id_med=item["id_med"],
                    source=item["source"],
                    destination=item["destination"],
                    id_batch=item["id_batch"],
                    quantity=int(item["quantity"]),
                    expiry_date=item.get("expiry_date"),
                    urgency=item.get("urgency"),
                    status="pending",
                    rules_applied=item["rules_applied"],
                    reason="OPTIMIZED_PLAN",
                    details={
                        "transfer_cost": item.get("transfer_cost"),
                        "days_remaining": item.get("days_remaining"),
                        "optimization_reason": item["optimization_reason"],
                    },
                )
            )

    return {
        "plan": plan_df,
        "messages": messages,
        "summary": summary,
    }


def run_expiry_optimization(db_path=DB_PATH):
    """Optimize requests sequentially and reserve each selected plan.

    The optimizer only reserves stock in memory. It does not modify the
    database, create approved transfers, or bypass pharmacist approval.
    """
    with redirect_stdout(StringIO()):
        ctx = load_context(db_path)
        ranked = run_priority(db_path=db_path)

    committed = new_commitments()
    results = []
    all_candidates = []
    all_rejections = []
    all_plan = []
    redistribution_messages = []
    optimization_messages = []

    for req in ranked.to_dict("records"):
        # Generate candidates against reservations made by earlier requests.
        with redirect_stdout(StringIO()):
            candidates, rejections, summary = generate_candidates(
                req, ctx, committed, ranked
            )

        plan, _ = _optimize_one_request(
            candidates,
            int(req["remaining_quantity"]),
        )

        # Reserve the selected plan, not the provisional redistribution plan.
        reserve(committed, plan)

        results.append({
            "request": req,
            "candidates": candidates,
            "rejections": rejections,
            "summary": summary,
            "provisional_plan": plan,
        })

        all_candidates.extend(candidates)
        all_rejections.extend(rejections)
        all_plan.extend(plan)

        redistribution_messages.extend(
            candidate_message(c, ctx) for c in candidates
        )
        redistribution_messages.extend(
            rejection_message(r, req, ctx) for r in rejections
        )

        for item in plan:
            optimization_messages.append(
                make_message(
                    msg_type="CANDIDATE",
                    sender="ExpiryOptimizationAgent",
                    receiver="Coordinator",
                    id_request=item["id_request"],
                    id_med=item["id_med"],
                    source=item["source"],
                    destination=item["destination"],
                    id_batch=item["id_batch"],
                    quantity=int(item["quantity"]),
                    expiry_date=item.get("expiry_date"),
                    urgency=item.get("urgency"),
                    status="pending",
                    rules_applied=item["rules_applied"],
                    reason="OPTIMIZED_PLAN",
                    details={
                        "transfer_cost": item.get("transfer_cost"),
                        "days_remaining": item.get("days_remaining"),
                        "optimization_reason": item["optimization_reason"],
                    },
                )
            )

    summary_df = pd.DataFrame([r["summary"] for r in results])
    candidates_df = pd.DataFrame(all_candidates)
    rejections_df = pd.DataFrame(all_rejections)
    plan_df = pd.DataFrame(all_plan)

    redistribution = {
        "results": results,
        "messages": redistribution_messages,
        "summary": summary_df,
        "candidates": candidates_df,
        "rejections": rejections_df,
        "provisional_plan": plan_df,
    }

    supplied = (
        plan_df.groupby("id_request")["quantity"].sum().to_dict()
        if not plan_df.empty
        else {}
    )

    unmet = {
        row["id_request"]: max(
            0,
            int(row["remaining_quantity"])
            - int(supplied.get(row["id_request"], 0)),
        )
        for row in summary_df.to_dict("records")
    }

    return {
        "plan": plan_df,
        "messages": optimization_messages,
        "summary": summary_df,
        "redistribution": redistribution,
        "candidate_count": len(candidates_df),
        "selected_transfer_count": len(plan_df),
        "unmet_by_request": unmet,
    }


if __name__ == "__main__":
    result = run_expiry_optimization()

    print("Candidates:", result["candidate_count"])
    print("Selected transfers:", result["selected_transfer_count"])
    print("\nOptimized plan:")

    if result["plan"].empty:
        print("No feasible transfers selected.")
    else:
        columns = [
            "id_request", "source", "destination", "id_batch",
            "quantity", "expiry_date", "transfer_cost",
            "optimization_reason",
        ]
        print(result["plan"][columns].to_string(index=False))

    print("\nUnmet quantities:")
    print(result["unmet_by_request"])