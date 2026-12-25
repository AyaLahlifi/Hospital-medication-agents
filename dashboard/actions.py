"""Pharmacist actions for the MediLink dashboard: the ONLY dashboard module that writes.

Every write is a thin wrapper around an existing agent function, never new business logic:
    run_day()          -> agents.coordinator.run_cycle()   (exactly once, never retried)
    approve_proposal() -> agents.coordinator.approve()     (one proposal, atomic in the Stock Agent)
    reject_proposal()  -> agents.coordinator.reject()      (one proposal, stock unchanged)
Nothing here is called automatically: the dashboard calls these functions only from a button
click (phase 4). No Streamlit import, so everything can be tested on a temporary database.

Protections, in this order, for every write:
  1. page version   : BOTH rendered_version (value when the button was drawn) and
                      current_version (value at click time) are REQUIRED. A missing one is
                      refused (missing_version); different values mean a click from an older
                      page (double click, stale page) and are refused too (stale_page). No
                      agent is called in either case;
  2. database check : data.database_status() first (the agents' sqlite3.connect() would create
                      an empty file on a missing path);
  3. process lock   : one dashboard write at a time IN THIS PROCESS (all Streamlit sessions of
                      one `streamlit run`). It does NOT protect against another process (a
                      second Streamlit, the command line, a script): there, only SQLite's own
                      per-transaction guarantees apply;
  4. errors         : every error becomes a result dict (ok=False + French message), no traceback.
  5. after success  : once the agent has written successfully, nothing that follows (reading
                      the request status, building the summary) can turn the result into a
                      failure: a failed read only shortens the message.

Limits (documented, not solved here):
  - run_cycle() is NOT one transaction: it writes in several separate steps (forecast,
    withdrawal of old proposals, new proposals, explanations, escalations). If it stops in the
    middle, the database can be left in an intermediate state. Stock (stock_batch,
    stock_movement) is never written by run_cycle(). run_day() reports what it can observe in
    history and NEVER relaunches the cycle: relaunching is the pharmacist's decision.
  - read helpers using agent functions (pending_count, pending_details) open normal SQLite
    connections that only run SELECT queries; the diagnostic uses a read-only (mode=ro) one.
"""

import sqlite3
import threading
from contextlib import closing
from datetime import datetime

from agents import coordinator, forecast_agent, stock_agent
from dashboard import security
from config import DB_PATH
from dashboard import data

PHARMACIST_REJECT_REASON = "Rejetée par le pharmacien (tableau de bord)."   # decision P2
REQUEST_STATUS_FR = {"pending": "en attente", "partially_fulfilled": "partiellement servie",
                     "fulfilled": "servie"}

_WRITE_LOCK = threading.Lock()          # one dashboard write at a time in this process


# ================================================================ helpers
def _now():
    return datetime.now().isoformat(timespec="seconds")


def _result(action, ok, message, id_reco=None, **extra):
    """Same shape for every action, so the screen can show any result the same way."""
    out = {"ok": ok, "action": action, "id_reco": id_reco, "message": message, "error": None,
           "hint": None, "needs_confirmation": False, "pending": None, "finished_at": None,
           "interrupted": False, "diagnostic": None}
    out.update(extra)
    return out


def _version_problem(action, rendered_version, current_version, id_reco=None):
    """None if the click may proceed, else a refusal result. Both versions are required:
    a missing one (missing_version) or two different ones (stale_page) block the action."""
    if rendered_version is None or current_version is None:
        return _result(action, False, "Action refusée : version de la page absente. "
                                      "Actualisez la page puis recommencez.",
                       id_reco, error="missing_version")
    if rendered_version != current_version:
        return _result(action, False, "Action ignorée : la page a changé depuis l’affichage. "
                                      "Vérifiez la vue actualisée puis recommencez.",
                       id_reco, error="stale_page")
    return None


def _database_problem(action, db_path, id_reco=None):
    """None if the database is valid, else an error result (no agent is called)."""
    status = data.database_status(db_path)
    if status["ok"]:
        return None
    return _result(action, False, status["message"], id_reco, error="database_unavailable")


