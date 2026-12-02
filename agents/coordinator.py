"""Coordinator Agent.

Runs the whole decision cycle, checks the result one last time, and hands the
proposals to the pharmacist. It never changes stock itself: every write goes
through the Stock Agent's functions (save / approve / reject / log_event).

One cycle (run_cycle), in the conflict-resolution order of the spec (§5.2):
  1. Forecast Agent        -> needs of the next 7 days are recomputed
  2. Stock + Planning      -> alerts and early-shortage warnings (for the screen)
  3. old proposals still waiting are withdrawn (stock or needs may have changed)
  4. Expiry Optimization   -> best plan per request, requests in priority order
                              (Priority + Redistribution run inside it)
  5. final check of the hard constraints on the CURRENT database, counting
     every proposal together (same source / batch / request used twice?).
     Rows are checked in priority order, so in a conflict the more urgent
     request keeps the stock and the other one is blocked (FR-10).
  6. valid rows saved as proposals ('proposed'), each with its explanation (FR-11)
  7. what cannot be covered is escalated (central pharmacy or replenishment)
  8. rejected candidates and blocked rows are recorded with their reason (§5.1)

Then the pharmacist decides with approve() / reject() (FR-12). Only an
approval changes stock, and the Stock Agent re-checks everything at that moment.
"""

import argparse
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing, redirect_stdout
from io import StringIO

import pandas as pd

from agents.expiry_agent import run_expiry_optimization
from agents.forecast_agent import run_forecast
from agents.planning_agent import run_planning
from agents.stock_agent import (
    DEFAULT_SAFETY_SCENARIO,
    RULE_ALLOWED,
    RULE_CODES,
    approve_recommendation,
    log_event,
    make_message,
    recommendation_to_message,
    reject_recommendation,
    run_scenario,
    save_recommendation,
    source_surplus,
)
from config import DB_PATH

AGENT = "Coordinator"
WITHDRAW_REASON = "Retirée par le Coordinator : nouveau calcul (stock ou besoins mis à jour)."

# Why a row is blocked -> rule code of the shared message format (when one exists).
BLOCK_RULES = {
    "SAME_SOURCE_AND_DESTINATION": ["HC_SAME_SOURCE_DEST"],
    "EXPIRED_BATCH": ["HC_EXPIRED_BATCH"],
    "EXCEEDS_BATCH": ["HC_QUANTITY_EXCEEDS_BATCH"],
    "EXCEEDS_SOURCE_SURPLUS": ["HC_SOURCE_SAFETY_STOCK", "HC_SOURCE_RESERVED_NEED"],
}


# ================================================================ reading the database
def _read_state(db_path):
    """Everything the final check needs, read once from the current database."""
    with closing(sqlite3.connect(db_path)) as conn:
        cfg = dict(conn.execute("SELECT parameter, value FROM config").fetchall())
        requests = {r[0]: {"id_med": r[1], "destination": r[2], "quantity": r[3], "status": r[4]}
                    for r in conn.execute("SELECT id_request, id_med, id_department, quantity, status "
                                          "FROM request")}
        approved = dict(conn.execute("SELECT id_request, SUM(quantity) FROM recommendation "
                                     "WHERE status = 'approved' GROUP BY id_request").fetchall())
        batches = {r[0]: {"id_med": r[1], "location": r[2], "quantity": r[3], "expiry_date": r[4]}
                   for r in conn.execute("SELECT id_batch, id_med, id_department, quantity, expiry_date "
                                         "FROM stock_batch")}
        rules = dict(conn.execute("SELECT id_med, transfert_inter_services FROM medication").fetchall())
    return {"sim_date": cfg["SIMULATION_DATE"],
            "scenario": cfg.get("SAFETY_CHECK_SCENARIO", DEFAULT_SAFETY_SCENARIO),
            "requests": requests, "approved": approved, "batches": batches, "rules": rules}


def _proposed_ids(db_path):
    with closing(sqlite3.connect(db_path)) as conn:
        return [r[0] for r in conn.execute(
            "SELECT id_reco FROM recommendation WHERE status = 'proposed' ORDER BY id_reco")]


