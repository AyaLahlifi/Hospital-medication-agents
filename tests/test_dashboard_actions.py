"""Tests for dashboard/actions.py (phase 4.1): the only dashboard module that writes.

Safety of these tests:
- every test uses a TEMPORARY SQLite database (tmp_path); the real db/hospital.db is never
  opened: an autouse fixture intercepts data.database_status() AND every sqlite3.connect()
  (from the tests, the dashboard or the agents) and refuses any path that resolves to
  DB_PATH, whether given as str, bytes, Path or SQLite URI ("file:...?mode=ro");
- no real cycle is ever run: coordinator.run_cycle is replaced by a stand-in in every test
  (a real call would fail the test);
- the proposals a cycle would create are inserted directly into the temporary database.
Approvals and rejections use the real Stock Agent, on the temporary database only.
"""
import hashlib
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

from agents import coordinator
from agents.stock_agent import reject_recommendation, seed_database
from config import DB_PATH, RESULTS_DIR, ROOT
from dashboard import actions, data

V = {"rendered_version": 0, "current_version": 0}          # a click from the current page


# ---------------------------------------------------------------- safety fixtures
def _same_file(a, b):
    """Same file after resolving, compared the way the OS does (case-insensitive on Windows)."""
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def _target_path(database, uri=False):
    """File path a sqlite3.connect() call would open, or None for an in-memory database.
    Accepts str, bytes, os.PathLike, and SQLite URIs such as 'file:///C:/x/hospital.db?mode=ro'."""
    if isinstance(database, bytes):
        database = os.fsdecode(database)
    text = os.fspath(database) if isinstance(database, os.PathLike) else str(database)
    if text in ("", ":memory:"):
        return None
    if uri or text.startswith("file:"):
        parsed = urlparse(text)
        path = unquote(parsed.path)
        if re.match(r"^/[A-Za-z]:[/\\]", path):          # file:///C:/... -> C:/...
            path = path[1:]
        if not path or path == ":memory:" or "mode=memory" in parsed.query:
            return None
        return Path(path)
    return Path(text)


@pytest.fixture(autouse=True)
def real_db_guard(monkeypatch):
    """Any use of the real database or a real cycle makes the test fail.
    Guarded: data.database_status(), every sqlite3.connect() (tests, dashboard and agents all
    call the module attribute sqlite3.connect) and coordinator.run_cycle(). A forbidden call is
    refused at once (no file is opened) AND recorded; the record is checked after the test:
    run_day() catches every exception (to report an interrupted cycle), so an error raised
    here alone could be swallowed; the record cannot. Yields the record (list of attempts)."""
    real_status, real_connect = data.database_status, sqlite3.connect
    forbidden = []

    def guarded_status(db_path=DB_PATH):
        if _same_file(db_path, DB_PATH):
            forbidden.append(f"database_status({db_path!s})")
            raise AssertionError("real database used in a test")
        return real_status(db_path)

    def guarded_connect(database, *args, **kwargs):
        target = _target_path(database, kwargs.get("uri", False))
        if target is not None and _same_file(target, DB_PATH):
            forbidden.append(f"sqlite3.connect({database!s})")
            raise sqlite3.OperationalError("real database used in a test (refused by the guard)")
        return real_connect(database, *args, **kwargs)

    def forbidden_cycle(*args, **kwargs):
        forbidden.append("run_cycle()")
        raise AssertionError("a real run_cycle() was called in a test")

    monkeypatch.setattr(data, "database_status", guarded_status)
    monkeypatch.setattr(sqlite3, "connect", guarded_connect)
    monkeypatch.setattr(coordinator, "run_cycle", forbidden_cycle)
    yield forbidden
    assert forbidden == [], f"forbidden call(s) in this test: {forbidden}"
    assert not actions._WRITE_LOCK.locked(), "the write lock was left taken"


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "test.db"
    seed_database(reset=True, db_path=path)
    return path


