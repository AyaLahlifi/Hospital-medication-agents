"""Expiry Optimization Agent.

Official algorithm: GREEDY SEARCH with FEFO allocation (spec §6.4, baseline).

For each request, in the order fixed by the Priority Agent:
  1. take the candidates produced by the Redistribution Agent,
  2. re-validate the candidate data it receives (defensive check: expired,
     quantity, surplus offered, same place, rejected risk). The FULL,
     independent verification of hard constraints on the current database
     is done by the Coordinator, then again by the Stock Agent at save and
     at approval (spec S17, FR-09, FR-12),
  3. build the plan step by step (greedy): at each step add the locally
     best next batch, update what is left, never go back,
  4. reserve the plan in memory before the next request (scenario S4).

Plans are compared lexicographically, in the order of spec §5.2:
  1. demand coverage      fewest unmet units
  2. expiry preference    most units from batches inside the near-expiry
                          window, then the earliest of those (fewest
                          "unit-days" left) - only where waste is a real risk
  3. number of transfers  fewest trips (one trip = one source -> destination)
  4. transfer cost        lowest cost, counted once per trip (final tie-break)
  5. signature            deterministic order, reproducible results
Request priority is NOT a plan criterion: it is constant for one request.
It decides the order BETWEEN requests (Priority Agent, §5.2 level 2).

Reference strategy (experiments only): an enumeration of ordered source
combinations, each filled FEFO. It explores more plans than greedy but NOT
every possible quantity split, so it is a benchmark, not a proven optimum.

This agent never changes the database and never approves anything.
"""

from contextlib import redirect_stdout
from functools import lru_cache
from io import StringIO
from itertools import combinations, permutations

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
from config import DATA_DIR, DB_PATH

AGENT = "ExpiryOptimizationAgent"
STRATEGIES = ("greedy", "enumeration")

# ================================================================ configuration
DEFAULTS = {
    "SEARCH_STRATEGY": "greedy",   # official algorithm; "enumeration" = reference only
    "COST_PER_TRIP": 0.0,          # MAD, optional handling cost added per trip
    "MIN_USABLE_DAYS": 0.0,        # batch must still be valid this many days after transfer
}


def load_settings(path=DATA_DIR / "config.csv"):
    """Defaults, overridden by any matching parameter found in config.csv."""
    settings = dict(DEFAULTS)
    try:
        cfg = pd.read_csv(path, encoding="utf-8-sig")
        values = dict(zip(cfg["parameter"], cfg["value"]))
    except (OSError, KeyError, ValueError):
        values = {}
    if "SEARCH_STRATEGY" in values:
        settings["SEARCH_STRATEGY"] = str(values["SEARCH_STRATEGY"]).strip().lower()
    for key in ("COST_PER_TRIP", "MIN_USABLE_DAYS"):
        if key in values:
            try:
                settings[key] = float(values[key])
            except (TypeError, ValueError):
                raise ValueError(f"config.csv : valeur invalide pour {key}") from None
    if settings["SEARCH_STRATEGY"] not in STRATEGIES:
        raise ValueError(f"SEARCH_STRATEGY invalide : {settings['SEARCH_STRATEGY']} (attendu : {STRATEGIES})")
    if settings["COST_PER_TRIP"] < 0 or settings["MIN_USABLE_DAYS"] < 0:
        raise ValueError("COST_PER_TRIP et MIN_USABLE_DAYS doivent être >= 0.")
    return settings


@lru_cache(maxsize=1)
def _default_settings():
    return load_settings()


# ================================================================ small helpers
def _num(value):
    """Float or None (handles None, NaN, strings, numpy types)."""
    v = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    return None if pd.isna(v) else float(v)


def _rule_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    if isinstance(value, str):
        return [x.strip() for x in value.split(",") if x.strip()]
    return []


def _signature(plan):
    return tuple(sorted((str(p["source"]), str(p["id_batch"]), int(p["quantity"])) for p in plan))


def _fefo_key(c):
    return (_num(c["days_remaining"]), str(c["id_batch"]))