def _busy_result(action, id_reco=None):
    return _result(action, False, "Une autre action du tableau de bord est en cours. "
                                  "Attendez qu’elle se termine puis recommencez.",
                   id_reco, error="busy")


def _sqlite_result(action, err, id_reco=None):
    return _result(action, False, "Base de données occupée ou indisponible : rien n’a été "
                                  "enregistré par cette action. Réessayez dans un instant.",
                   id_reco, error=f"{type(err).__name__}")


def _unexpected_result(action, err, id_reco=None):
    return _result(action, False, f"Erreur inattendue ({type(err).__name__}) : l’action n’a pas "
                                  "abouti.", id_reco, error=type(err).__name__)


# ================================================================ read-only helpers
def pending_count(db_path=DB_PATH):
    """Number of proposals waiting for the pharmacist (SELECT only, via the Coordinator).
    Raises ValueError if the database is missing or invalid (nothing is created)."""
    status = data.database_status(db_path)
    if not status["ok"]:
        raise ValueError(status["message"])
    return len(coordinator.pending_proposals(db_path=db_path))


def pending_details(db_path=DB_PATH):
    """One entry per waiting proposal, grouped by request, in the Coordinator's order:
    {id_request: [{id_reco, source, id_batch, quantity, expiry_date, transfer_rule,
                   needs_confirmation}]}. Read only (SELECT via coordinator.pending_proposals).
    Raises ValueError if the database is missing or invalid (nothing is created)."""
    status = data.database_status(db_path)
    if not status["ok"]:
        raise ValueError(status["message"])
    details = {}
    for row in coordinator.pending_proposals(db_path=db_path).to_dict("records"):
        details.setdefault(row["id_request"], []).append({
            "id_reco": row["id_reco"], "source": row["source"], "id_batch": row["id_batch"],
            "quantity": int(row["quantity"]), "expiry_date": row["expiry_date"],
            "transfer_rule": row["transfer_rule"],
            "needs_confirmation": bool(row["needs_confirmation"]),
        })
    return details


def cycle_diagnostic(started_at, db_path=DB_PATH):
    """What history shows since started_at (read-only connection, mode=ro). Facts only: it
    does not guess where an interrupted cycle stopped. Events written by another process in
    the same seconds would also be counted."""
    withdraw = f"%{coordinator.WITHDRAW_REASON}%"
    with closing(data.read_only_connection(db_path)) as conn:
        def count(sql, params=()):
            return conn.execute(sql, params).fetchone()[0]
        since = "SELECT COUNT(*) FROM history WHERE timestamp >= ? AND event_type = ?"
        return {
            "started_at": started_at,
            "forecast_updated": count(since, (started_at, "FORECAST_UPDATED")),
            "withdrawn": count("SELECT COUNT(*) FROM history WHERE timestamp >= ? AND "
                               "event_type = 'TRANSFER_REJECTED' AND details LIKE ?",
                               (started_at, withdraw)),
            "created": count(since, (started_at, "RECOMMENDATION_CREATED")),
            "explained": count(since, (started_at, "RECOMMENDATION_EXPLAINED")),
            "escalations": count(since, (started_at, "ESCALATION")),
            "pending_now": count("SELECT COUNT(*) FROM recommendation WHERE status = 'proposed'"),
        }


def _diagnostic_text(d):
    return (f"Depuis {d['started_at'][11:19]} : prévision mise à jour {d['forecast_updated']} fois, "
            f"{d['withdrawn']} proposition(s) retirée(s), {d['created']} créée(s), "
            f"{d['explained']} expliquée(s), {d['escalations']} escalade(s) ; "
            f"{d['pending_now']} proposition(s) en attente maintenant.")


def _request_status(id_reco, db_path):
    """(id_request, status) of the request behind a proposal, read-only. Called only AFTER a
    successful approval, so ANY error gives (None, None) and never a failure result."""
    try:
        with closing(data.read_only_connection(db_path)) as conn:
            row = conn.execute("SELECT q.id_request, q.status FROM recommendation r "
                               "JOIN request q ON q.id_request = r.id_request WHERE r.id_reco = ?",
                               (id_reco,)).fetchone()
        return (row[0], row[1]) if row else (None, None)
    except Exception:                      # the approval is already done: never report it as failed
        return None, None