@pytest.fixture()
def db_with_proposals(db):
    """Proposals as a cycle would leave them, inserted directly into the temporary database.
    R007 (normal, D04, M001, 25 u.): REC001 from D02 (5 u.), REC002 from PH01 (10 u.).
    R012 (critical, D03, M011 cold chain, 8 u.): REC003 and REC004 from PH01 (4 u. each)."""
    rows = [("REC001", "R007", "D02", "D04", "M001", "B0002", 5),
            ("REC002", "R007", "PH01", "D04", "M001", "B0005", 10),
            ("REC003", "R012", "PH01", "D03", "M011", "B0062", 4),
            ("REC004", "R012", "PH01", "D03", "M011", "B0063", 4)]
    with sqlite3.connect(db) as conn:
        conn.executemany("INSERT INTO recommendation (id_reco, id_request, source, destination, "
                         "id_med, id_batch, quantity, rules_applied, status) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, 'PRIORITY_RANK', 'proposed')", rows)
    return db


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _rows(path, sql, params=()):
    with sqlite3.connect(path) as conn:
        return conn.execute(sql, params).fetchall()


def _stock(path):
    return _rows(path, "SELECT * FROM stock_batch ORDER BY id_batch")


def _reco_status(path, id_reco):
    return _rows(path, "SELECT status FROM recommendation WHERE id_reco = ?", (id_reco,))[0][0]


def _results_snapshot():
    if not RESULTS_DIR.exists():
        return None
    return {str(p.relative_to(RESULTS_DIR)): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in RESULTS_DIR.rglob("*")}


def _spy(monkeypatch, name, calls, result=None, raises=None):
    """Replace coordinator.<name> by a stand-in that records its calls."""
    def stand_in(*args, **kwargs):
        calls.append(name)
        if raises is not None:
            raise raises
        return result
    monkeypatch.setattr(coordinator, name, stand_in)


# ---------------------------------------------------------------- the guard itself
def test_guard_refuses_every_form_of_the_real_path(real_db_guard):
    existed = Path(DB_PATH).exists()
    real = Path(DB_PATH)
    attempts = [
        ((str(real),), {}),                                       # str
        ((real,), {}),                                            # Path
        ((os.fsencode(str(real)),), {}),                          # bytes
        ((real.parent / ".." / real.parent.name / real.name,), {}),   # path with '..'
        ((real.as_uri() + "?mode=ro",), {"uri": True}),          # read-only URI (as data.py does)
        ((real.as_uri(),), {"uri": True}),                       # plain URI
    ]
    try:
        attempts.append(((os.path.relpath(real),), {}))          # relative path
    except ValueError:                                            # other drive on Windows
        pass
    for args, kwargs in attempts:
        with pytest.raises(sqlite3.OperationalError):
            sqlite3.connect(*args, **kwargs)
    with pytest.raises(sqlite3.OperationalError):                 # also through an agent function
        coordinator.pending_proposals()                           # default db_path = DB_PATH
    assert len(real_db_guard) == len(attempts) + 1               # every attempt was recorded
    assert Path(DB_PATH).exists() == existed                     # nothing created or opened
    real_db_guard.clear()                                         # expected attempts: not a failure


def test_guard_allows_temporary_databases(tmp_path, real_db_guard):
    same_name = tmp_path / "db" / "hospital.db"                   # same file name, other folder
    same_name.parent.mkdir()
    seed_database(reset=True, db_path=same_name)
    for args, kwargs in [((str(same_name),), {}), ((same_name,), {}),
                         ((os.fsencode(str(same_name)),), {}),
                         ((same_name.as_uri() + "?mode=ro",), {"uri": True}),
                         ((":memory:",), {})]:
        conn = sqlite3.connect(*args, **kwargs)
        assert conn.execute("SELECT 1").fetchone() == (1,)
        conn.close()
    conn = data.read_only_connection(same_name)                   # the dashboard's own read path
    assert conn.execute("SELECT COUNT(*) FROM config").fetchone()[0] > 0
    conn.close()
    assert actions.pending_count(same_name) == 0                  # an agent function on a temp db
    assert real_db_guard == []