# ================================================================ 1. candidate re-validation
def check_candidate(c, settings):
    """None if the candidate's own data is valid, otherwise the reason it is excluded.
    Defensive check on the data received; not a replacement for the Coordinator's check."""
    qty, days, offer = _num(c.get("quantity")), _num(c.get("days_remaining")), _num(c.get("source_offer"))
    if qty is None or qty <= 0:
        return "INVALID_QUANTITY"
    if days is None:
        return "MISSING_EXPIRY"
    if days < 0:
        return "EXPIRED_BATCH"
    if days < settings["MIN_USABLE_DAYS"]:
        return "EXPIRES_BEFORE_USE"
    if offer is None or offer <= 0:
        return "NO_TRANSFERABLE_SURPLUS"
    if str(c.get("source")) == str(c.get("destination")):
        return "SAME_SOURCE_AND_DESTINATION"
    if str(c.get("risk_decision", "")).strip().lower() == "rejected":
        return "REJECTED_BY_DEMAND_SCENARIO"
    return None


def split_candidates(candidates, settings):
    eligible, excluded = [], []
    for c in candidates:
        reason = check_candidate(c, settings)
        if reason is None:
            eligible.append(dict(c))
        else:
            excluded.append({"id_request": c.get("id_request"), "source": c.get("source"),
                             "id_batch": c.get("id_batch"), "reason": reason})
    return eligible, excluded


def _source_limits(eligible):
    """Most a source may give = its smallest announced offer (most conservative)."""
    limits = {}
    for c in eligible:
        s = str(c["source"])
        limits[s] = min(limits.get(s, 10**9), int(_num(c["source_offer"])))
    return limits


# ================================================================ 2. plan evaluation (§5.2 order)
def evaluate_plan(plan, need, settings=None):
    """Measures of one plan. Nothing here is weighted: plans are compared with rank_key()."""
    s = settings or _default_settings()
    need = max(0, int(need))
    supplied = sum(int(p["quantity"]) for p in plan)

    trips, minutes = {}, {}
    for p in plan:                                   # one trip per source -> destination
        key = (str(p["source"]), str(p["destination"]))
        trips[key] = _num(p.get("transfer_cost")) or 0.0
        minutes[key] = _num(p.get("transfer_minutes")) or 0.0
    transport = sum(trips.values())

    near = [p for p in plan if p.get("near_expiry")]
    return {
        "need": need, "supplied": supplied, "unmet": max(0, need - supplied),
        "near_expiry_units": sum(int(p["quantity"]) for p in near),
        "near_unit_days": int(sum(int(p["quantity"]) * _num(p["days_remaining"]) for p in near)),
        "earliest_days": int(min(_num(p["days_remaining"]) for p in plan)) if plan else None,
        "trips": len(trips),
        "transport": round(transport, 2),
        "cost": round(transport + s["COST_PER_TRIP"] * len(trips), 2),
        "minutes": round(sum(minutes.values()), 2),
    }


def rank_key(ev, plan):
    """Lower is better. Order of spec §5.2."""
    return (ev["unmet"],                 # 1. demand coverage
            -ev["near_expiry_units"],    # 2a. use stock at risk of expiring
            ev["near_unit_days"],        # 2b. ... the earliest first (3 days beats 25 days)
            ev["trips"],                 # 3. fewer transfers
            ev["cost"],                  # 4. lower cost (final tie-breaker)
            _signature(plan))            # 5. deterministic


