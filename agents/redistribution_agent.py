import sqlite3
from contextlib import closing

import pandas as pd

from agents.planning_agent import classify_transfer, planning_settings, residual_estimates
from agents.priority_agent import run_priority
from agents.stock_agent import KEY, load_state, make_message
from config import DB_PATH, RESULTS_DIR, SCENARIOS

CENTRAL = "central_pharmacy"
ALLOWED_RULE = "autorise"


# ---------------------------------------------------------------- contexte (lecture seule)
def load_context(db_path=DB_PATH):
    """Charge en une fois tout ce dont l'agent a besoin."""
    settings = planning_settings(db_path)
    state = load_state(db_path)
    residual = {sc: residual_estimates(state, sc, settings["required_level"]) for sc in SCENARIOS}
    with closing(sqlite3.connect(db_path)) as conn:
        departments = pd.read_sql_query("SELECT id_department, name, location_type FROM department", conn)
        costs = pd.read_sql_query("SELECT source, destination, cout, minutes_estimees FROM transfer_cost", conn)
    lots = state["lots"].copy()
    lots["days_remaining"] = (pd.to_datetime(lots["expiry_date"]) - state["sim_date"]).dt.days
    return {
        "settings": settings, "state": state, "lots": lots,
        "surplus": {sc: df.set_index(KEY)["potential_surplus"] for sc, df in residual.items()},
        "destination": residual[settings["safety_scenario"]].set_index(KEY),
        "locations": (departments.assign(is_central=departments["location_type"].eq(CENTRAL))
                      .sort_values(["is_central", "id_department"])),          # services d'abord
        "costs": costs.set_index(["source", "destination"]),
        "transfer_rule": state["medications"].set_index("id_med")["transfer_rule"],
        "catalogue": state["catalogue"].set_index("id_med"),
    }


def new_commitments():
    """Quantités déjà engagées (provisoirement) pour des demandes plus prioritaires."""
    return {"source": {}, "batch": {}}


# ---------------------------------------------------------------- génération des candidats
def _rejection(req, source, reason, rules, id_batch=None, expiry_date=None, **details):
    return {"id_request": req["id_request"], "id_med": req["id_med"], "source": source,
            "destination": req["id_department"], "id_batch": id_batch, "expiry_date": expiry_date,
            "reason": reason, "rules_applied": rules, "details": details}


def _source_candidates(req, src, ctx, committed, need, open_sources):
    """Candidats et rejets pour UNE source. Retourne (candidats, rejets, quantité offerte)."""
    med, dest, loc_type = req["id_med"], req["id_department"], src["location_type"]
    source, settings = src["id_department"], ctx["settings"]
    lots, rejections = ctx["lots"], []
    lots = lots[(lots.id_med == med) & (lots.id_department == source) & (lots.quantity > 0)]

    for b in lots[lots.days_remaining < 0].itertuples():                                 # S6
        rejections.append(_rejection(req, source, "EXPIRED_BATCH", ["HC_EXPIRED_BATCH"], b.id_batch,
                                     b.expiry_date, batch_quantity=int(b.quantity),
                                     days_remaining=int(b.days_remaining)))

    if source in open_sources:                     # la source attend elle-même ce médicament
        rejections.append(_rejection(req, source, "SOURCE_HAS_OPEN_REQUEST", ["HC_SOURCE_RESERVED_NEED"],
                                     open_requests=open_sources[source]))
        return [], rejections, 0

    used = committed["source"].get((med, source), 0)
    surplus = {sc: max(0, int(ctx["surplus"][sc].get((med, source), 0)) - used) for sc in SCENARIOS}
    configured = settings["safety_scenario"]
    if surplus[configured] == 0:                                                          # S3
        info = ctx["destination"].loc[(med, source)]
        rejections.append(_rejection(req, source, "NO_TRANSFERABLE_SURPLUS",
                                     ["HC_NO_SURPLUS", "HC_SOURCE_SAFETY_STOCK", "HC_SOURCE_RESERVED_NEED"],
                                     non_expired_stock=int(info.non_expired_stock),
                                     safety_stock=int(info.safety_stock), reserved_need=int(info.reserved_need),
                                     already_committed=used, scenario=configured))
        return [], rejections, 0

    quantity = min(surplus[configured], need)
    check = classify_transfer(quantity, surplus, settings, source)                         # S15
    if check["decision"] == "rejected":            # politique 'reject' : ne garder que la part sûre
        quantity = min(surplus["high"], need)
        if quantity == 0:
            rejections.append(_rejection(req, source, "RISKY_UNDER_HIGH_DEMAND", check["rules_applied"],
                                         surplus=surplus, policy=settings["high_demand_policy"]))
            return [], rejections, 0
        check = classify_transfer(quantity, surplus, settings, source)

    cost = ctx["costs"].loc[(source, dest)]
    rule = ctx["transfer_rule"].get(med, "MISSING_RULE")
    near = ctx["state"]["near_expiry_days"]
    eligible = lots[lots.days_remaining >= 0].sort_values(["expiry_date", "id_batch"])     # FEFO
    candidates, left = [], quantity
    for rank, b in enumerate(eligible.itertuples(), start=1):
        available = int(b.quantity) - committed["batch"].get(b.id_batch, 0)
        take = min(available, left)
        if take <= 0:
            continue
        rules = ["EXPIRY_FEFO"] + check["rules_applied"]
        candidates.append({
            "id_request": req["id_request"], "processing_order": int(req["processing_order"]),
            "urgency": req["urgency"], "id_med": med, "source": source, "source_type": loc_type,
            "destination": dest, "id_batch": b.id_batch, "expiry_date": b.expiry_date,
            "days_remaining": int(b.days_remaining), "near_expiry": int(b.days_remaining) <= near,
            "fefo_rank": rank, "quantity": take, "source_offer": quantity,
            "surplus_low": surplus["low"], "surplus_expected": surplus["expected"],
            "surplus_high": surplus["high"], "risk_decision": check["decision"],
            "transfer_cost": int(cost.cout), "transfer_minutes": int(cost.minutes_estimees),
            "transfer_rule": rule, "requires_pharmacist_confirmation": rule != ALLOWED_RULE,
            "rules_applied": rules, "risk_reason": check["reason"]})
        left -= take
        if left == 0:
            break
    return candidates, rejections, quantity - left