# ---------------------------------------------------------------- import and reads
def test_import_has_no_side_effect():
    before = sorted(p.name for p in ROOT.iterdir())
    db_files = sorted(p.name for p in (ROOT / "db").iterdir()) if (ROOT / "db").exists() else None
    subprocess.run([sys.executable, "-B", "-c", "import dashboard.actions"], cwd=ROOT, check=True)
    assert sorted(p.name for p in ROOT.iterdir()) == before
    assert (sorted(p.name for p in (ROOT / "db").iterdir()) if (ROOT / "db").exists() else None) == db_files


def test_reads_do_not_write(db_with_proposals):
    before = _sha(db_with_proposals)
    assert actions.pending_count(db_with_proposals) == 4
    details = actions.pending_details(db_with_proposals)
    assert [d["id_reco"] for d in details["R007"]] == ["REC001", "REC002"]
    assert details["R007"][0] == {"id_reco": "REC001", "source": "D02", "id_batch": "B0002",
                                  "quantity": 5, "expiry_date": details["R007"][0]["expiry_date"],
                                  "transfer_rule": "autorise", "needs_confirmation": False}
    assert all(d["needs_confirmation"] for d in details["R012"])
    actions.cycle_diagnostic("2000-01-01T00:00:00", db_with_proposals)
    assert _sha(db_with_proposals) == before


def test_missing_database_creates_nothing(tmp_path):
    missing = tmp_path / "nothing" / "hospital.db"
    for read in (actions.pending_count, actions.pending_details):
        with pytest.raises(ValueError):
            read(missing)
    results = [actions.run_day(True, missing, **V),
               actions.approve_proposal("REC001", db_path=missing, **V),
               actions.reject_proposal("REC001", db_path=missing, **V)]
    assert [r["error"] for r in results] == ["database_unavailable"] * 3
    assert not missing.exists() and not missing.parent.exists()


# ---------------------------------------------------------------- page versions
@pytest.mark.parametrize("versions", [{}, {"rendered_version": 0}, {"current_version": 0}],
                         ids=["none", "rendered_only", "current_only"])
def test_every_write_needs_both_versions(db_with_proposals, monkeypatch, versions):
    calls = []
    for name in ("run_cycle", "approve", "reject"):
        _spy(monkeypatch, name, calls)
    before = _sha(db_with_proposals)
    results = [actions.run_day(True, db_with_proposals, **versions),
               actions.approve_proposal("REC001", db_path=db_with_proposals, **versions),
               actions.reject_proposal("REC002", db_path=db_with_proposals, **versions)]
    assert [(r["ok"], r["error"]) for r in results] == [(False, "missing_version")] * 3
    assert calls == [] and _sha(db_with_proposals) == before


def test_click_from_an_older_page_is_refused(db_with_proposals, monkeypatch):
    calls = []
    for name in ("run_cycle", "approve", "reject"):
        _spy(monkeypatch, name, calls)
    before = _sha(db_with_proposals)
    old = {"rendered_version": 3, "current_version": 4}
    results = [actions.run_day(True, db_with_proposals, **old),
               actions.approve_proposal("REC001", db_path=db_with_proposals, **old),
               actions.reject_proposal("REC002", db_path=db_with_proposals, **old)]
    assert [r["error"] for r in results] == ["stale_page"] * 3
    assert calls == [] and _sha(db_with_proposals) == before


# ---------------------------------------------------------------- lock
def test_lock_refuses_every_action(db_with_proposals):
    before = _sha(db_with_proposals)
    assert actions._WRITE_LOCK.acquire(blocking=False)
    try:
        results = [actions.run_day(True, db_with_proposals, **V),
                   actions.approve_proposal("REC001", db_path=db_with_proposals, **V),
                   actions.reject_proposal("REC002", db_path=db_with_proposals, **V)]
    finally:
        actions._WRITE_LOCK.release()
    assert [r["error"] for r in results] == ["busy"] * 3
    assert _sha(db_with_proposals) == before