# ================================================================ writes (one button = one call)
@security.audited
def run_day(confirm_pending=False, db_path=DB_PATH, *, rendered_version=None, current_version=None):
    """'Lancer la journée': exactly ONE coordinator.run_cycle(), never retried.
    If proposals are still waiting and confirm_pending is not True, nothing is written and
    the result asks for confirmation (needs_confirmation=True, pending=N) (decision P3)."""
    action = "cycle"
    refused = _version_problem(action, rendered_version, current_version)
    if refused:
        return refused
    problem = _database_problem(action, db_path)
    if problem:
        return problem
    if not _WRITE_LOCK.acquire(blocking=False):
        return _busy_result(action)
    try:
        try:
            pending = pending_count(db_path)                 # counted at click time, under the lock
        except sqlite3.Error as err:
            return _sqlite_result(action, err)
        if pending and confirm_pending is not True:
            return _result(action, False,
                           f"{pending} proposition(s) en attente seront retirées puis recalculées. "
                           "Confirmez pour lancer la journée.",
                           needs_confirmation=True, pending=pending)

        started_at = _now()
        try:
            cycle = coordinator.run_cycle(db_path=db_path)   # the only call: no retry, ever
        except Exception as err:                            # cycle stopped part-way
            try:
                diagnostic = cycle_diagnostic(started_at, db_path)
                facts = _diagnostic_text(diagnostic)
            except Exception:                               # even the diagnostic failed
                diagnostic, facts = None, "Le bilan n’a pas pu être lu dans l’historique."
            return _result(
                action, False,
                f"Le cycle lancé à {started_at[11:16]} s’est interrompu ({type(err).__name__}). "
                "Les propositions, explications et escalades peuvent être incomplètes ou issues "
                "de l’ancien calcul. Aucun stock n’a été modifié par le cycle. " + facts +
                " Relancer « Lancer la journée » est une décision du pharmacien.",
                error=type(err).__name__, interrupted=True, diagnostic=diagnostic,
                finished_at=None)

        finished_at = _now()                                 # the cycle has completed from here on
        try:
            n_props = len(cycle["proposals"])
            n_esc = len(cycle["escalations"])
            n_withdrawn = len(cycle["withdrawn"])
            message = (f"Journée lancée : {n_props} proposition(s), {n_esc} escalade(s)"
                       + (f", {n_withdrawn} ancienne(s) proposition(s) retirée(s)" if n_withdrawn else "")
                       + ". Aucun stock n’a été modifié : le pharmacien décide.")
        except Exception:                                    # summary unreadable: still a success
            n_props = None
            message = "Journée lancée (détail indisponible). Aucun stock n’a été modifié : le pharmacien décide."
        return _result(action, True, message, finished_at=finished_at, pending=n_props)
    finally:
        _WRITE_LOCK.release()


@security.audited
def approve_proposal(id_reco, handling_confirmed=False, db_path=DB_PATH, *,
                     rendered_version=None, current_version=None):
    """Approve ONE proposal. The Stock Agent re-checks every constraint and moves the stock in
    one transaction (all or nothing). handling_confirmed must be exactly True, and only for
    this proposal (cold chain / double validation); any other value counts as not confirmed."""
    action = "approve"
    refused = _version_problem(action, rendered_version, current_version, id_reco)
    if refused:
        return refused
    if not isinstance(id_reco, str) or not id_reco:
        return _result(action, False, "Proposition inconnue.", id_reco, error="invalid_id")
    problem = _database_problem(action, db_path, id_reco)
    if problem:
        return problem
    if not _WRITE_LOCK.acquire(blocking=False):
        return _busy_result(action, id_reco)
    try:
        try:
            res = coordinator.approve(id_reco, handling_confirmed=handling_confirmed is True,
                                      db_path=db_path)
        except sqlite3.Error as err:
            return _sqlite_result(action, err, id_reco)
        except Exception as err:
            return _unexpected_result(action, err, id_reco)
        if not res.get("ok"):
            return _result(action, False, f"{id_reco} non approuvée : {res.get('error')}", id_reco,
                           error=res.get("error"), hint=res.get("hint"))
        id_request, status = _request_status(id_reco, db_path)   # never raises
        after = (f" Demande {id_request} : {REQUEST_STATUS_FR.get(status, status)}."
                 if id_request else " (statut de la demande non lu)")
        try:
            from dashboard import live          # here: live imports this module
            moves = live.transfers(id_reco, db_path)
        except Exception:                       # the approval succeeded: only the animation is skipped
            moves = []
        return _result(action, True, f"{id_reco} approuvée : stock transféré.{after}", id_reco,
                       finished_at=_now(), moves=moves)
    finally:
        _WRITE_LOCK.release()