def generate_candidates(req, ctx, committed=None, open_requests=None):
    """Candidats + rejets + résumé de couverture pour UNE demande (dict venant de run_priority)."""
    committed = committed or new_commitments()
    med, dest, need = req["id_med"], req["id_department"], int(req["remaining_quantity"])
    open_requests = open_requests if open_requests is not None else pd.DataFrame(columns=["id_request",
                                                                                  "id_med", "id_department"])
    others = open_requests[(open_requests.id_med == med) & (open_requests.id_request != req["id_request"])]
    open_sources = others.groupby("id_department")["id_request"].apply(list).to_dict()

    candidates, rejections, offered = [], [], {"department": 0, CENTRAL: 0}
    for src in ctx["locations"].to_dict("records"):
        if src["id_department"] == dest:
            continue
        is_central = src["location_type"] == CENTRAL
        if is_central and offered["department"] >= need:    # repli seulement si les services ne suffisent pas
            continue
        c, r, q = _source_candidates(req, src, ctx, committed, need, open_sources)
        candidates += c
        rejections += r
        offered[CENTRAL if is_central else "department"] += q

    covered = min(need, offered["department"] + offered[CENTRAL])
    if offered["department"] >= need:
        coverage = "departments"
    elif covered == need:
        coverage = "central_pharmacy"                                                     # S7
    elif covered > 0:
        coverage = "partial"
    else:
        coverage = "none"                                                                 # S11
    escalation = need - covered
    dest_info = ctx["destination"].loc[(med, dest)]
    after = int(dest_info.non_expired_stock) + covered
    summary = {
        "id_request": req["id_request"], "processing_order": int(req["processing_order"]),
        "urgency": req["urgency"], "id_med": med, "destination": dest, "remaining_quantity": need,
        "department_offer": offered["department"], "central_offer": offered[CENTRAL],
        "coverable_quantity": covered, "coverage": coverage, "escalation_quantity": escalation,
        "suggested_escalation": (None if escalation == 0 else
                                 "ESCALATE_REPLENISHMENT" if offered[CENTRAL] == 0 or covered == 0
                                 else "ESCALATE_CENTRAL_PHARMACY"),
        "n_candidates": len(candidates), "n_rejections": len(rejections),
        "destination_stock": int(dest_info.non_expired_stock), "destination_min": int(dest_info.min_stock),
        "destination_after": after, "destination_remains_below_min": after < int(dest_info.min_stock),
    }
    return candidates, rejections, summary


# ---------------------------------------------------------------- plan provisoire (réservation S4)
def provisional_plan(candidates, need):
    """Plan PAR DÉFAUT, glouton, seulement pour réserver le stock entre demandes (S4).
    Ordre des sources (§5.2) : services avant pharmacie centrale ; stock proche péremption
    utilisé d'abord ; une source qui couvre seule la demande (moins de transferts) ; coût le
    plus bas ; péremption la plus proche. Le plan final est choisi par l'Expiry Optimization Agent."""
    if not candidates:
        return []
    df = pd.DataFrame(candidates)
    df["central"] = df["source_type"].eq(CENTRAL)
    df["near_units"] = df["quantity"].where(df["near_expiry"], 0)
    by_source = df.groupby("source").agg(central=("central", "first"), near_units=("near_units", "sum"),
                                         offer=("source_offer", "first"), cost=("transfer_cost", "first"),
                                         first_expiry=("expiry_date", "min"))
    by_source["covers_alone"] = by_source["offer"] >= need
    order = by_source.sort_values(["central", "near_units", "covers_alone", "cost", "first_expiry"],
                                  ascending=[True, False, False, True, True]).index
    plan, left = [], need
    for source in order:
        for c in df[df.source == source].sort_values("fefo_rank").to_dict("records"):
            take = min(c["quantity"], left)
            if take > 0:
                plan.append({**c, "quantity": take})
                left -= take
        if left == 0:
            break
    return plan


