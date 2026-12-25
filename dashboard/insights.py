"""Read-only figures for the dashboard's notifications, transfers, restock list, impact preview
and global search (no Streamlit import, no write).

Every query uses data.read_only_connection() (SQLite mode=ro), and only on a database that
data.database_status() has validated, so a missing file is never created. Nothing is estimated
except the "if approved" preview, which is a plain subtraction / addition on the displayed stock
and is labelled as an estimate on screen (the Stock Agent re-checks everything at approval).
"""
from contextlib import closing

from config import DB_PATH
from dashboard import data, i18n

# History events that change what the agents would propose (written after the last cycle).
CHANGE_EVENTS = {"STOCK_EXIT": "issue", "DELIVERY_RECEIVED": "delivery", "BATCH_DISCARDED": "disposal",
                 "NEED_PLANNED": "planned need", "MEDICATION_ADDED": "new medicine",
                 "REQUEST_REGISTERED": "new request", "CLOCK_ADVANCED": "new day"}


def _ok(db_path):
    return data.database_status(db_path)["ok"]


def _rows(sql, params=(), db_path=DB_PATH):
    with closing(data.read_only_connection(db_path)) as conn:
        cur = conn.execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# ================================================================ transfers (real states only)
def transfers(db_path=DB_PATH, completed_limit=30):
    """{"pending": [...], "completed": [...]} from the recommendation table and the ledger.
    pending = proposals waiting for the pharmacist (status 'proposed'); completed = approved
    proposals, with the simulated date and time of their TRANSFER_IN movement. A transfer is
    written in one transaction at approval: there is no 'in transit' state in this project."""
    if not _ok(db_path):
        return {"pending": [], "completed": []}
    pending = _rows(
        "SELECT r.id_reco, r.id_request, r.source, r.destination, r.id_med, r.quantity, r.id_batch, "
        "q.urgency FROM recommendation r LEFT JOIN request q ON q.id_request = r.id_request "
        "WHERE r.status = 'proposed' ORDER BY r.id_reco", db_path=db_path)
    completed = _rows(
        "SELECT r.id_reco, r.id_request, r.source, r.destination, r.id_med, r.quantity, r.id_batch, "
        "m.movement_date, m.timestamp FROM recommendation r JOIN stock_movement m "
        "ON m.reference = r.id_reco AND m.movement_type = 'TRANSFER_IN' "
        "WHERE r.status = 'approved' ORDER BY m.timestamp DESC, m.id_movement DESC LIMIT ?",
        (int(completed_limit),), db_path=db_path)
    return {"pending": pending, "completed": completed}


# ================================================================ proposals possibly out of date
def changes_since_last_cycle(db_path=DB_PATH):
    """Events that change the agents' inputs, recorded AFTER the last agent run.
    {"last_cycle": time or None, "count": n, "kinds": {label: n}}. Empty when no cycle ran."""
    if not _ok(db_path):
        return {"last_cycle": None, "count": 0, "kinds": {}}
    last = data.last_cycle_time(db_path)
    if not last:
        return {"last_cycle": None, "count": 0, "kinds": {}}
    cycle = ", ".join("?" for _ in data.CYCLE_EVENTS)
    marks = ", ".join("?" for _ in CHANGE_EVENTS)
    # Insertion order (rowid), not the clock: an event of the same second still counts.
    end = _rows(f"SELECT MAX(rowid) AS r FROM history WHERE event_type IN ({cycle})", data.CYCLE_EVENTS,
                db_path=db_path)[0]["r"] or 0
    rows = _rows(f"SELECT event_type, COUNT(*) AS n FROM history WHERE rowid > ? AND event_type IN ({marks}) "
                 "GROUP BY event_type", (end, *CHANGE_EVENTS), db_path=db_path)
    kinds = {CHANGE_EVENTS[r["event_type"]]: int(r["n"]) for r in rows}
    return {"last_cycle": last, "count": sum(kinds.values()), "kinds": kinds}