# ================================================================ 3. greedy search (official)
def greedy_search(eligible, need):
    """Build one plan step by step.

    At each step, every source still able to give offers its NEXT batch in FEFO
    order (so FEFO is kept inside each source). The locally best step is chosen:
      1. a near-expiry batch, the earliest first          (expiry, §5.2)
      2. a source already in the plan (no extra trip)     (transfers)
      3. the step that covers the most of what is left    (fewer future trips)
      4. the cheapest trip                                (cost)
      5. source / batch id                                (deterministic)
    Then remaining need, batch and source quantities are updated. Stops when the
    need is met or nothing eligible is left. No step is ever undone.
    """
    remaining = max(0, int(need))
    limits = _source_limits(eligible)
    by_source = {}
    for c in eligible:
        by_source.setdefault(str(c["source"]), []).append(c)
    for rows in by_source.values():
        rows.sort(key=_fefo_key)

    used_source, used_batch, plan, in_plan = {}, {}, [], set()
    while remaining > 0:
        options = []
        for source, rows in by_source.items():
            room = limits[source] - used_source.get(source, 0)
            if room <= 0:
                continue
            nxt = next((c for c in rows if int(_num(c["quantity"])) - used_batch.get(c["id_batch"], 0) > 0),
                       None)
            if nxt is None:
                continue
            take = min(int(_num(nxt["quantity"])) - used_batch.get(nxt["id_batch"], 0), room, remaining)
            near = bool(nxt.get("near_expiry"))
            new_trip = source not in in_plan
            key = (0 if near else 1,
                   _num(nxt["days_remaining"]) if near else 0,
                   1 if new_trip else 0,
                   -take,
                   (_num(nxt.get("transfer_cost")) or 0) if new_trip else 0,
                   source, str(nxt["id_batch"]))
            options.append((key, nxt, take))
        if not options:
            break
        _, chosen, take = min(options, key=lambda o: o[0])
        plan.append({**chosen, "quantity": take})
        source = str(chosen["source"])
        in_plan.add(source)
        used_source[source] = used_source.get(source, 0) + take
        used_batch[chosen["id_batch"]] = used_batch.get(chosen["id_batch"], 0) + take
        remaining -= take
    return _merge_rows(plan)


def _merge_rows(plan):
    """Two steps on the same batch become one row."""
    merged = {}
    for p in plan:
        k = (str(p["source"]), str(p["id_batch"]))
        if k in merged:
            merged[k]["quantity"] += int(p["quantity"])
        else:
            merged[k] = dict(p)
    return list(merged.values())


# ================================================================ 4. enumeration (reference only)
def build_plan(eligible, source_order, need):
    """Fill from sources in the given order, batches FEFO inside each source."""
    plan, remaining = [], max(0, int(need))
    limits = _source_limits(eligible)
    for source in source_order:
        rows = sorted((c for c in eligible if str(c["source"]) == source), key=_fefo_key)
        used = 0
        for c in rows:
            take = min(int(_num(c["quantity"])), remaining, limits[source] - used)
            if take <= 0:
                continue
            plan.append({**c, "quantity": take})
            remaining -= take
            used += take
            if remaining == 0 or used >= limits[source]:
                break
        if remaining == 0:
            break
    return plan


def enumeration_search(eligible, need):
    """Every ordered subset of sources, each filled FEFO (<= 325 orders for 5 places).
    Returns the distinct plans found. Explores more than greedy, but not every split."""
    sources = sorted({str(c["source"]) for c in eligible})
    plans = {}
    for size in range(1, len(sources) + 1):
        for subset in combinations(sources, size):
            for order in permutations(subset):
                plan = build_plan(eligible, order, need)
                if plan:
                    plans.setdefault(_signature(plan), plan)
    return list(plans.values())


# ================================================================ 5. search for one request
def _search_request(candidates, need, settings=None, compare=True):
    """Run the configured strategy. With compare=True the enumeration reference also
    runs, to report whether greedy found the same plan (spec §6.4 comparison)."""
    s = settings or _default_settings()
    eligible, excluded = split_candidates(candidates or [], s)
    info = {"strategy": s["SEARCH_STRATEGY"], "excluded": excluded, "alternatives": [],
            "reference": None, "matches_reference": None}

    if not eligible or int(need) <= 0:
        info["best"] = evaluate_plan([], need, s)
        return [], info

    greedy = greedy_search(eligible, need)
    ranked = []
    if compare or s["SEARCH_STRATEGY"] == "enumeration":
        ranked = sorted(((evaluate_plan(p, need, s), p) for p in enumeration_search(eligible, need)),
                        key=lambda e: rank_key(*e))

    if s["SEARCH_STRATEGY"] == "greedy":
        plan = greedy
    else:
        plan = ranked[0][1]
    info["best"] = evaluate_plan(plan, need, s)

    if ranked:
        ref_eval, ref_plan = ranked[0]
        info["reference"] = ref_eval
        info["matches_reference"] = rank_key(info["best"], plan)[:5] == rank_key(ref_eval, ref_plan)[:5]
        mine = _signature(plan)
        info["alternatives"] = [{"eval": ev, "plan": p} for ev, p in ranked if _signature(p) != mine][:3]
    return plan, info


