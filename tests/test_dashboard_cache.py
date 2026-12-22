"""dashboard/cache.py and its use by zones.py / app.py.

- the cached reads give exactly the results of dashboard.data and run the agents only once while
  the database does not change;
- every write (dashboard action, partial write, interrupted cycle, direct SQL) gives fresh data,
  in the classic journal mode AND in WAL mode; two databases never share a result;
- an error is never kept and the cache never creates a database file;
- zones._dispatch() clears the cache after every action attempt;
- the hospital fragment is kept, except on the Stock page, where a chip must update the detail.
Every database is TEMPORARY (seeded in tmp_path); the guard below refuses the real database.
"""
import contextlib
import gc
import io
import shutil
import sqlite3

import pandas as pd
import pytest

from test_dashboard_pages import PageFake, _seed, _stock
from test_dashboard_zones import real_db_guard  # noqa: F401  (autouse guard: real database refused)
from agents import coordinator
from dashboard import actions, cache, data, zones

V = {"rendered_version": 0, "current_version": 0}


@pytest.fixture(autouse=True)
def empty_cache():
    cache.clear_all()
    yield
    cache.clear_all()


@pytest.fixture()
def db(tmp_path):
    return _seed(tmp_path / "hospital_test.db")


@pytest.fixture()
def st(monkeypatch):
    fake = PageFake()
    monkeypatch.setattr(zones, "st", fake)
    return fake


@pytest.fixture()
def planning_calls(monkeypatch):
    """Counts the runs of the Planning Agent (the most expensive agent calculation)."""
    calls = []
    real = data.run_planning
    monkeypatch.setattr(data, "run_planning", lambda *a, **k: calls.append(1) or real(*a, **k))
    return calls


def same(a, b):
    """Complete equality of two results (DataFrames, dicts, lists, NaN included)."""
    if isinstance(a, pd.DataFrame):
        return isinstance(b, pd.DataFrame) and a.equals(b)
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return isinstance(b, (list, tuple)) and len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    try:
        return bool(a == b) or (pd.isna(a) and pd.isna(b))
    except (TypeError, ValueError):
        return False


def _three(db):
    return (cache.overview_data("expected", db_path=db), cache.stock_page_data(db_path=db),
            cache.medication_stock_details("M003", db_path=db))


def _quiet(fn):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn()


# ---------------------------------------------------------------- same results, computed once
def test_cached_reads_equal_direct_reads_and_run_the_agents_once(db, planning_calls):
    direct = (data.overview_data("expected", db_path=db), data.stock_page_data(db_path=db),
              data.medication_stock_details("M003", db_path=db))
    planning_calls.clear()
    first = _three(db)
    computed = len(planning_calls)
    for _ in range(3):
        again = _three(db)
    assert same(direct, first) and same(direct, again)
    assert computed == 3 and len(planning_calls) == 3               # nothing computed again


def test_a_changed_copy_does_not_change_the_cache(db):
    rows = cache.stock_page_data(db_path=db)["rows"]
    rows.loc[0, "non_expired_stock"] = -999
    assert cache.stock_page_data(db_path=db)["rows"].loc[0, "non_expired_stock"] != -999


# ---------------------------------------------------------------- always fresh after a write
def test_every_kind_of_write_gives_fresh_data(db):
    def written(fn):
        cache.stock_page_data(db_path=db)                              # something in the cache
        before = cache.db_version(db)
        _quiet(fn)
        assert cache.db_version(db) != before
        assert same(cache.stock_page_data(db_path=db), data.stock_page_data(db_path=db))

    stock = _stock(db, "M001", "D01")
    written(lambda: actions.record_movement("exit", "M001", "D01", 2, db_path=db, **V))
    row = cache.stock_page_data(db_path=db)["rows"].query("id_med == 'M001' and id_department == 'D01'").iloc[0]
    assert int(row.non_expired_stock) == stock - 2
    written(lambda: actions.record_movement("delivery", "M002", "D02", 10, "LOT-T", "2030-01-01",
                                            db_path=db, **V))
    form = {"nom_reference": "Testine", "INN_substance_active": "TESTINE", "forme": "Comprimé",
            "dosage": "1 mg", "categorie": "", "unite_stock": "boîte", "storage": "ambiante",
            "thresholds": {loc: {"safety": 1, "min": 2, "max": 9} for loc in ("D01", "D02", "D03", "D04", "PH01")},
            "delivery_location": "PH01", "delivery_quantity": 5, "delivery_batch": "LOT-X",
            "delivery_expiry": "2030-01-01"}
    written(lambda: actions.add_new_medication(form, db_path=db, **V))
    # a real cycle is refused by the guard of the tests: see the interrupted-cycle test below
    def direct_sql():                                                  # outside the dashboard, no history
        with contextlib.closing(sqlite3.connect(db)) as conn:
            conn.execute("UPDATE stock_batch SET quantity = quantity + 1 "
                         "WHERE id_batch = (SELECT MIN(id_batch) FROM stock_batch)")
            conn.commit()
    written(direct_sql)


