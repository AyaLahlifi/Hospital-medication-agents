"""Agent messages as a timeline (read only, display only).

Every row of the `history` table becomes one message, with:
  - the simulation day it belongs to. History keeps the real clock time, so the day is rebuilt
    from the CLOCK_ADVANCED events written by the Stock Agent (advance_day): rows are read in
    insertion order (SQLite rowid) and every CLOCK_ADVANCED row opens the next simulated day;
  - the agent that wrote it, and the agents whose result it reports (an explanation written by
    the Coordinator contains the Priority Agent's order, the Planning Agent's risk check and the
    Expiry Agent's plan);
  - a short summary, key facts and a detailed view, rebuilt ONLY from the text the agent wrote
    (the known French sentence patterns of the agents). A sentence that matches no pattern is
    shown as it is (translated by i18n.text). Nothing is invented and the agents are not changed.

The database is opened with data.read_only_connection() (SQLite mode=ro): this module cannot write.
"""
import ast
import re
from contextlib import closing

from config import DB_PATH
from dashboard import data, i18n

# ---------------------------------------------------------------- agents shown in the filter
AGENT_ORDER = ("St", "Fc", "Pr", "Pl", "Rd", "Ex", "Co")
AGENTS = {
    "St": ("Stock Agent", "Records every stock event, validates requests and moves the stock after approval."),
    "Fc": ("Forecast Agent", "Recalculates the expected needs of the next 7 days."),
    "Pr": ("Priority Agent", "Orders the open requests: urgency first, then arrival time."),
    "Pl": ("Planning Agent", "Detects upcoming shortages and checks that a sender stays safe in a busy week."),
    "Rd": ("Redistribution Agent", "Tests every possible sender against the hard safety rules."),
    "Ex": ("Expiry Agent", "Chooses the plan: need covered, then soonest expiry, fewer trips, lower cost."),
    "Co": ("Coordinator", "Re-checks the plan, sends the proposals and escalates what cannot be covered."),
    "Ph": ("Pharmacist", "Approves or rejects every proposed transfer."),
    "Sy": ("Simulation clock", "Moves the simulated date forward."),
}

REJECTION_REASONS = {
    "SOURCE_HAS_OPEN_REQUEST": "has its own open request",
    "NO_TRANSFERABLE_SURPLUS": "no spare stock",
    "EXPIRED_BATCH": "expired batch",
    "RISKY_UNDER_HIGH_DEMAND": "would run short in a busy week",
}
REQUEST_STATUS = {"pending": "pending", "partially_fulfilled": "partially fulfilled",
                  "fulfilled": "fulfilled", "rejected": "refused"}
RECO_STATUS = {"proposed": ("Waiting for your decision", "warn"), "approved": ("Approved: stock moved", "ok"),
               "rejected": ("Rejected or withdrawn", "info"), "escalated": ("Escalated", "bad")}

_CLOCK = re.compile(r"Date de simulation (\d{4}-\d{2}-\d{2}) -> (\d{4}-\d{2}-\d{2})")


# ================================================================ reading
def events(db_path=DB_PATH):
    """{"ok", "events": [...oldest first], "current_date", "start_date", "days": [(day, date)]}.
    Each event: rowid, id_event, time ('HH:MM'), timestamp, event_type, details, sim_date, day."""
    status = data.database_status(db_path)
    if not status["ok"]:
        return {"ok": False, "error": status["message"], "events": [], "days": []}
    with closing(data.read_only_connection(db_path)) as conn:
        rows = conn.execute("SELECT rowid, id_event, timestamp, event_type, details FROM history "
                            "ORDER BY rowid").fetchall()
        sim = conn.execute("SELECT value FROM config WHERE parameter = 'SIMULATION_DATE'").fetchone()
        start = conn.execute("SELECT value FROM config WHERE parameter = 'SIMULATION_START'").fetchone()
    current_date = sim[0] if sim else None
    start_date = (start[0] if start else None) or data.initial_simulation_date()
    first_clock = next((_CLOCK.search(r[4] or "") for r in rows if r[3] == "CLOCK_ADVANCED"
                        and _CLOCK.search(r[4] or "")), None)
    day_date = first_clock.group(1) if first_clock else current_date
    out = []
    for rowid, id_event, timestamp, kind, details in rows:
        if kind == "CLOCK_ADVANCED":
            moved = _CLOCK.search(details or "")
            if moved:
                day_date = moved.group(2)
        out.append({"rowid": rowid, "id_event": id_event, "timestamp": str(timestamp or ""),
                    "time": str(timestamp or "")[11:16], "event_type": kind, "details": str(details or ""),
                    "sim_date": day_date, "day": _day(day_date, start_date)})
    days = sorted({(e["day"], e["sim_date"]) for e in out if e["sim_date"]}, key=lambda d: d[1])
    if current_date and current_date not in {d for _, d in days}:
        days.append((_day(current_date, start_date), current_date))
    return {"ok": True, "events": out, "current_date": current_date, "start_date": start_date,
            "days": days}