# ================================================================ step 5: final check
def verify_plan(plan, db_path=DB_PATH):
    """Check every planned row against the hard constraints, ALL rows together.

    Returns (accepted, blocked). Rows are taken in priority order; each accepted
    row uses up stock, so a later (less urgent) row that would need the same
    stock is blocked. Nothing is written.
    """
    state = _read_state(db_path)
    used_batch, used_source, used_request = Counter(), Counter(), Counter()
    surplus_cache = {}
    accepted, blocked = [], []

    rows = sorted(plan, key=lambda p: (int(p.get("processing_order", 10**6)), str(p["id_request"])))
    for item in rows:
        item = dict(item)
        qty = int(item["quantity"])
        med, src, dst = item["id_med"], item["source"], item["destination"]
        req = state["requests"].get(item["id_request"])
        batch = state["batches"].get(item["id_batch"])

        if (med, src) not in surplus_cache:
            surplus_cache[(med, src)] = source_surplus(med, src, state["scenario"], db_path=db_path)

        if qty <= 0:
            reason = "INVALID_QUANTITY"
        elif req is None or req["status"] in ("fulfilled", "rejected"):
            reason = "REQUEST_CLOSED"
        elif req["id_med"] != med or req["destination"] != dst:
            reason = "REQUEST_MISMATCH"
        elif (used_request[item["id_request"]] + qty
              > req["quantity"] - state["approved"].get(item["id_request"], 0)):
            reason = "EXCEEDS_REQUEST"
        elif src == dst:
            reason = "SAME_SOURCE_AND_DESTINATION"
        elif batch is None or batch["id_med"] != med or batch["location"] != src:
            reason = "BATCH_MISMATCH"
        elif batch["expiry_date"] < state["sim_date"]:          # YYYY-MM-DD: text order = date order
            reason = "EXPIRED_BATCH"
        elif used_batch[item["id_batch"]] + qty > batch["quantity"]:
            reason = "EXCEEDS_BATCH"
        elif used_source[(med, src)] + qty > surplus_cache[(med, src)]:
            reason = "EXCEEDS_SOURCE_SURPLUS"
        else:
            reason = None

        if reason:
            item["block_reason"] = reason
            blocked.append(item)
            continue

        used_batch[item["id_batch"]] += qty
        used_source[(med, src)] += qty
        used_request[item["id_request"]] += qty
        rule = state["rules"].get(med, "MISSING_RULE")
        item["transfer_rule"] = rule
        item["needs_confirmation"] = rule != RULE_ALLOWED
        item["risk_flagged"] = str(item.get("risk_decision", "")).lower() == "flagged"
        item["source_surplus"] = surplus_cache[(med, src)]
        accepted.append(item)
    return accepted, blocked


# ================================================================ explanations
def explain_row(item):
    """One readable sentence for the pharmacist (FR-11)."""
    text = (f"{item['id_request']} ({item.get('urgency')}, ordre {item.get('processing_order')}) : "
            f"{int(item['quantity'])} u. de {item['id_med']}, lot {item['id_batch']} "
            f"(péremption {item.get('expiry_date')}, J-{item.get('days_remaining')}), "
            f"{item['source']} -> {item['destination']}. "
            f"Contraintes vérifiées : lot non périmé, quantité du lot, surplus de la source "
            f"({item['source_surplus']} u.), quantité restante de la demande.")
    if item.get("needs_confirmation"):
        text += f" ATTENTION : condition '{item['transfer_rule']}', confirmation du pharmacien requise."
    if item.get("risk_flagged"):
        text += f" RISQUE : {item.get('risk_reason')}."
    if item.get("optimization_reason"):
        text += f" {item['optimization_reason']}"
    return text


def _rules_for(item):
    rules = ["PRIORITY_RANK"] + list(item.get("rules_applied") or [])
    return [r for r in dict.fromkeys(rules) if r in RULE_CODES]