@security.audited
def reject_proposal(id_reco, reason=PHARMACIST_REJECT_REASON, db_path=DB_PATH, *,
                    rendered_version=None, current_version=None):
    """Reject ONE proposal: stock unchanged, the request stays open, the reason is recorded
    (different from the Coordinator's own withdrawal reason, so the two stay distinguishable)."""
    action = "reject"
    refused = _version_problem(action, rendered_version, current_version, id_reco)
    if refused:
        return refused
    if not isinstance(id_reco, str) or not id_reco:
        return _result(action, False, "Proposition inconnue.", id_reco, error="invalid_id")
    problem = _database_problem(action, db_path, id_reco)
    if problem:
        return problem
    if not _WRITE_LOCK.acquire(blocking=False):
        return _busy_result(action, id_reco)
    try:
        try:
            res = coordinator.reject(id_reco, reason, db_path=db_path)
        except sqlite3.Error as err:
            return _sqlite_result(action, err, id_reco)
        except Exception as err:
            return _unexpected_result(action, err, id_reco)
        if not res.get("ok"):
            return _result(action, False, f"{id_reco} non rejetée : {res.get('error')}", id_reco,
                           error=res.get("error"))
        return _result(action, True, f"{id_reco} rejetée : stock inchangé, la demande reste ouverte.",
                       id_reco, finished_at=_now())
    finally:
        _WRITE_LOCK.release()

# ================================================================ pages Mouvements et Nouveau médicament
MOVEMENT_KINDS = ("exit", "delivery", "discard", "plan")
STORAGE_CHOICES = {      # 'Conservation et transfert' (maquette) -> colonnes réelles de la table medication
    "ambiante": {"label": "Température ambiante", "stockage": "Température ambiante (15-25 °C)",
                 "regime_reglementaire": "Standard", "transfert_inter_services": "autorise"},
    "froid": {"label": "Chaîne du froid 2–8 °C", "stockage": "2-8 °C",
              "regime_reglementaire": "Standard", "transfert_inter_services": "chaine_du_froid_obligatoire"},
    "stup": {"label": "Stupéfiant (double validation)", "stockage": "Température ambiante (15-25 °C)",
             "regime_reglementaire": "Stupéfiant", "transfert_inter_services": "double_validation_pharmacien"},
}
UNITS = ("boîte", "flacon", "ampoule", "seringue", "poche")


def _int_or_none(value):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number


def _guarded_write(action, db_path, rendered_version, current_version, work):
    """Common protections (page version, database, process lock, errors) around ONE agent call.
    work() returns (ok, message, extra) and may raise ValueError with the agent's own message."""
    refused = _version_problem(action, rendered_version, current_version)
    if refused:
        return refused
    problem = _database_problem(action, db_path)
    if problem:
        return problem
    if not _WRITE_LOCK.acquire(blocking=False):
        return _busy_result(action)
    try:
        try:
            ok, message, extra = work()
        except ValueError as err:                   # agent refusal: nothing was written
            return _result(action, False, f"Refusé : {err}", error="refused")
        except sqlite3.Error as err:
            return _sqlite_result(action, err)
        except Exception as err:
            return _unexpected_result(action, err)
        return _result(action, ok, message, finished_at=_now() if ok else None, **(extra or {}))
    finally:
        _WRITE_LOCK.release()