def _day(sim_date, start_date):
    try:
        return data.day_number(sim_date, start_date)
    except (TypeError, ValueError):
        return None


def recommendation_statuses(db_path=DB_PATH):
    """{id_reco: status} of the recommendation table (read only), to show the final result."""
    if not data.database_status(db_path)["ok"]:
        return {}
    with closing(data.read_only_connection(db_path)) as conn:
        return dict(conn.execute("SELECT id_reco, status FROM recommendation").fetchall())


def request_index(db_path=DB_PATH):
    """{id_request: (id_med, id_department, status)} of the request table (read only)."""
    if not data.database_status(db_path)["ok"]:
        return {}
    with closing(data.read_only_connection(db_path)) as conn:
        return {r[0]: (r[1], r[2], r[3]) for r in
                conn.execute("SELECT id_request, id_med, id_department, status FROM request").fetchall()}


def own_request_sentence(location, med_name, request_ids):
    """The rule behind SOURCE_HAS_OPEN_REQUEST (Redistribution Agent): a department that is itself
    waiting for this medicine is never asked to give it."""
    ids = f" ({', '.join(request_ids)})" if request_ids else ""
    return (f"{location} is not used as a sender: it has its own open request{ids} for {med_name}, "
            "so its stock of this medicine stays reserved for that request.")


def names(db_path=DB_PATH):
    """English display names {id_med: name}, {id_department: name}."""
    meds, locs = data._names(db_path)
    return ({k: i18n.medication(v[0]) for k, v in meds.items()},
            {k: i18n.location(k) or v for k, v in locs.items()})