# ================================================================ one full cycle
def run_cycle(db_path=DB_PATH, refresh_forecast=True, replace_pending=True):
    """Run every agent, check the plan, save the proposals. Stock is NOT changed."""
    quiet = StringIO()
    with redirect_stdout(quiet):
        forecast = run_forecast(export=False, db_path=db_path) if refresh_forecast else None
        stock = run_scenario("expected", export=False, db_path=db_path)
        planning = run_planning(export=False, db_path=db_path)

    withdrawn = []
    if replace_pending:                                   # step 3
        for id_reco in _proposed_ids(db_path):
            reject_recommendation(id_reco, WITHDRAW_REASON, db_path=db_path)
            withdrawn.append(id_reco)

    optimized = run_expiry_optimization(db_path=db_path)  # step 4
    plan = optimized["plan"].to_dict("records") if not optimized["plan"].empty else []
    accepted, blocked = verify_plan(plan, db_path)        # step 5

    proposals, messages = [], []
    for item in accepted:                                 # step 6
        try:
            id_reco = save_recommendation(item["id_request"], item["source"], item["destination"],
                                          item["id_med"], item["id_batch"], int(item["quantity"]),
                                          _rules_for(item), db_path=db_path)
        except ValueError as err:                         # Stock Agent's own check refused it
            item["block_reason"] = f"STOCK_AGENT_REFUSED: {err}"
            blocked.append(item)
            continue
        explanation = explain_row(item)
        log_event("RECOMMENDATION_EXPLAINED", explanation, "proposed", id_reco, db_path=db_path)
        proposals.append({"id_reco": id_reco, **item, "explanation": explanation})
        messages.append(recommendation_to_message(id_reco, db_path=db_path))

    for item in blocked:                                  # step 8 (blocked rows)
        log_event("COORDINATOR_BLOCKED",
                  f"{item['id_request']} : {int(item['quantity'])} u. lot {item['id_batch']} "
                  f"{item['source']} -> {item['destination']} bloquées ({item['block_reason']}).",
                  "rejected", db_path=db_path)
        messages.append(make_message(
            msg_type="REJECTION", sender=AGENT, receiver="Pharmacist", id_request=item["id_request"],
            id_med=item["id_med"], source=item["source"], destination=item["destination"],
            id_batch=item["id_batch"], quantity=int(item["quantity"]), urgency=item.get("urgency"),
            status="rejected", rules_applied=BLOCK_RULES.get(item["block_reason"], []),
            reason=item["block_reason"].split(":")[0]))

    _record_rejected_candidates(optimized, db_path)       # step 8 (Redistribution rejections)
    escalations = _escalate(optimized, proposals, db_path)  # step 7
    messages.extend(e["message"] for e in escalations)

    return {
        "simulation_date": _read_state(db_path)["sim_date"],
        "forecast_window": forecast["window"] if forecast else None,
        "alerts": stock["alerts"],
        "early_warnings": planning["warnings"][planning["settings"]["safety_scenario"]],
        "withdrawn": withdrawn,
        "proposals": pd.DataFrame(proposals),
        "blocked": pd.DataFrame(blocked),
        "escalations": [{k: v for k, v in e.items() if k != "message"} for e in escalations],
        "decisions": optimized["decisions"],
        "messages": messages,
    }


def _record_rejected_candidates(optimized, db_path):
    """§5.1: the Coordinator records rejected candidates and the reason (one line per request)."""
    for r in optimized["redistribution"]["results"]:
        if not r["rejections"]:
            continue
        parts = [f"{x['source']} {x['reason']}" + (f" (lot {x['id_batch']})" if x.get("id_batch") else "")
                 for x in r["rejections"]]
        log_event("CANDIDATES_REJECTED", f"{r['request']['id_request']} : " + " ; ".join(parts),
                  "rejected", db_path=db_path)


def _escalate(optimized, proposals, db_path):
    """Step 7: what is still not covered goes to the central pharmacy or to replenishment."""
    proposed, from_central = Counter(), Counter()
    for p in proposals:
        proposed[p["id_request"]] += int(p["quantity"])
        if p.get("source_type") == "central_pharmacy":
            from_central[p["id_request"]] += int(p["quantity"])
    summaries = {r["summary"]["id_request"]: r["summary"] for r in optimized["redistribution"]["results"]}

    out = []
    for d in optimized["decisions"]:
        need = int(d["need"])
        unmet = need - proposed[d["id_request"]]
        if unmet <= 0:
            continue
        s = summaries.get(d["id_request"], {})
        # central pharmacy still has something to give -> ask it; otherwise replenishment
        central_left = int(s.get("central_offer", 0)) - from_central[d["id_request"]]
        code = "ESCALATE_CENTRAL_PHARMACY" if central_left > 0 else "ESCALATE_REPLENISHMENT"
        text = (f"{d['id_request']} ({d['urgency']}) : {unmet}/{need} u. de {s.get('id_med')} non couvertes "
                f"pour {s.get('destination')}. {RULE_CODES[code]}.")
        log_event("ESCALATION", text, "escalated", db_path=db_path)
        message = make_message(
            msg_type="ESCALATION", sender=AGENT, receiver="Pharmacist", id_request=d["id_request"],
            id_med=s.get("id_med"), destination=s.get("destination"), quantity=unmet,
            urgency=d["urgency"], status="escalated", rules_applied=[code], reason=code,
            details={"need": need, "proposed": need - unmet, "text": text})
        out.append({"id_request": d["id_request"], "urgency": d["urgency"], "need": need,
                    "unmet": unmet, "escalation": code, "text": text, "message": message})
    return out