def test_lock_is_released_after_any_error(db_with_proposals, monkeypatch):
    for name in ("run_cycle", "approve", "reject"):
        _spy(monkeypatch, name, [], raises=RuntimeError("failure"))
    actions.run_day(True, db_with_proposals, **V)
    actions.approve_proposal("REC001", db_path=db_with_proposals, **V)
    actions.reject_proposal("REC002", db_path=db_with_proposals, **V)
    assert not actions._WRITE_LOCK.locked()


# ---------------------------------------------------------------- run_day (cycle always replaced)
def test_waiting_proposals_require_confirmation(db_with_proposals, monkeypatch):
    calls = []
    _spy(monkeypatch, "run_cycle", calls)
    before = _sha(db_with_proposals)
    result = actions.run_day(False, db_with_proposals, **V)
    assert result["ok"] is False and result["needs_confirmation"] is True
    assert result["pending"] == 4
    assert calls == [] and _sha(db_with_proposals) == before


@pytest.mark.parametrize("confirmation", [False, "yes", 1])
def test_only_true_confirms_the_cycle(db_with_proposals, monkeypatch, confirmation):
    calls = []
    _spy(monkeypatch, "run_cycle", calls)
    assert actions.run_day(confirmation, db_with_proposals, **V)["needs_confirmation"] is True
    assert calls == []


def test_confirmed_day_runs_the_cycle_exactly_once(db_with_proposals, monkeypatch):
    calls = []
    _spy(monkeypatch, "run_cycle", calls,
         result={"proposals": [1, 2], "escalations": [1], "withdrawn": ["REC001"]})
    result = actions.run_day(True, db_with_proposals, **V)
    assert calls == ["run_cycle"]
    assert result["ok"] is True and result["finished_at"] and result["pending"] == 2
    assert "2 proposition(s)" in result["message"] and "1 escalade(s)" in result["message"]


def test_day_without_waiting_proposals_runs_directly(db, monkeypatch):
    calls = []
    _spy(monkeypatch, "run_cycle", calls, result={"proposals": [], "escalations": [], "withdrawn": []})
    result = actions.run_day(False, db, **V)
    assert result["ok"] is True and calls == ["run_cycle"]


def test_interrupted_cycle_is_reported_and_never_retried(db_with_proposals, monkeypatch):
    calls = []

    def broken_cycle(db_path):
        calls.append("run_cycle")
        reject_recommendation("REC001", coordinator.WITHDRAW_REASON, db_path=db_path)   # a real partial write
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(coordinator, "run_cycle", broken_cycle)
    stock_before = _stock(db_with_proposals)
    result = actions.run_day(True, db_with_proposals, **V)
    assert calls == ["run_cycle"]                                  # one call, no retry
    assert result["ok"] is False and result["interrupted"] is True
    assert result["error"] == "RuntimeError" and result["finished_at"] is None
    assert result["diagnostic"]["withdrawn"] == 1 and result["diagnostic"]["created"] == 0
    assert result["diagnostic"]["pending_now"] == 3
    assert "Aucun stock n’a été modifié" in result["message"]
    assert _stock(db_with_proposals) == stock_before


def test_completed_cycle_with_unreadable_summary_is_a_success(db, monkeypatch):
    _spy(monkeypatch, "run_cycle", [], result={"something_else": True})
    result = actions.run_day(False, db, **V)
    assert result["ok"] is True and "détail indisponible" in result["message"]


def test_sqlite_error_before_the_cycle_writes_nothing(db_with_proposals, monkeypatch):
    calls = []
    _spy(monkeypatch, "run_cycle", calls)
    _spy(monkeypatch, "pending_proposals", [], raises=sqlite3.OperationalError("database is locked"))
    before = _sha(db_with_proposals)
    result = actions.run_day(True, db_with_proposals, **V)
    assert result["ok"] is False and result["error"] == "OperationalError"
    assert calls == [] and _sha(db_with_proposals) == before