# ================================================================ 6. explanation
def _describe(plan):
    return ", ".join(f"{p['quantity']}u {p['id_batch']} {p['source']}→{p['destination']} "
                     f"(J-{int(_num(p['days_remaining']))})" for p in plan)


def explain(plan, info):
    b = info["best"]
    if not plan:
        reasons = sorted({x["reason"] for x in info["excluded"]})
        why = f" Candidats exclus : {', '.join(reasons)}." if reasons else " Aucun candidat."
        return f"Aucun plan faisable ; besoin non couvert {b['unmet']}/{b['need']}.{why}"

    text = (f"Plan retenu par recherche {'gloutonne' if info['strategy'] == 'greedy' else 'par énumération'} "
            f"({_describe(plan)}). Critères (ordre §5.2) : 1) {b['supplied']}/{b['need']} u. fournies, "
            f"{b['unmet']} non couvertes ; 2) {b['near_expiry_units']} u. proches de la péremption utilisées"
            + (f" (somme {b['near_unit_days']} u.-jours)" if b["near_expiry_units"] else "")
            + f" ; 3) {b['trips']} transfert(s) ; 4) coût {b['cost']:g} MAD.")
    if info["reference"] is not None:
        r = info["reference"]
        text += (" Identique à la stratégie de référence." if info["matches_reference"] else
                 f" Référence par énumération : {r['unmet']} non couvertes, {r['near_expiry_units']} u. "
                 f"proches péremption, {r['trips']} transfert(s), coût {r['cost']:g} MAD.")
    return text


def _optimize_one_request(candidates, need, settings=None, compare=True):
    plan, info = _search_request(candidates, need, settings, compare)
    explanation = explain(plan, info)
    best = info["best"]

    # COST_TIEBREAK only when a plan equal on criteria 1-3 was more expensive.
    cost_decided = any(rank_key(a["eval"], a["plan"])[:4] == rank_key(best, plan)[:4]
                       and a["eval"]["cost"] > best["cost"] for a in info["alternatives"])
    for item in plan:
        rules = _rule_list(item.get("rules_applied"))
        if item.get("near_expiry"):
            rules.append("EXPIRY_FEFO")
        if cost_decided:
            rules.append("COST_TIEBREAK")
        item["rules_applied"] = list(dict.fromkeys(rules))
        item["plan_cost"] = best["cost"]
        item["plan_trips"] = best["trips"]
        item["optimization_reason"] = explanation
    return plan, info


def _to_message(item):
    return make_message(
        msg_type="CANDIDATE", sender=AGENT, receiver="Coordinator",
        id_request=item["id_request"], id_med=item["id_med"],
        source=item["source"], destination=item["destination"],
        id_batch=item["id_batch"], quantity=int(item["quantity"]),
        expiry_date=item.get("expiry_date"), urgency=item.get("urgency"),
        status="pending", rules_applied=item["rules_applied"], reason="OPTIMIZED_PLAN",
        details={"transfer_cost": item.get("transfer_cost"),
                 "days_remaining": item.get("days_remaining"),
                 "plan_cost": item["plan_cost"], "plan_trips": item["plan_trips"],
                 "optimization_reason": item["optimization_reason"]})


def _decision(request_id, urgency, plan, info):
    b = info["best"]
    return {"id_request": request_id, "urgency": urgency, **b,
            "strategy": info["strategy"], "matches_reference": info["matches_reference"],
            "reference": info["reference"], "selected_transfers": len(plan),
            "status": "plan_found" if plan and b["unmet"] == 0 else "partial" if plan else "escalate",
            "explanation": explain(plan, info),
            "alternatives": [a["eval"] for a in info["alternatives"]],
            "excluded": info["excluded"]}