# ================================================================ restock: what is not covered
def restock_needs(stock_rows, open_requests, escalations):
    """Two lists for the Restock panel, built only from figures already computed by the agents.
    stock_rows: cache.stock_page_data()["rows"]; open_requests: requests_page_data() rows;
    escalations: {id_request: {"unmet", "need"}} of the last agent run.
      uncovered: open requests the last run could not cover (unmet units > 0);
      shortages: locations whose usable stock is below the minimum (gap = min - stock),
                 with the open request of the same medicine and location, if any."""
    open_by_pair = {}
    for r in open_requests or []:
        if r.get("status") in ("pending", "partially_fulfilled"):
            open_by_pair.setdefault((r.get("id_med"), r.get("id_department")), r)
    uncovered = []
    for r in open_requests or []:
        esc = (escalations or {}).get(r.get("id_request"))
        if esc and r.get("status") in ("pending", "partially_fulfilled") and esc.get("unmet", 0) > 0:
            uncovered.append({"id_request": r["id_request"], "id_med": r["id_med"],
                              "id_department": r["id_department"], "unmet": int(esc["unmet"]),
                              "need": int(esc["need"]), "urgency": r.get("urgency")})
    shortages = []
    if stock_rows is not None and not getattr(stock_rows, "empty", True):
        for r in stock_rows.itertuples():
            kinds = list(r.alert_types or [])
            if not ({"SHORTAGE", "CRITICAL"} & set(kinds)):
                continue
            try:
                gap = int(r.min_stock) - int(r.non_expired_stock)
            except (TypeError, ValueError):
                continue
            if gap <= 0:
                continue
            req = open_by_pair.get((r.id_med, r.id_department))
            shortages.append({"id_med": r.id_med, "id_department": r.id_department,
                              "stock": int(r.non_expired_stock), "min": int(r.min_stock),
                              "safety": int(r.safety_stock) if r.safety_stock == r.safety_stock else None,
                              "gap": gap, "critical": "CRITICAL" in kinds,
                              "open_request": req.get("id_request") if req else None})
    shortages.sort(key=lambda s: (not s["critical"], -s["gap"]))
    return {"uncovered": uncovered, "shortages": shortages}


def last_escalations(db_path=DB_PATH):
    """{id_request: {"unmet", "need"}} of the ESCALATION events of the last agent run."""
    if not _ok(db_path):
        return {}
    out = {}
    events = data._last_cycle_events(db_path)
    for details in events[events["event_type"] == "ESCALATION"]["details"]:
        esc = data._parse_escalation(details)
        if esc:
            out[esc["id_request"]] = esc
    return out


# ================================================================ "if approved" preview
def impact(id_med, destination, lines, stock_rows):
    """Stock before -> after for the senders and the receiving department of one decision card.
    lines: [{"source", "quantity"}]. A plain estimate on the displayed usable stock; the Stock
    Agent re-checks the real constraints (surplus, reserved needs, expiry) at approval."""
    if stock_rows is None or getattr(stock_rows, "empty", True):
        return None
    rows = {r.id_department: r for r in stock_rows[stock_rows["id_med"] == id_med].itertuples()}
    out, total = [], 0
    for line in lines:
        src, qty = line.get("source"), int(line.get("quantity") or 0)
        total += qty
        r = rows.get(src)
        if r is None:
            continue
        before = int(r.non_expired_stock)
        out.append({"role": "sender", "id_department": src, "before": before, "after": before - qty,
                    "limit": int(r.safety_stock), "limit_label": "safety",
                    "ok": before - qty >= int(r.safety_stock)})
    r = rows.get(destination)
    if r is not None:
        before = int(r.non_expired_stock)
        out.append({"role": "receiver", "id_department": destination, "before": before,
                    "after": before + total, "limit": int(r.min_stock), "limit_label": "min",
                    "ok": before + total >= int(r.min_stock)})
    return out


# ================================================================ global search
def search(term, stock_medications, requests, db_path=DB_PATH, limit=8):
    """Medicines (English / French name or id), requests (id) and batches (batch number or a
    scanned GS1 code) matching `term`. [{"kind", "label", "sub", "id_med", "id_request"}]."""
    from dashboard.portal import lot_of                # same GS1 rule as the former barcode box
    text = str(term or "").strip()
    if not text:
        return []
    low = text.casefold()
    out = []
    for id_med, (name, unit) in (stock_medications or {}).items():
        en = i18n.medication(name)
        if low in str(id_med).casefold() or low in str(name).casefold() or low in str(en).casefold():
            out.append({"kind": "medicine", "label": en, "sub": f"{id_med} · {i18n.unit(unit)}", "id_med": id_med})
    for r in requests or []:
        if low == str(r.get("id_request", "")).casefold():
            out.append({"kind": "request", "label": f"Request {r['id_request']}",
                        "sub": f"{i18n.medication(r.get('medication'))} · {i18n.location(r.get('id_department'))} · "
                               f"{i18n.request_status(r.get('status'))}",
                        "id_med": r.get("id_med"), "id_request": r["id_request"]})
    if _ok(db_path) and len(text) >= 3:
        lot = lot_of(text)
        for b in _rows("SELECT id_batch, batch_number, id_med, id_department, quantity, expiry_date FROM stock_batch "
                       "WHERE batch_number = ? OR id_batch = ? ORDER BY expiry_date", (lot, lot.upper()), db_path=db_path):
            name = (stock_medications or {}).get(b["id_med"], (b["id_med"], ""))[0]
            out.append({"kind": "batch", "label": f"Batch {b['batch_number'] or b['id_batch']}",
                        "sub": f"{i18n.medication(name)} · {i18n.location(b['id_department'])} · {b['quantity']} units · "
                               f"expires {b['expiry_date']}", "id_med": b["id_med"]})
    return out[:limit]