# ================================================================ pharmacist decisions
def pending_proposals(db_path=DB_PATH):
    """Proposals waiting for the pharmacist, with their explanation (for the dashboard)."""
    with closing(sqlite3.connect(db_path)) as conn:
        return pd.read_sql_query(
            "SELECT r.id_reco, r.id_request, q.urgency, r.id_med, r.source, r.destination, r.id_batch, "
            "r.quantity, b.expiry_date, r.rules_applied, m.transfert_inter_services AS transfer_rule, "
            "(m.transfert_inter_services <> ?) AS needs_confirmation, "
            "(SELECT h.details FROM history h WHERE h.event_type = 'RECOMMENDATION_EXPLAINED' "
            " AND h.stock_change_reference = r.id_reco ORDER BY h.id_event DESC LIMIT 1) AS explanation "
            "FROM recommendation r JOIN request q ON q.id_request = r.id_request "
            "JOIN medication m ON m.id_med = r.id_med JOIN stock_batch b ON b.id_batch = r.id_batch "
            "JOIN priority_rules p ON p.urgency = q.urgency "
            "WHERE r.status = 'proposed' ORDER BY p.priority_rank, q.timestamp, r.id_reco",
            conn, params=(RULE_ALLOWED,))


def approve(id_reco, handling_confirmed=False, db_path=DB_PATH):
    """Pharmacist approves: the Stock Agent re-checks everything, then moves the stock."""
    try:
        approve_recommendation(id_reco, handling_confirmed=handling_confirmed, db_path=db_path)
        return {"ok": True, "id_reco": id_reco, "status": "approved"}
    except ValueError as err:
        msg = str(err)
        if "confirmation" in msg:
            hint = "Médicament sensible : approuver avec handling_confirmed=True (CLI : --confirm)."
        elif "déjà traitée" in msg:
            hint = "Cette proposition a déjà été approuvée, rejetée ou retirée."
        else:
            hint = "Stock ou besoins modifiés depuis la proposition : relancer run_cycle()."
        return {"ok": False, "id_reco": id_reco, "error": msg, "hint": hint}


def reject(id_reco, reason="", db_path=DB_PATH):
    """Pharmacist rejects: stock unchanged, the request stays open."""
    try:
        reject_recommendation(id_reco, reason, db_path=db_path)
        return {"ok": True, "id_reco": id_reco, "status": "rejected"}
    except ValueError as err:
        return {"ok": False, "id_reco": id_reco, "error": str(err)}


# ================================================================ command line (demo)
def _print_cycle(res):
    print(f"Date de simulation : {res['simulation_date']} | prévision : {res['forecast_window']}")
    print(f"Alertes stock : {res['alerts']['alert_type'].value_counts().to_dict()} | "
          f"pénuries anticipées : {len(res['early_warnings'])}")
    if res["withdrawn"]:
        print(f"Anciennes propositions retirées : {len(res['withdrawn'])}")
    print(f"\nPropositions à valider : {len(res['proposals'])}")
    for p in res["proposals"].to_dict("records"):
        flag = " [CONFIRMATION]" if p["needs_confirmation"] else ""
        flag += " [RISQUE]" if p["risk_flagged"] else ""
        print(f"  {p['id_reco']} {p['id_request']:>5} {p['urgency']:<8} {int(p['quantity']):>3} u. "
              f"{p['id_med']} lot {p['id_batch']} {p['source']}->{p['destination']}{flag}")
    if not res["blocked"].empty:
        print(f"\nLignes bloquées par le Coordinator : {len(res['blocked'])}")
        for b in res["blocked"].to_dict("records"):
            print(f"  {b['id_request']} lot {b['id_batch']} {b['source']}->{b['destination']} : {b['block_reason']}")
    print(f"\nEscalades : {len(res['escalations'])}")
    for e in res["escalations"]:
        print("  " + e["text"])


def main():
    p = argparse.ArgumentParser(description="Coordinator : cycle de décision et validation pharmacien")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("run", help="lancer un cycle complet (défaut)")
    sub.add_parser("pending", help="propositions en attente")
    a = sub.add_parser("approve"); a.add_argument("id_reco"); a.add_argument("--confirm", action="store_true")
    r = sub.add_parser("reject"); r.add_argument("id_reco"); r.add_argument("--reason", default="")
    args = p.parse_args()

    if args.cmd in (None, "run"):
        _print_cycle(run_cycle())
    elif args.cmd == "pending":
        df = pending_proposals()
        print("Aucune proposition en attente." if df.empty else
              df.drop(columns=["explanation", "rules_applied"]).to_string(index=False))
    elif args.cmd == "approve":
        print(approve(args.id_reco, handling_confirmed=args.confirm))
    elif args.cmd == "reject":
        print(reject(args.id_reco, args.reason))


if __name__ == "__main__":
    main()