def test_cycle_diagnostic_counts_history_since_start(db_with_proposals):
    start = "2099-01-01T00:00:00"
    reject_recommendation("REC001", coordinator.WITHDRAW_REASON, db_path=db_with_proposals)
    assert actions.cycle_diagnostic(start, db_with_proposals)["withdrawn"] == 0      # older events ignored
    counts = actions.cycle_diagnostic("2000-01-01T00:00:00", db_with_proposals)
    assert counts["withdrawn"] == 1 and counts["pending_now"] == 3


# ---------------------------------------------------------------- approval (real Stock Agent, temp db)
def test_approval_moves_stock_once_and_is_traced(db_with_proposals):
    db = db_with_proposals
    source_before = _rows(db, "SELECT quantity FROM stock_batch WHERE id_batch = 'B0002'")[0][0]
    dest_before = _rows(db, "SELECT COALESCE(SUM(quantity), 0) FROM stock_batch "
                            "WHERE id_med = 'M001' AND id_department = 'D04'")[0][0]
    result = actions.approve_proposal("REC001", db_path=db, **V)
    assert result["ok"] is True and "partiellement servie" in result["message"]
    assert _rows(db, "SELECT quantity FROM stock_batch WHERE id_batch = 'B0002'")[0][0] == source_before - 5
    assert _rows(db, "SELECT SUM(quantity) FROM stock_batch WHERE id_med = 'M001' "
                     "AND id_department = 'D04'")[0][0] == dest_before + 5
    assert _rows(db, "SELECT movement_type, quantity FROM stock_movement ORDER BY movement_type") == \
        [("TRANSFER_IN", 5), ("TRANSFER_OUT", 5)]
    assert len(_rows(db, "SELECT 1 FROM history WHERE event_type = 'TRANSFER_APPROVED'")) == 1

    stock_after = _stock(db)
    again = actions.approve_proposal("REC001", db_path=db, **V)       # double approval
    assert again["ok"] is False and "déjà traitée" in again["error"]
    assert _stock(db) == stock_after


def test_proposals_of_one_card_are_approved_independently(db_with_proposals):
    db = db_with_proposals
    assert actions.approve_proposal("REC001", db_path=db, **V)["ok"] is True
    assert _reco_status(db, "REC002") == "proposed"                  # the other line is untouched
    assert actions.approve_proposal("REC002", db_path=db, **V)["ok"] is True


@pytest.mark.parametrize("confirmation", [False, "oui", 1, None])
def test_special_medication_needs_exactly_true(db_with_proposals, confirmation):
    before = _sha(db_with_proposals)
    result = actions.approve_proposal("REC003", confirmation, db_path=db_with_proposals, **V)
    assert result["ok"] is False and result["hint"]
    assert _sha(db_with_proposals) == before


def test_confirmation_belongs_to_one_proposal_only(db_with_proposals):
    db = db_with_proposals
    assert actions.approve_proposal("REC003", True, db_path=db, **V)["ok"] is True
    stock = _stock(db)
    refused = actions.approve_proposal("REC004", False, db_path=db, **V)   # its own confirmation is missing
    assert refused["ok"] is False and _reco_status(db, "REC004") == "proposed"
    assert _stock(db) == stock


@pytest.mark.parametrize("failure", [sqlite3.OperationalError("locked"), RuntimeError("failure")],
                         ids=["sqlite_error", "other_error"])