@security.audited
def record_movement(kind, id_med, id_department, quantity=None, batch_number="", expiry_date=None,
                    need_date=None, reason="", db_path=DB_PATH, *, rendered_version=None, current_version=None):
    """One event of the 'Mouvements' page, done by the existing Stock Agent function:
       exit     -> record_exit (FEFO, refused above the usable stock)
       delivery -> receive_delivery (refused if the lot expires today or before)
       discard  -> discard_batch for EVERY expired lot of this medicine and location
       plan     -> add_planned_need (date today or later, reason required)
    'Transfert entre services' is not offered: in this project a transfer only exists as an
    agent proposal approved by the pharmacist (cahier des charges, 'human approval of every
    proposed transfer'); the Stock Agent has no direct transfer function."""
    action = f"movement_{kind}"

    def work():
        if kind not in MOVEMENT_KINDS:
            raise ValueError("type d’événement inconnu")
        names, locations = data._names(db_path)
        med = names.get(id_med, (id_med, ""))[0]
        loc = locations.get(id_department, id_department)
        if kind == "discard":
            lots = data.expired_batches(id_med, id_department, db_path)
            if not lots:
                raise ValueError(f"aucun lot périmé de {med} en {loc}.")
            done, total = [], 0
            for lot in lots:                         # one agent transaction per lot
                try:
                    total += stock_agent.discard_batch(lot["id_batch"], entered_by="pharmacist", db_path=db_path)
                    done.append(lot["batch_number"] or lot["id_batch"])
                except ValueError as err:
                    if not done:
                        raise
                    return False, (f"Destruction partielle : {total} × {med} détruits ({', '.join(done)}), "
                                   f"puis arrêt : {err}"), {"partial": True}
            return True, f"Destruction de {total} × {med} périmés · {loc} ({', '.join(done)}).", {}
        qty = _int_or_none(quantity)
        if qty is None or qty <= 0:
            raise ValueError("la quantité doit être un entier supérieur à 0.")
        if kind == "exit":
            stock_agent.record_exit(id_med, id_department, qty, entered_by="pharmacist", db_path=db_path)
            return True, f"Sortie de {qty} × {med} · {loc}.", {}
        if kind == "delivery":
            lot = str(batch_number or "").strip()
            if not lot:
                raise ValueError("indiquez le numéro de lot.")
            if not expiry_date:
                raise ValueError("indiquez la date de péremption.")
            stock_agent.receive_delivery(id_med, id_department, lot, qty, str(expiry_date),
                                         entered_by="pharmacist", db_path=db_path)
            return True, f"Livraison de {qty} × {med} (lot {lot}) reçue en {loc}.", {}
        stock_agent.add_planned_need(id_med, id_department, qty, str(need_date or ""), str(reason or ""),
                                     entered_by="pharmacist", db_path=db_path)
        return True, f"Besoin planifié +{qty} × {med} · {loc} le {need_date}.", {}

    return _guarded_write(action, db_path, rendered_version, current_version, work)