def test_an_interrupted_cycle_that_wrote_gives_fresh_data(db, monkeypatch):
    def broken_cycle(*args, **kwargs):                                 # writes, then stops part-way
        with contextlib.closing(sqlite3.connect(db)) as conn:
            conn.execute("UPDATE stock_batch SET quantity = quantity + 3 "
                         "WHERE id_batch = (SELECT MIN(id_batch) FROM stock_batch)")
            conn.commit()
        raise RuntimeError("stopped part-way")
    monkeypatch.setattr(coordinator, "run_cycle", broken_cycle)
    cache.stock_page_data(db_path=db)
    result = _quiet(lambda: actions.run_day(True, db_path=db, **V))
    assert result.get("interrupted") is True
    assert same(cache.stock_page_data(db_path=db), data.stock_page_data(db_path=db))


@pytest.mark.parametrize("mode", ["delete", "wal"])
def test_journal_and_wal_modes(db, mode, planning_calls):
    if mode == "wal":
        with contextlib.closing(sqlite3.connect(db)) as conn:
            assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    cache.stock_page_data(db_path=db)
    version = cache.db_version(db)
    for _ in range(3):                                                 # reads only: same version
        data.stock_page_data(db_path=db)
        gc.collect()
        assert cache.db_version(db) == version
    _quiet(lambda: actions.record_movement("exit", "M001", "D01", 2, db_path=db, **V))
    assert cache.db_version(db) != version
    for _ in range(3):                                                 # never an old figure
        gc.collect()
        assert same(cache.stock_page_data(db_path=db), data.stock_page_data(db_path=db))


# ---------------------------------------------------------------- right database, no error kept
def test_two_databases_never_share_a_result(tmp_path):
    a, b = _seed(tmp_path / "a.db"), tmp_path / "b.db"
    shutil.copy(a, b)
    with contextlib.closing(sqlite3.connect(b)) as conn:
        conn.execute("UPDATE stock_batch SET quantity = quantity + 50 WHERE id_med = 'M001'")
        conn.commit()
    in_a, in_b = cache.stock_page_data(db_path=a), cache.stock_page_data(db_path=b)
    assert same(in_a, data.stock_page_data(db_path=a)) and same(in_b, data.stock_page_data(db_path=b))
    assert not same(in_a, in_b)
    assert cache.resolve_db_path(str(a)) == cache.resolve_db_path(a)


def test_an_error_is_never_kept_and_no_file_is_created(tmp_path):
    missing = tmp_path / "absente.db"
    assert not cache.stock_page_data(db_path=missing)["ok"]
    assert not cache.overview_data(db_path=missing)["ok"]
    assert not missing.exists()
    _seed(missing)                                                     # the database appears
    assert cache.stock_page_data(db_path=missing)["ok"]


# ---------------------------------------------------------------- _dispatch clears the cache
@pytest.mark.parametrize("outcome", ["ok", "refused", "partial", "interrupted", "exception"])
def test_dispatch_clears_the_cache_after_every_action(st, monkeypatch, outcome):
    cleared = []
    monkeypatch.setattr(cache, "clear_all", lambda: cleared.append(1))

    def fake_run_day(*args, **kwargs):
        if outcome == "exception":
            raise RuntimeError("unexpected")
        return {"ok": outcome == "ok", "partial": outcome == "partial",
                "interrupted": outcome == "interrupted", "message": outcome}
    monkeypatch.setattr(actions, "run_day", fake_run_day)
    zones._dispatch("cycle", 0)
    assert cleared == [1]


def test_a_stale_click_writes_nothing_and_needs_no_clearing(st, monkeypatch):
    called, cleared = [], []
    monkeypatch.setattr(actions, "run_day", lambda *a, **k: called.append(1) or {"ok": True})
    monkeypatch.setattr(cache, "clear_all", lambda: cleared.append(1))
    st.session_state["view_version"] = 5
    zones._dispatch("cycle", 4)                                        # drawn on an older page
    assert called == [] and cleared == []


# ---------------------------------------------------------------- fragment, except on the Stock page
@pytest.mark.parametrize("page, fragment_used", [("home", True), ("moves", True), ("req", True),
                                                  ("new", True), ("stock", False)])
def test_hospital_fragment_kept_except_on_the_stock_page(st, db, monkeypatch, page, fragment_used):
    used = []
    st.fragment = lambda function: function                            # this stand-in knows fragments
    monkeypatch.setattr(zones, "_render_hospital_and_chips", lambda db_path: used.append(db_path))
    st.session_state["page"] = page
    zones.render_aside(db_path=db)
    assert bool(used) is fragment_used
    assert ("ml-hosp-svg" in st.html()) is not fragment_used           # drawn directly on Stock


def test_on_the_stock_page_a_chip_updates_the_detail_the_list_and_the_hospital(st, db):
    st.fragment = lambda function: function
    st.session_state["page"] = "stock"
    for id_med, name in (("M003", "Ceftriaxone"), ("M006", "Omeprazole"), ("M001", "Paracetamol")):
        st.clear()
        zones.render_stock(db_path=db)
        zones.render_aside(db_path=db)
        st.click(f"aside_med_{id_med}")                                # the chip's own callback
        st.clear()
        zones.render_stock(db_path=db)                                 # the rerun of the whole page
        zones.render_aside(db_path=db)
        html = st.html()
        assert f"{name} · {id_med}</div>" in html                       # detail card
        assert f'Live hospital: {name}' in html                         # hospital
        assert st.buttons()[f"aside_med_{id_med}"]["type"] == "primary"
        assert f'<div class="ml-srow sel" role="row"><div class="ml-stc name" role="cell">' \
               f'<span class="ml-sname">{name}</span>' in html            # selected row of the list