def test_success_stays_success_when_status_read_fails(db_with_proposals, monkeypatch, failure):
    real_approve, real_connection = coordinator.approve, data.read_only_connection
    approved = {"done": False}

    def approve_then_mark(*args, **kwargs):
        res = real_approve(*args, **kwargs)
        approved["done"] = res["ok"]
        return res

    def connection_failing_after_approval(*args, **kwargs):
        if approved["done"]:
            raise failure
        return real_connection(*args, **kwargs)

    monkeypatch.setattr(coordinator, "approve", approve_then_mark)
    monkeypatch.setattr(data, "read_only_connection", connection_failing_after_approval)
    result = actions.approve_proposal("REC001", db_path=db_with_proposals, **V)
    assert _reco_status(db_with_proposals, "REC001") == "approved"
    assert result["ok"] is True and "statut de la demande non lu" in result["message"]


@pytest.mark.parametrize("bad_id", ["", None, 12])
def test_invalid_proposal_id_is_refused(db_with_proposals, bad_id):
    before = _sha(db_with_proposals)
    assert actions.approve_proposal(bad_id, db_path=db_with_proposals, **V)["error"] == "invalid_id"
    assert actions.reject_proposal(bad_id, db_path=db_with_proposals, **V)["error"] == "invalid_id"
    assert _sha(db_with_proposals) == before


# ---------------------------------------------------------------- rejection (real Stock Agent, temp db)
def test_rejection_keeps_stock_and_records_the_pharmacist_reason(db_with_proposals):
    db = db_with_proposals
    stock, movements = _stock(db), _rows(db, "SELECT * FROM stock_movement")
    result = actions.reject_proposal("REC002", db_path=db, **V)
    assert result["ok"] is True
    assert _stock(db) == stock                                         # stock unchanged
    assert _rows(db, "SELECT * FROM stock_movement") == movements      # no movement
    assert _reco_status(db, "REC002") == "rejected"
    assert _rows(db, "SELECT status FROM request WHERE id_request = 'R007'")[0][0] == "pending"
    details = _rows(db, "SELECT details FROM history WHERE event_type = 'TRANSFER_REJECTED'")
    assert details == [(f"REC002 rejetée. {actions.PHARMACIST_REJECT_REASON}",)]
    assert coordinator.WITHDRAW_REASON not in details[0][0]           # distinct from a withdrawal

    again = actions.reject_proposal("REC002", db_path=db, **V)
    assert again["ok"] is False and "déjà traitée" in again["error"]
    assert _stock(db) == stock


# ---------------------------------------------------------------- errors become clean results
@pytest.mark.parametrize("failure", [sqlite3.OperationalError("database is locked"),
                                     sqlite3.IntegrityError("UNIQUE constraint failed")],
                         ids=["operational", "integrity"])
def test_sqlite_errors_become_clean_results(db_with_proposals, monkeypatch, failure):
    _spy(monkeypatch, "approve", [], raises=failure)
    _spy(monkeypatch, "reject", [], raises=failure)
    for result in (actions.approve_proposal("REC001", db_path=db_with_proposals, **V),
                   actions.reject_proposal("REC002", db_path=db_with_proposals, **V)):
        assert result["ok"] is False and result["error"] == type(failure).__name__
        assert "rien n’a été enregistré" in result["message"]


def test_unexpected_errors_become_clean_results(db_with_proposals, monkeypatch):
    _spy(monkeypatch, "approve", [], raises=KeyError("x"))
    _spy(monkeypatch, "reject", [], raises=KeyError("x"))
    for result in (actions.approve_proposal("REC001", db_path=db_with_proposals, **V),
                   actions.reject_proposal("REC002", db_path=db_with_proposals, **V)):
        assert result["ok"] is False and result["error"] == "KeyError"


def test_no_results_folder_is_written(db_with_proposals, monkeypatch):
    before = _results_snapshot()
    _spy(monkeypatch, "run_cycle", [], result={"proposals": [], "escalations": [], "withdrawn": []})
    actions.pending_details(db_with_proposals)
    actions.approve_proposal("REC001", db_path=db_with_proposals, **V)
    actions.reject_proposal("REC002", db_path=db_with_proposals, **V)
    actions.run_day(True, db_with_proposals, **V)
    assert _results_snapshot() == before