def validate_new_medication(form, existing_names=(), location_names=None):
    """Every problem of the 'Nouveau médicament' form, in French (empty list = valid). Same rules as
    stock_agent.add_medication (required fields, known transfer rule, 0 <= safety <= min <= max for
    the five locations) plus the delivery rules of receive_delivery (lot, date after today)."""
    errors = []
    for field, label in (("nom_reference", "Nom de référence"), ("INN_substance_active", "Substance active (DCI)"),
                         ("forme", "Forme"), ("dosage", "Dosage")):
        if not str(form.get(field) or "").strip():
            errors.append(f"{label} : obligatoire.")
    name = str(form.get("nom_reference") or "").strip().casefold()
    if name and name in {str(n).strip().casefold() for n in existing_names}:
        errors.append("Ce médicament existe déjà dans le catalogue.")
    if form.get("unite_stock") not in UNITS:
        errors.append("Unité de stock : choisissez une unité.")
    if form.get("storage") not in STORAGE_CHOICES:
        errors.append("Conservation et transfert : choisissez une option.")
    names = location_names or {}
    for loc, values in (form.get("thresholds") or {}).items():
        safe, mn, mx = (_int_or_none(values.get(k)) for k in ("safety", "min", "max"))
        where = names.get(loc, loc)
        if None in (safe, mn, mx) or min(safe, mn, mx) < 0:
            errors.append(f"Seuils manquants pour {where} : trois entiers ≥ 0.")
        elif not safe <= mn <= mx:
            errors.append(f"Seuils invalides pour {where} : il faut sécurité ≤ minimum ≤ maximum.")
    if len(form.get("thresholds") or {}) != len(stock_agent.LOCATIONS_REQUIRED):
        errors.append("Les seuils des 5 lieux sont obligatoires.")
    qty = _int_or_none(form.get("delivery_quantity") or 0)
    if qty is None or qty < 0:
        errors.append("Quantité livrée : entier ≥ 0 (0 = pas de livraison).")
    elif qty > 0:
        if form.get("delivery_location") not in stock_agent.LOCATIONS_REQUIRED:
            errors.append("Lieu de livraison : choisissez un des 5 lieux.")
        if not str(form.get("delivery_batch") or "").strip():
            errors.append("Numéro de lot : obligatoire pour une livraison.")
        if not form.get("delivery_expiry"):
            errors.append("Date de péremption : obligatoire pour une livraison.")
    return errors


@security.audited
def add_new_medication(form, db_path=DB_PATH, *, rendered_version=None, current_version=None):
    """'Ajouter au stock' (option A, sequential): 1) stock_agent.add_medication (medicine + thresholds
    of the 5 locations, ONE transaction); 2) forecast_agent.run_forecast(export=False), so that the
    agents have a forecast for the new medicine; 3) if a quantity > 0 is given,
    stock_agent.receive_delivery (ONE other transaction). If step 2 is refused (e.g. expiry date not after today) the medicine
    STAYS added without stock and the result says so explicitly (partial=True): nothing is undone,
    the delivery can be recorded later in 'Mouvements'."""
    action = "new_medication"

    def work():
        names, locations = data._names(db_path)
        errors = validate_new_medication(form, [n for n, _u in names.values()], locations)
        if errors:
            return False, "Le médicament n’a pas été ajouté : " + " ".join(errors), {"errors": errors}
        id_med = data.next_medication_id(db_path)
        store = STORAGE_CHOICES[form["storage"]]
        medication = {"id_med": id_med, "nom_reference": form["nom_reference"].strip(),
                      "INN_substance_active": form["INN_substance_active"].strip().upper(),
                      "forme": form["forme"].strip(), "dosage": form["dosage"].strip(),
                      "unite_stock": form["unite_stock"], "categorie": str(form.get("categorie") or "").strip() or None,
                      "stockage": store["stockage"], "regime_reglementaire": store["regime_reglementaire"],
                      "transfert_inter_services": store["transfert_inter_services"]}
        thresholds = {loc: (int(v["min"]), int(v["max"]), int(v["safety"]))
                      for loc, v in form["thresholds"].items()}
        stock_agent.add_medication(medication, thresholds, db_path=db_path)
        # Without a forecast for the new medicine, the Planning Agent refuses EVERY computation
        # ('Prévisions manquantes pour le scénario low') and all dashboard pages fail until the next
        # cycle. The Forecast Agent is the agent that writes forecasts (stock_agent.advance_day says
        # 'relancer ensuite le Forecast Agent'): it is run once here, export=False (no results/ file).
        try:
            forecast_agent.run_forecast(export=False, db_path=db_path)
        except (ValueError, sqlite3.Error) as err:
            return False, (f"{medication['nom_reference']} ({id_med}) est ajouté, mais la prévision n’a pas pu "
                           f"être recalculée ({err}) : lancez la journée avant de consulter le stock."), \
                {"id_med": id_med, "partial": True, "delivered": 0}
        qty = _int_or_none(form.get("delivery_quantity") or 0) or 0
        if qty <= 0:
            return True, f"{medication['nom_reference']} ({id_med}) ajouté avec ses seuils. Aucune livraison.", \
                {"id_med": id_med, "delivered": 0}
        loc = form.get("delivery_location")
        try:
            stock_agent.receive_delivery(id_med, loc, form["delivery_batch"].strip(), qty,
                                         str(form["delivery_expiry"]), entered_by="pharmacist", db_path=db_path)
        except (ValueError, sqlite3.Error) as err:
            return False, (f"Ajout PARTIEL : {medication['nom_reference']} ({id_med}) est ajouté avec ses seuils, "
                           f"mais la livraison a été refusée ({err}). Enregistrez-la dans « Mouvements »."), \
                {"id_med": id_med, "partial": True, "delivered": 0}
        return True, (f"{medication['nom_reference']} ({id_med}) ajouté, {qty} {medication['unite_stock']} "
                      f"livrés en {data._names(db_path)[1].get(loc, loc)}."), {"id_med": id_med, "delivered": qty}

    return _guarded_write(action, db_path, rendered_version, current_version, work)