# ================================================================ one message, readable
def _n(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return value


class _Names:
    def __init__(self, meds, locs):
        self.meds, self.locs, self.requests = meds or {}, locs or {}, {}

    def med(self, i):
        return self.meds.get(i, i)

    def loc(self, i):
        return self.locs.get(i, i18n.location(i))


def card(event, meds=None, locs=None, reco_status=None, requests=None):
    """Readable form of one history event. Returns a dict:
    ini, agent, role, tag, tone, title, summary, facts [(label, value)],
    sections [(heading, [lines])], original (agent text, translated), agents (set of initials
    concerned), refs {id_request, id_med, id_reco}."""
    nm = _Names(meds, locs)
    kind, text = event.get("event_type"), event.get("details") or ""
    parser = _PARSERS.get(kind)
    out = None
    if parser:
        try:
            nm.requests = requests or {}
            out = parser(text, nm, reco_status or {})
        except (AttributeError, IndexError, ValueError, TypeError):
            out = None
    if not out:
        ini, tag, tone = _DEFAULTS.get(kind, ("Sy", kind.replace("_", " ").title() if kind else "Event", "info"))
        out = {"ini": ini, "tag": tag, "tone": tone, "title": tag, "summary": i18n.text(text),
               "facts": [], "sections": [], "agents": {ini}, "refs": {}}
    out.setdefault("agents", {out["ini"]})
    out["agents"] = set(out["agents"]) | {out["ini"]}
    out.setdefault("refs", {})
    agent, role = AGENTS.get(out["ini"], ("System", ""))
    out.update(agent=agent, role=role, original=out.get("original") or i18n.text(text), time=event.get("time"),
               day=event.get("day"), sim_date=event.get("sim_date"), id_event=event.get("id_event"))
    return out


_DEFAULTS = {
    "REQUEST_REGISTERED": ("St", "Request", "info"), "REQUEST_REJECTED": ("St", "Refused", "bad"),
    "STOCK_EXIT": ("St", "Issue", "info"), "DELIVERY_RECEIVED": ("St", "Delivery", "info"),
    "BATCH_DISCARDED": ("St", "Disposal", "bad"), "NEED_PLANNED": ("Pl", "Planned need", "info"),
    "MEDICATION_ADDED": ("St", "New medicine", "ok"), "CLOCK_ADVANCED": ("Sy", "New day", "info"),
    "FORECAST_UPDATED": ("Fc", "Forecast", "info"), "RECOMMENDATION_CREATED": ("Co", "Proposal", "info"),
    "RECOMMENDATION_EXPLAINED": ("Co", "Explanation", "info"),
    "CANDIDATES_REJECTED": ("Rd", "Excluded", "warn"), "COORDINATOR_BLOCKED": ("Co", "Blocked", "bad"),
    "ESCALATION": ("Co", "Escalation", "bad"), "TRANSFER_APPROVED": ("Ph", "Approved", "ok"),
    "TRANSFER_REJECTED": ("Ph", "Rejected", "warn"), "HISTORY_SIMULATED": ("Sy", "History", "info"),
}


def _clean(text):
    """A rule label without the internal scenario code of the specification (e.g. ' (S15)')."""
    return re.sub(r"\s*\(S\d+\)", "", str(text or "")).strip()


def _plural(n, word):
    return f"{n} {word}" + ("" if str(n) == "1" else "s")


def _explained(text, nm, statuses):
    head = re.match(r"(R\w+) \((\w+), ordre (\d+)\) : (\d+) u\. de (\w+), lot (\w+) "
                    r"\(péremption ([\d-]+), J-(-?\d+)\), (\w+) -> (\w+)\.", text)
    rid, urgency, order, qty, med, lot, expiry, days, src, dst = head.groups()
    facts = [("Medicine", nm.med(med)), ("Quantity", f"{qty} units"),
             ("Batch", f"{lot} · expires {expiry} ({days} days left)"),
             ("Route", f"{nm.loc(src)} → {nm.loc(dst)}")]
    checks = []
    if "lot non périmé" in text:
        checks.append("Batch not expired.")
    if "quantité du lot" in text:
        checks.append("Enough units in the batch.")
    surplus = re.search(r"surplus de la source \((\d+) u\.\)", text)
    if surplus:
        checks.append(f"Sender keeps its safety stock: {surplus.group(1)} spare units.")
    if "quantité restante de la demande" in text:
        checks.append("Not more than the quantity still requested.")
    agents = {"Co", "Pr", "Rd"}
    risks = []
    warn = re.search(r"ATTENTION : condition '(\w+)'", text)
    if warn:
        risks.append(f"Special handling ({i18n.transfer_rule(warn.group(1))}): you must confirm it before approving.")
    risk = re.search(r"RISQUE : Sûr en scénario (\w+) \(surplus (\d+)\) mais pas en demande forte "
                     r"\(surplus (\d+)\) ; politique : (\w+)", text)
    if risk:
        agents.add("Pl")
        scen, s_exp, s_high, policy = risk.groups()
        risks += [f"{i18n.scenario(scen)} demand: safe (sender keeps {s_exp} spare units).",
                  f"Busy week: not safe (only {s_high} spare units).",
                  "Policy: flagged for your attention." if policy == "flag" else f"Policy: {policy}."]
    plan_lines = []
    plan = re.search(r"Plan retenu par recherche (gloutonne|par énumération) \((.*?)\)\. Critères", text)
    if plan:
        agents.add("Ex")
        for q, b, s, d, j in re.findall(r"(\d+)u (\w+) (\w+)→(\w+) \(J-(-?\d+)\)", plan.group(2)):
            plan_lines.append(f"{q} units of batch {b}: {nm.loc(s)} → {nm.loc(d)} ({j} days left).")
        crit = re.search(r"1\) (\d+)/(\d+) u\. fournies, (\d+) non couvertes ; 2\) (\d+) u\. proches de la "
                         r"péremption utilisées.*?; 3\) (\d+) transfert\(s\) ; 4\) coût ([\d.]+) MAD", text)
        if crit:
            sup, need, unmet, near, trips, cost = crit.groups()
            plan_lines += [f"{sup}/{need} units supplied, {unmet} not covered.",
                           f"{near} near-expiry units used.",
                           f"{_plural(trips, 'transfer')}, estimated cost {cost} MAD."]
            facts.append(("Plan", f"{_plural(trips, 'transfer')} · cost {cost} MAD"))
        plan_lines.append("Search: " + ("greedy" if plan.group(1) == "gloutonne" else "full enumeration")
                          + (" · same result as the reference search." if "Identique à la stratégie" in text
                             else " · see the reference comparison in the agent text."))
    sections = [("Decision", [f"Request {rid} · {i18n.urgency(urgency).lower()} urgency · processed in position {order} "
                              "by the Priority Agent."])]
    sections.append(("Checks passed", checks))
    if risks:
        sections.append(("Risks and warnings", risks))
    if plan_lines:
        sections.append(("Plan chosen by the Expiry Agent", plan_lines))
    tone = "warn" if (risk or warn) else "info"
    return {"ini": "Co", "tag": f"{rid} · {i18n.urgency(urgency).capitalize()}", "tone": tone,
            "title": f"Transfer proposal · priority {order}",
            "summary": f"Send {qty} × {nm.med(med)} from {nm.loc(src)} to {nm.loc(dst)}."
                       + (" Check the risk before approving." if risk else "")
                       + (" Special handling to confirm." if warn else ""),
            "facts": facts, "sections": sections, "agents": agents,
            "refs": {"id_request": rid, "id_med": med}}


def _created(text, nm, statuses):
    m = re.match(r"(REC\w+) : (\d+) x (\w+), lot (\w+), (\w+) -> (\w+)\. Règles : (.*)$", text)
    reco, qty, med, lot, src, dst, rules = m.groups()
    rule_list = [r.strip() for r in rules.split(",") if r.strip()]
    status = RECO_STATUS.get(statuses.get(reco), None)
    sections = [("Rules applied", [_clean(i18n.text(data.RULE_CODES.get(r, r))) or r for r in rule_list])]
    if status:
        sections.append(("Result", [status[0] + "."]))
    risky = "HC_RISKY_UNDER_HIGH_DEMAND" in rules
    return {"ini": "Co", "tag": reco, "tone": "warn" if risky else "info", "title": "Proposal created",
            "summary": f"{qty} × {nm.med(med)} from {nm.loc(src)} to {nm.loc(dst)} (batch {lot})."
                       + (" Risky in a busy week." if risky else ""),
            "facts": [("Medicine", nm.med(med)), ("Quantity", f"{qty} units"), ("Batch", lot),
                      ("Route", f"{nm.loc(src)} → {nm.loc(dst)}")] + ([("Status", status[0])] if status else []),
            "sections": sections, "agents": {"Co", "Ex"}, "refs": {"id_reco": reco, "id_med": med}}


def _approved(text, nm, statuses):
    m = re.match(r"(REC\w+) : (\d+) x (\w+), lot (\w+), (\w+) -> (\w+)\. Demande (\w+) : (\w+)\.", text)
    reco, qty, med, lot, src, dst, rid, rstatus = m.groups()
    cond = re.search(r"Condition '(\w+)' confirmée", text)
    lines = [f"Stock moved by the Stock Agent in one transaction: {nm.loc(src)} −{qty}, {nm.loc(dst)} +{qty}.",
             f"Request {rid} is now {REQUEST_STATUS.get(rstatus, rstatus)}."]
    if cond:
        lines.append(f"Special handling confirmed by the pharmacist: {i18n.transfer_rule(cond.group(1))}.")
    return {"ini": "Ph", "tag": "Approved", "tone": "ok", "title": "Transfer approved",
            "summary": f"{qty} × {nm.med(med)} moved from {nm.loc(src)} to {nm.loc(dst)}.",
            "facts": [("Medicine", nm.med(med)), ("Quantity", f"{qty} units"), ("Batch", lot),
                      ("Route", f"{nm.loc(src)} → {nm.loc(dst)}"),
                      ("Request", f"{rid} · {REQUEST_STATUS.get(rstatus, rstatus)}")],
            "sections": [("Result", lines)], "agents": {"Ph", "St"},
            "refs": {"id_reco": reco, "id_request": rid, "id_med": med}}


def _rejected(text, nm, statuses):
    m = re.match(r"(REC\w+) rejetée\. ?(.*)$", text)
    reco, reason = m.groups()
    withdrawn = "Retirée par le Coordinator" in reason
    if withdrawn:
        return {"ini": "Co", "tag": "Withdrawn", "tone": "info", "title": "Old proposal withdrawn",
                "summary": f"{reco} was replaced by a new calculation (stock or needs changed).",
                "facts": [], "sections": [("Reason", [i18n.text(reason)])], "agents": {"Co"},
                "refs": {"id_reco": reco}}
    return {"ini": "Ph", "tag": "Rejected", "tone": "warn", "title": "Proposal rejected",
            "summary": f"{reco} rejected. The stock did not change and the request stays open.",
            "facts": [], "sections": [("Reason", [i18n.text(reason) or "No reason given."])],
            "agents": {"Ph"}, "refs": {"id_reco": reco}}


def _escalation(text, nm, statuses):
    m = re.match(r"(R\w+) \((\w+)\) : (\d+)/(\d+) u\. de (\w+) non couvertes pour (\w+)\. ?(.*)$", text)
    rid, urgency, unmet, need, med, dst, why = m.groups()
    return {"ini": "Co", "tag": f"{rid} · Escalation", "tone": "bad", "title": "Not covered inside the hospital",
            "summary": f"{nm.loc(dst)} still needs {unmet} of {need} units of {nm.med(med)}. "
                       "No department can safely give them: a restock is needed.",
            "facts": [("Medicine", nm.med(med)), ("Uncovered", f"{unmet} of {need} units"),
                      ("Department", nm.loc(dst)), ("Urgency", i18n.urgency(urgency).lower())],
            "sections": [("Reason", [i18n.text(why.rstrip("."))]),
                         ("What you can do", ["Open Requests → Restock to submit a restock request."])],
            "agents": {"Co"}, "refs": {"id_request": rid, "id_med": med, "id_department": dst,
                                       "unmet": _n(unmet)}}


def _candidates(text, nm, statuses):
    rid, _, rest = text.partition(" : ")
    rid = rid.strip()
    req = nm.requests.get(rid)
    med = req[0] if req else None
    lines, own = [], []
    for part in rest.split(" ; "):
        m = re.match(r"(\w+) (\w+)(?: \(lot (\w+)\))?", part.strip())
        if not m:
            continue
        loc, code, lot = m.groups()
        if code == "SOURCE_HAS_OPEN_REQUEST":
            ids = [r for r, (rm, rl, st) in nm.requests.items() if rm == med and rl == loc and r != rid]
            own.append(own_request_sentence(nm.loc(loc), nm.med(med) if med else "this medicine", ids))
            continue
        why = REJECTION_REASONS.get(code) or _clean(i18n.text(data.RULE_CODES.get(code, code)))
        line = f"{nm.loc(loc)}: {why}" + (f" (batch {lot})" if lot else "") + "."
        if line not in lines:
            lines.append(line)
    if not lines and not own:
        return None
    what = f" of {nm.med(med)}" if med else ""
    sections = []
    if own:
        sections.append(("Departments waiting for the same medicine", own))
    if lines:
        sections.append(("Senders excluded by a safety rule", lines))
    count = len(own) + len(lines)
    return {"ini": "Rd", "tag": f"{rid} · Excluded", "tone": "warn", "title": "Senders not used",
            "summary": f"For request {rid}{what}, {_plural(count, 'possible sender')} could not be used."
                       + (" " + own[0] if len(own) == 1 and not lines else ""),
            "facts": [], "sections": sections, "agents": {"Rd"}, "refs": {"id_request": rid, "id_med": med}}


def _blocked(text, nm, statuses):
    m = re.match(r"(R\w+) : (\d+) u\. lot (\w+) (\w+) -> (\w+) bloquées \((.*)\)\.", text)
    rid, qty, lot, src, dst, why = m.groups()
    return {"ini": "Co", "tag": f"{rid} · Blocked", "tone": "bad", "title": "Proposal blocked by the final check",
            "summary": f"{qty} units of batch {lot} from {nm.loc(src)} to {nm.loc(dst)} were not proposed.",
            "facts": [("Route", f"{nm.loc(src)} → {nm.loc(dst)}")],
            "sections": [("Reason", [i18n.text(data.RULE_CODES.get(why, why))])], "agents": {"Co"},
            "refs": {"id_request": rid}}


def _forecast(text, nm, statuses):
    m = re.match(r"Prévision ([\d-]+) -> ([\d-]+) pour (\d+) couples, base : ([^(;]+)", text)
    a, b, pairs, base = m.groups()
    hist = re.search(r"historique : (\d+) semaine", text)
    planned = re.search(r"; (\d+) couples avec besoins planifiés", text)
    based = "declared needs" if "déclarés" in base else "consumption history"
    lines = [f"Window {a} → {b}, {pairs} medicine/department pairs.", f"Based on {based}."]
    if hist:
        lines.append(f"{hist.group(1)} week(s) of history available.")
    if planned:
        lines.append(f"{planned.group(1)} pair(s) include planned needs.")
    return {"ini": "Fc", "tag": "Forecast", "tone": "info", "title": "Needs forecast updated",
            "summary": f"Needs for {a} → {b} recalculated ({based}).", "facts": [],
            "sections": [("Details", lines)], "agents": {"Fc"}}


def _exit(text, nm, statuses):
    m = re.match(r"(\d+) x (\w+) sortis de (\w+) \((.*)\)", text)
    qty, med, loc, lots = m.groups()
    return {"ini": "St", "tag": "Issue", "tone": "info", "title": "Stock issued",
            "summary": f"{qty} × {nm.med(med)} issued in {nm.loc(loc)}.",
            "facts": [("Batches used (FEFO)", lots.replace(":", ": "))], "sections": [], "agents": {"St"},
            "refs": {"id_med": med}}


def _delivery(text, nm, statuses):
    m = re.match(r"(\d+) x (\w+) reçus à (\w+), lot (\S+) \(expire ([\d-]+)\)", text)
    qty, med, loc, lot, expiry = m.groups()
    return {"ini": "St", "tag": "Delivery", "tone": "info", "title": "Supplier delivery received",
            "summary": f"{qty} × {nm.med(med)} received in {nm.loc(loc)} (batch {lot}, expires {expiry}).",
            "facts": [], "sections": [], "agents": {"St"}, "refs": {"id_med": med}}


def _discarded(text, nm, statuses):
    m = re.match(r"(\w+) \((\d+) x (\w+), (\w+)\) détruit : (.*)$", text)
    batch, qty, med, loc, why = m.groups()
    return {"ini": "St", "tag": "Disposal", "tone": "bad", "title": "Expired batch disposed of",
            "summary": f"{qty} × {nm.med(med)} destroyed in {nm.loc(loc)} (batch {batch}).",
            "facts": [], "sections": [("Reason", [i18n.text(why)])], "agents": {"St"}, "refs": {"id_med": med}}


def _planned(text, nm, statuses):
    m = re.match(r"(\d+) x (\w+) prévus pour (\w+) le ([\d-]+) : (.*)$", text)
    qty, med, loc, day, why = m.groups()
    return {"ini": "Pl", "tag": "Planned need", "tone": "info", "title": "Planned need recorded",
            "summary": f"{qty} × {nm.med(med)} reserved for {nm.loc(loc)} on {day}.",
            "facts": [], "sections": [("Reason", [why])], "agents": {"Pl", "St"}, "refs": {"id_med": med}}


def _registered(text, nm, statuses):
    m = re.match(r"(R\w+) : (\d+) x (\w+) pour (\w+) \((\w+)\)", text)
    rid, qty, med, loc, urgency = m.groups()
    return {"ini": "St", "tag": f"{rid} · Request", "tone": "info", "title": "Request registered",
            "summary": f"{nm.loc(loc)} asks for {qty} × {nm.med(med)} ({i18n.urgency(urgency).lower()}).",
            "facts": [], "sections": [("Next step", ["Handled at the next agent run."])], "agents": {"St"},
            "refs": {"id_request": rid, "id_med": med}}


def _request_refused(text, nm, statuses):
    reason, _, got = text.partition("Données reçues : ")
    got = got.strip()
    try:
        value = ast.literal_eval(got) if got.startswith("{") else None
    except (ValueError, SyntaxError):
        value = None
    if isinstance(value, dict):
        fields = [value.get("id_request"), value.get("id_med"), value.get("id_department"),
                  value.get("quantity"), value.get("urgency")]
    else:
        fields = [None] + [x.strip() for x in got.split(",")] if got else []
    facts = []
    if len(fields) >= 5:
        rid, med, loc, qty, urgency = fields[:5]
        facts = [("Medicine", nm.med(med)), ("Department", nm.loc(loc)), ("Quantity", qty),
                 ("Urgency", urgency)] + ([("Request", rid)] if rid else [])
    rid = fields[0] if fields else None
    return {"ini": "St", "tag": "Refused", "tone": "bad",
            "title": f"{rid} refused at entry" if rid else "Request refused at entry",
            "summary": i18n.text(reason.strip().rstrip(".")) + ". Nothing was recorded for it.",
            "facts": facts, "sections": [] if facts else ([("Data received", [got])] if got else []),
            "original": (i18n.text(reason.strip()) + " Data received: "
                         + ", ".join(str(f) for f in fields[1:5])) if facts else None,
            "agents": {"St"}}


def _medication_added(text, nm, statuses):
    m = re.match(r"(\w+) (.*) ajouté, seuils pour (\d+) emplacements", text)
    med, label, n = m.groups()
    return {"ini": "St", "tag": "New medicine", "tone": "ok", "title": "Medicine added",
            "summary": f"{nm.med(med)} ({label.strip()}) added with thresholds for {n} locations.",
            "facts": [], "sections": [], "agents": {"St"}, "refs": {"id_med": med}}


def _clock(text, nm, statuses):
    m = _CLOCK.search(text)
    return {"ini": "Sy", "tag": "New day", "tone": "info", "title": "Simulation moved to the next day",
            "summary": f"Date changed from {m.group(1)} to {m.group(2)}. Lots may have expired: run the agents.",
            "facts": [], "sections": [], "agents": {"Sy"}}


_PARSERS = {
    "RECOMMENDATION_EXPLAINED": _explained, "RECOMMENDATION_CREATED": _created,
    "TRANSFER_APPROVED": _approved, "TRANSFER_REJECTED": _rejected, "ESCALATION": _escalation,
    "CANDIDATES_REJECTED": _candidates, "COORDINATOR_BLOCKED": _blocked, "FORECAST_UPDATED": _forecast,
    "STOCK_EXIT": _exit, "DELIVERY_RECEIVED": _delivery, "BATCH_DISCARDED": _discarded,
    "NEED_PLANNED": _planned, "REQUEST_REGISTERED": _registered, "REQUEST_REJECTED": _request_refused,
    "MEDICATION_ADDED": _medication_added, "CLOCK_ADVANCED": _clock,
}


# ================================================================ filtering
def filter_events(cards, agent="all", day=None):
    """Cards of one simulation date (None = every date) and one agent ('all' = every agent).
    An agent sees the messages it wrote and the messages that report its result."""
    out = [c for c in cards if day is None or c.get("sim_date") == day]
    if agent and agent != "all":
        out = [c for c in out if agent in c.get("agents", ())]
    return out