def reserve(committed, plan):
    for p in plan:
        key = (p["id_med"], p["source"])
        committed["source"][key] = committed["source"].get(key, 0) + p["quantity"]
        committed["batch"][p["id_batch"]] = committed["batch"].get(p["id_batch"], 0) + p["quantity"]


# ---------------------------------------------------------------- messages (§5.1)
def candidate_message(c, ctx):
    cat = ctx["catalogue"]
    return make_message(
        msg_type="CANDIDATE", sender="RedistributionAgent", receiver="ExpiryOptimizationAgent",
        id_request=c["id_request"], id_med=c["id_med"], forme=cat.at[c["id_med"], "forme"],
        dosage=cat.at[c["id_med"], "dosage"], source=c["source"], destination=c["destination"],
        id_batch=c["id_batch"], quantity=c["quantity"], expiry_date=c["expiry_date"], urgency=c["urgency"],
        status="pending", rules_applied=c["rules_applied"], reason=c["risk_decision"],
        details={k: c[k] for k in ("source_type", "days_remaining", "near_expiry", "fefo_rank", "source_offer",
                                   "surplus_low", "surplus_expected", "surplus_high", "transfer_cost",
                                   "transfer_minutes", "transfer_rule", "requires_pharmacist_confirmation",
                                   "risk_reason")})


def rejection_message(r, req, ctx):
    cat = ctx["catalogue"]
    return make_message(
        msg_type="REJECTION", sender="RedistributionAgent", receiver="Coordinator",
        id_request=r["id_request"], id_med=r["id_med"], forme=cat.at[r["id_med"], "forme"],
        dosage=cat.at[r["id_med"], "dosage"], source=r["source"], destination=r["destination"],
        id_batch=r["id_batch"], expiry_date=r["expiry_date"], urgency=req["urgency"], status="rejected",
        rules_applied=r["rules_applied"], reason=r["reason"], details=r["details"])


# ---------------------------------------------------------------- orchestration
def run_redistribution(export=True, sequential=True, db_path=DB_PATH):
    """Traite toutes les demandes ouvertes dans l'ordre de priorité.
    sequential=True : le plan provisoire de chaque demande est réservé avant la suivante (S4)."""
    ctx = load_context(db_path)
    ranked = run_priority(db_path=db_path)
    committed = new_commitments()
    results, messages = [], []
    for req in ranked.to_dict("records"):
        cands, rejs, summary = generate_candidates(req, ctx, committed, ranked)
        plan = provisional_plan(cands, int(req["remaining_quantity"]))
        if sequential:
            reserve(committed, plan)
        results.append({"request": req, "candidates": cands, "rejections": rejs,
                        "summary": summary, "provisional_plan": plan})
        messages += [candidate_message(c, ctx) for c in cands]
        messages += [rejection_message(r, req, ctx) for r in rejs]

    tables = {
        "summary": pd.DataFrame([r["summary"] for r in results]),
        "candidates": pd.DataFrame([c for r in results for c in r["candidates"]]),
        "rejections": pd.DataFrame([x for r in results for x in r["rejections"]]),
        "provisional_plan": pd.DataFrame([p for r in results for p in r["provisional_plan"]]),
    }
    if export:
        folder = RESULTS_DIR / f"{ctx['state']['sim_date_text']}_redistribution"
        folder.mkdir(parents=True, exist_ok=True)
        for name, df in tables.items():
            df.to_csv(folder / f"{name}.csv", index=False, encoding="utf-8-sig")
        print("Résultats exportés dans :", folder)
    return {"results": results, "messages": messages, **tables}


if __name__ == "__main__":
    out = run_redistribution()
    cols = ["processing_order", "id_request", "urgency", "id_med", "destination", "remaining_quantity",
            "department_offer", "central_offer", "coverage", "escalation_quantity",
            "destination_after", "destination_min"]
    print(out["summary"][cols].to_string(index=False))
    print("\nPlan provisoire (réservation entre demandes) :")
    print(out["provisional_plan"][["id_request", "source", "destination", "id_batch", "expiry_date",
                                   "quantity", "transfer_cost", "risk_decision"]].to_string(index=False))
    print("\nRejets par motif :", out["rejections"]["reason"].value_counts().to_dict())