# ================================================================ 24/12: next day, restock request
# Same protections as every write above (_guarded_write: page version, database check, process
# lock, errors as a result dict). Each is a thin wrapper around an EXISTING Stock Agent function:
#   next_day()           -> stock_agent.advance_day(1)           (+ run_day() only if asked)
#   submit_request()     -> stock_agent.register_request()      (pending request, no stock change)
REQUEST_URGENCIES = ("critical", "high", "normal", "low")


@security.audited
def next_day(run_agents=False, db_path=DB_PATH, *, rendered_version=None, current_version=None):
    """Move the simulation date forward by ONE day (stock_agent.advance_day). Lots expire by
    themselves; pending proposals stay pending and are re-checked by the Stock Agent at approval.
    run_agents=True (an explicit choice of the pharmacist in the confirmation box) then runs
    exactly one cycle with run_day(confirm_pending=True)."""
    action = "next_day"

    def work():
        old = data.simulation_date(db_path)
        new = stock_agent.advance_day(1, db_path=db_path)
        return True, f"Simulation date moved from {old} to {new}.", {"old_date": old, "new_date": new}

    result = _guarded_write(action, db_path, rendered_version, current_version, work)
    if not result.get("ok") or not run_agents:
        if result.get("ok"):
            result["message"] += " Run the agents to get the proposals of the new day."
        return result
    cycle = run_day(True, db_path, rendered_version=current_version, current_version=current_version)
    result["message"] += " " + str(cycle.get("message") or "")
    result["cycle"] = cycle
    if not cycle.get("ok"):
        result.update(partial=True, interrupted=cycle.get("interrupted"), diagnostic=cycle.get("diagnostic"))
    else:
        result["cycle_finished_at"] = cycle.get("finished_at")
    return result


@security.audited
def submit_request(id_med, id_department, quantity, urgency="normal", db_path=DB_PATH, *,
                   rendered_version=None, current_version=None):
    """Restock request of the pharmacist: ONE pending request through the Stock Agent
    (register_request validates it again and writes REQUEST_REGISTERED or REQUEST_REJECTED).
    Stock is NOT changed: the request is handled by the agents at their next run and, when no
    department can supply it, escalated as a replenishment need."""
    action = "request"

    def work():
        qty = _int_or_none(quantity)
        if qty is None or qty <= 0:
            raise ValueError("la quantité doit être un entier supérieur à 0.")
        if urgency not in REQUEST_URGENCIES:
            raise ValueError(f"urgence inconnue : {urgency}")
        answer = stock_agent.register_request(id_med, id_department, qty, urgency, db_path=db_path)
        if not answer.get("accepted"):
            return False, f"Refusé : {answer.get('reason')}", {"error": "refused"}
        rid = answer.get("id_request")
        return True, (f"Request {rid} registered: {qty} units, {urgency} urgency. No stock was changed; "
                      "the agents will handle it at their next run."), {"id_request": rid}

    return _guarded_write(action, db_path, rendered_version, current_version, work)