# ================================================================ 7. public API
def optimize_candidates(candidates, summary=None, settings=None, compare=True):
    """Optimize a snapshot of candidates (DataFrame) grouped by request (no reservation)."""
    s = settings or _default_settings()
    columns = list(candidates.columns) if isinstance(candidates, pd.DataFrame) else []
    if not columns or candidates.empty:
        return {"plan": pd.DataFrame(columns=columns), "messages": [], "decisions": [], "summary": summary}

    required = {"id_request", "id_med", "source", "destination", "id_batch", "quantity",
                "processing_order", "days_remaining", "transfer_cost", "source_offer"}
    missing = required - set(columns)
    if missing:
        raise ValueError(f"Colonnes candidates manquantes : {sorted(missing)}")

    need_by_request = {}
    if summary is not None and not summary.empty:
        need_by_request = {r["id_request"]: int(r["remaining_quantity"]) for r in summary.to_dict("records")}

    selected, decisions = [], []
    work = candidates.sort_values(["processing_order", "id_request"], kind="stable")
    for request_id, group in work.groupby("id_request", sort=False):
        rows = group.to_dict("records")
        need = need_by_request.get(request_id, int(group["quantity"].sum()))
        plan, info = _optimize_one_request(rows, need, s, compare)
        selected.extend(plan)
        decisions.append(_decision(request_id, rows[0].get("urgency"), plan, info))

    return {"plan": pd.DataFrame(selected), "messages": [_to_message(i) for i in selected],
            "decisions": decisions, "summary": summary}


def run_expiry_optimization(db_path=DB_PATH, settings=None, compare=True):
    """Optimize every request in priority order, reserving each selected plan in memory."""
    s = settings or _default_settings()
    with redirect_stdout(StringIO()):
        ctx = load_context(db_path)
        ranked = run_priority(db_path=db_path)

    committed = new_commitments()
    results, decisions = [], []
    all_candidates, all_rejections, all_plan = [], [], []
    redistribution_messages = []

    for req in ranked.to_dict("records"):
        with redirect_stdout(StringIO()):
            candidates, rejections, summary = generate_candidates(req, ctx, committed, ranked)

        plan, info = _optimize_one_request(candidates, int(req["remaining_quantity"]), s, compare)
        reserve(committed, plan)          # reserve the selected plan before the next request

        results.append({"request": req, "candidates": candidates, "rejections": rejections,
                        "summary": summary, "provisional_plan": plan})
        decisions.append(_decision(req["id_request"], req.get("urgency"), plan, info))
        all_candidates.extend(candidates)
        all_rejections.extend(rejections)
        all_plan.extend(plan)
        redistribution_messages.extend(candidate_message(c, ctx) for c in candidates)
        redistribution_messages.extend(rejection_message(r, req, ctx) for r in rejections)

    summary_df = pd.DataFrame([r["summary"] for r in results])
    plan_df = pd.DataFrame(all_plan)
    candidates_df = pd.DataFrame(all_candidates)

    return {
        "plan": plan_df,
        "messages": [_to_message(i) for i in all_plan],
        "decisions": decisions,
        "summary": summary_df,
        "redistribution": {
            "results": results, "messages": redistribution_messages, "summary": summary_df,
            "candidates": candidates_df, "rejections": pd.DataFrame(all_rejections),
            "provisional_plan": plan_df,
        },
        "candidate_count": len(candidates_df),
        "selected_transfer_count": len(plan_df),
        "unmet_by_request": {d["id_request"]: d["unmet"] for d in decisions},
        "settings": s,
    }


def comparison_table(result):
    """Greedy vs enumeration reference, one row per request (spec §6.4)."""
    rows = []
    for d in result["decisions"]:
        r = d["reference"] or {}
        rows.append({"id_request": d["id_request"], "urgency": d["urgency"],
                     "greedy_unmet": d["unmet"], "ref_unmet": r.get("unmet"),
                     "greedy_near_units": d["near_expiry_units"], "ref_near_units": r.get("near_expiry_units"),
                     "greedy_trips": d["trips"], "ref_trips": r.get("trips"),
                     "greedy_cost": d["cost"], "ref_cost": r.get("cost"),
                     "same_result": d["matches_reference"]})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    result = run_expiry_optimization()
    print(f"Stratégie : {result['settings']['SEARCH_STRATEGY']} | candidats : {result['candidate_count']} "
          f"| transferts retenus : {result['selected_transfer_count']}\n")
    for d in result["decisions"]:
        print(f"[{d['id_request']} | {d['urgency']} | {d['status']}] {d['explanation']}")
    table = comparison_table(result)
    comparable = table[table["same_result"].notna()]
    print(f"\nGlouton vs référence : même résultat sur {int(comparable['same_result'].sum())}"
          f"/{len(comparable)} demandes comparables")
    print(table.to_string(index=False))
    print("\nUnmet quantities:", result["unmet_by_request"])